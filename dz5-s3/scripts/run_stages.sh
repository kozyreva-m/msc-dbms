#!/usr/bin/env bash
# Проходит этапы 0-10 и пишет протокол каждого в results/NN_*.txt.
#   scripts/run_stages.sh            все этапы
#   scripts/run_stages.sh 3 4        только выбранные
# Нужно: запущенный API на :8000 и созданные samples/ (scripts/make_samples.py).
set -u
cd "$(dirname "$0")/.."

COMPOSE="podman-compose -f compose.yaml -f compose.podman.yaml"
API="http://localhost:8000/api/v1"
DOC="docs/user-12345/originals/contract.pdf"
ATTR="Content-Type=application/pdf;X-Amz-Meta-Owner=user-12345;X-Amz-Meta-Filename=contract.pdf"
TAGS="type=original&visibility=private"
mkdir -p results

# Печатает команду и её вывод. Команды mc выполняются внутри worker, как требует задание.
run() {
  local cmd="$1"
  echo "\$ $cmd"
  case "$cmd" in
    mc\ *)     podman exec s3-worker sh -c "$cmd" 2>&1 ;;
    helper\ *) $COMPOSE run --rm --no-deps helper ${cmd#helper } 2>&1 | grep -v 'not a TTY' ;;
    *)         bash -c "$cmd" 2>&1 ;;
  esac
  echo
}

to_worker() {
  podman cp "$1" "s3-worker:/tmp/$(basename "$1")"
}

stage0() {
  run "helper reset"
  $COMPOSE up -d minio-cold >/dev/null 2>&1
  for _ in $(seq 1 15); do
    podman exec s3-worker mc alias set cold http://minio-cold:9000 minioadmin minioadmin >/dev/null 2>&1 && break
    sleep 1
  done
  run "mc alias set cold http://minio-cold:9000 minioadmin minioadmin"
  run "mc mb --ignore-existing cold/docvault-cold"
  run "mc ilm tier add minio local COLD --endpoint http://minio-cold:9000 --access-key minioadmin --secret-key minioadmin --bucket docvault-cold"
  run "mc ilm tier ls local"
  run "mc admin info local"
  run "helper check infrastructure"
}

stage1() {
  run "curl -s -o /dev/null -w '%{http_code}\n' $API/documents"
  run "curl -s -w '\n' -H 'X-API-Key: bad/key' $API/documents"
  run "helper check api"
}

stage2() {
  to_worker samples/contract_v1.pdf
  to_worker samples/example.txt
  run "mc cp --attr '$ATTR' --tags '$TAGS' /tmp/contract_v1.pdf local/docvault/$DOC"
  run "mc cp --attr 'Content-Type=text/plain' /tmp/example.txt local/docvault/public/example.txt"
  run "mc stat local/docvault/$DOC"
  run "mc tag list local/docvault/$DOC"
  run "helper check structure"
}

stage3() {
  run "mc version enable local/docvault"
  run "mc version info local/docvault"
  for v in 2 3 4; do
    to_worker "samples/contract_v$v.pdf"
    run "mc cp --attr '$ATTR' --tags '$TAGS' /tmp/contract_v$v.pdf local/docvault/$DOC"
  done
  run "mc ls --versions local/docvault/$DOC"
  run "mc rm local/docvault/$DOC"
  run "mc ls --versions local/docvault/$DOC"
  run "mc stat local/docvault/$DOC"
  run "helper check versioning"
  run "mc ls --versions local/docvault/$DOC"
}

stage4() {
  to_worker samples/big.pdf
  run "mc put --part-size 5MiB /tmp/big.pdf local/docvault/docs/user-12345/originals/big.pdf"
  run "mc tag set local/docvault/docs/user-12345/originals/big.pdf '$TAGS'"
  run "mc stat local/docvault/docs/user-12345/originals/big.pdf"
  run "helper check multipart"
}

