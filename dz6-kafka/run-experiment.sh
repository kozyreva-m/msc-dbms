#!/bin/sh
# Один опыт со сбоями: чистый стенд, топики, два экземпляра Kafka Streams, поставщик,
# две аварийные остановки экземпляра во время отправки, ожидание нулевого отставания и check.sh.
#
# Запуск:  ./run-experiment.sh <префикс> <гарантия>
#   например ./run-experiment.sh eos exactly_once или ./run-experiment.sh alos at_least_once
# Переменная DOCKER задаёт команду контейнеров: docker (по умолчанию) или podman.
set -eu

PREFIX=${1:?префикс}
GUARANTEE=${2:?гарантия}
DOCKER=${DOCKER:-docker}
INSTANCE=hw-transfers-streams-1
FIRST_FAILURE_AFTER=40
DOWNTIME=20
BETWEEN_FAILURES=50
OUT=results/$PREFIX

compose() {
    $DOCKER compose "$@"
}

now() {
    date -u +%Y-%m-%dT%H:%M:%SZ
}

mkdir -p "$OUT"
compose --profile flink --profile streams down -v
compose up -d
until compose run --rm tools -c "kafka-topics.sh --bootstrap-server \$BS --list" >/dev/null 2>&1; do
    sleep 3
done
compose run --rm tools create-topics.sh "$PREFIX"

OUTPUT_PREFIX=$PREFIX GUARANTEE=$GUARANTEE compose --profile streams up -d streams
until [ "$(compose logs streams 2>/dev/null | grep -c -- '-> RUNNING')" -ge 2 ]; do
    sleep 3
done

: > "$OUT/failures.txt"
echo "$(now) старт поставщика" | tee -a "$OUT/failures.txt"
compose run --rm tools generate.sh > "$OUT/generate.log" 2>&1 &
GENERATOR=$!

sleep "$FIRST_FAILURE_AFTER"
for attempt in 1 2; do
    echo "$(now) сбой $attempt: $DOCKER kill $INSTANCE" | tee -a "$OUT/failures.txt"
    $DOCKER kill "$INSTANCE" >/dev/null
    sleep "$DOWNTIME"
    echo "$(now) восстановление $attempt: $DOCKER start $INSTANCE" | tee -a "$OUT/failures.txt"
    $DOCKER start "$INSTANCE" >/dev/null
    [ "$attempt" -eq 2 ] || sleep "$BETWEEN_FAILURES"
done

wait "$GENERATOR"
echo "$(now) поставщик закончил отправку" | tee -a "$OUT/failures.txt"

lag() {
    compose run --rm tools -c "kafka-consumer-groups.sh --bootstrap-server \$BS --describe --group transfers-$PREFIX" 2>/dev/null \
        | awk '$6 ~ /^[0-9]+$/ { total += $6; rows++ } END { if (rows == 0) print -1; else print total }'
}
until [ "$(lag)" = "0" ]; do
    sleep 5
done
compose run --rm tools -c "kafka-consumer-groups.sh --bootstrap-server \$BS --describe --group transfers-$PREFIX" > "$OUT/consumer-group.txt" 2>&1
echo "$(now) отставание группы transfers-$PREFIX нулевое" | tee -a "$OUT/failures.txt"

compose run --rm tools -c "for t in \$(kafka-topics.sh --bootstrap-server \$BS --list | grep '^transfers-$PREFIX-'); do kafka-topics.sh --bootstrap-server \$BS --describe --topic \$t | head -1; done" > "$OUT/internal-topics.txt" 2>&1
compose logs streams > "$OUT/streams.log" 2>&1
compose run --rm tools check.sh "$PREFIX" || true
