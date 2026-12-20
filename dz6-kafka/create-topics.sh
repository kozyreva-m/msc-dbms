#!/bin/sh
# Пересоздаёт входной топик и выходные топики с заданным префиксом.
#
# Запуск:  docker compose run --rm tools create-topics.sh <префикс>
set -eu

PREFIX=${1:-}
if [ -z "$PREFIX" ]; then
    echo "Использование: create-topics.sh <префикс выходных топиков>" >&2
    exit 2
fi
BS=${BS:-kafka-1:9092,kafka-2:9092,kafka-3:9092}
TOPIC=${TOPIC:-transfers}

recreate() {
    name=$1
    shift
    kafka-topics.sh --bootstrap-server "$BS" --delete --if-exists --topic "$name"
    while kafka-topics.sh --bootstrap-server "$BS" --list | grep -qx "$name"; do
        sleep 1
    done
    kafka-topics.sh --bootstrap-server "$BS" --create --topic "$name" \
        --partitions 6 --replication-factor 3 \
        --config min.insync.replicas=2 "$@"
}

recreate "$TOPIC" --config retention.ms=-1
recreate "$PREFIX.ledger" --config retention.ms=-1
recreate "$PREFIX.balances" --config cleanup.policy=compact
recreate "$PREFIX.duplicates" --config retention.ms=-1

kafka-topics.sh --bootstrap-server "$BS" --describe --topic "$TOPIC"
for t in ledger balances duplicates; do
    kafka-topics.sh --bootstrap-server "$BS" --describe --topic "$PREFIX.$t"
done