stage5() {
  to_worker s3/policy.json
  run "mc anonymous set-json /tmp/policy.json local/docvault"
  run "mc anonymous get-json local/docvault"
  run "curl -s -o /dev/null -w 'public/example.txt %{http_code}\n' http://localhost:9000/docvault/public/example.txt"
  run "curl -s -o /dev/null -w '$DOC %{http_code}\n' http://localhost:9000/docvault/$DOC"
  run "mc share download --expire 1h local/docvault/$DOC"
  run "curl -s -H 'X-API-Key: user-12345' $API/documents"
  run "helper check access"
}

stage6() {
  to_worker s3/lifecycle.json
  run "mc ilm import local/docvault < /tmp/lifecycle.json"
  run "mc ilm rule ls local/docvault"
  run "mc ilm tier ls local"
  to_worker scripts/show_lifecycle.py
  run "podman exec s3-worker python3 /tmp/show_lifecycle.py"
  run "helper check lifecycle"
}

stage7() {
  run "mc event list local/docvault"
  local resp doc_id
  echo "\$ curl -s -X POST -H 'X-API-Key: user-12345' -F 'file=@samples/invoice.pdf;type=application/pdf' $API/documents"
  resp=$(curl -s -X POST -H 'X-API-Key: user-12345' -F 'file=@samples/invoice.pdf;type=application/pdf' "$API/documents")
  echo "$resp"; echo
  doc_id=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["doc_id"])' <<<"$resp")
  local txt="docs/user-12345/converted/text/$doc_id.txt"
  for i in $(seq 1 30); do
    podman exec s3-worker mc stat "local/docvault/$txt" >/dev/null 2>&1 && break
    sleep 1
  done
  echo "# .txt появился через ~${i} с"
  echo
  run "mc stat local/docvault/$txt"
  run "mc tag list local/docvault/$txt"
  run "mc cat local/docvault/$txt"
  run "podman logs --tail 6 s3-worker"
  run "helper check events"
}

stage8() {
  run "helper erasure"
  run "mc stat local/docvault/docs/erasure-test/originals/test.pdf"
  for _ in $(seq 1 60); do
    podman exec s3-worker mc admin info local 2>/dev/null | grep -q "4 drives online" && break
    sleep 2
  done
  run "mc admin info local"
  run "helper check resilience"
}

stage9() {
  run "curl -s -X POST -H 'X-API-Key: user-12345' $API/analytics/rebuild"
  local key="analytics/$(date -u +%Y-%m-%d)/audit_report.csv"
  run "mc cat local/docvault/$key"
  run "mc sql --csv-input 'fh=USE' --query 'SELECT owner, COUNT(*) AS total_files FROM S3Object GROUP BY owner' local/docvault/$key"
  run "mc sql --csv-input 'fh=USE' --query 'SELECT type, SUM(CAST(size_bytes AS INT)) AS total_size FROM S3Object GROUP BY type' local/docvault/$key"
  # MinIO не разбирает GROUP BY, те же числа получаем агрегатом с WHERE на каждую группу
  run "mc sql --csv-input 'fh=USE' --query \"SELECT COUNT(*) AS total_files FROM S3Object s WHERE s.owner = 'user-12345'\" local/docvault/$key"
  run "mc sql --csv-input 'fh=USE' --query \"SELECT SUM(CAST(s.size_bytes AS INT)) AS total_size FROM S3Object s WHERE s.type = 'original'\" local/docvault/$key"
  run "mc sql --csv-input 'fh=USE' --query \"SELECT SUM(CAST(s.size_bytes AS INT)) AS total_size FROM S3Object s WHERE s.type = 'converted'\" local/docvault/$key"
  run "helper check select"
}

stage10() {
  run "helper check all"
}

NAMES=(infrastructure api structure versioning multipart access lifecycle events resilience select final)
STAGES=("$@")
[ ${#STAGES[@]} -eq 0 ] && STAGES=(0 1 2 3 4 5 6 7 8 9 10)
for n in "${STAGES[@]}"; do
  out=$(printf "results/%02d_%s.txt" "$n" "${NAMES[$n]}")
  echo "=== этап $n -> $out"
  "stage$n" | tee "$out"
done
