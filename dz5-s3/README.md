# ДЗ 5. Объектные хранилища, DocVault

REST API на FastAPI + boto3 (`api/main.py`) и настройка MinIO по этапам 0-10. Файлы стенда из `hw5.zip` (`compose.yaml`, `Dockerfile.tools`, `helper.py`, `check.py`, `worker/worker.py`) скопированы без изменений.

| Путь | Что это |
|------|---------|
| `api/main.py` | REST API, 4 эндпоинта |
| `s3/policy.json`, `s3/lifecycle.json` | bucket policy (этап 5) и lifecycle (этап 6) |
| `compose.podman.yaml` | дополнение к `compose.yaml` для Podman на Mac |
| `scripts/make_samples.py` | тестовые PDF в `samples/` |
| `scripts/run_stages.sh` | этапы 0-10 подряд, протоколы в `results/` |
| `results/NN_*.txt` | команды этапов и их вывод |

## Запуск

```sh
python3 scripts/make_samples.py

podman-compose -f compose.yaml -f compose.podman.yaml build --no-cache
podman-compose -f compose.yaml -f compose.podman.yaml up -d minio worker minio-cold

cd api && python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000 &
cd ..

scripts/run_stages.sh
```

### `compose.podman.yaml`

Без него стенд под Podman на Mac не работает:

1. `helper` монтирует `/var/run/docker.sock`, на Mac Podman его не пробрасывает. Подключён сокет из виртуалки Podman, плюс `label=disable` для SELinux.
2. `helper erasure` не настраивает алиас `local`, а каждый `run --rm helper` стартует с пустым `~/.mc`. Без общего конфига `./.helper-mc` он сравнивал md5 двух пустых ответов (`d41d8cd9...`) и писал ложный MATCH.
3. В `helper.py` команда `mc ilm tier add minio COLD ...` без алиаса, COLD не регистрируется. С алиасом (`mc ilm tier add minio local COLD ...`) MinIO зависает, если уровень указывает на него самого. Поэтому COLD зарегистрирован на отдельном MinIO `minio-cold`.

В настройках виртуалки Podman прописан `host_containers_internal_ip = "192.168.127.254"`, иначе `host.docker.internal` не резолвится и helper не видит API.

## 0. Стенд

[`results/00_infrastructure.txt`](results/00_infrastructure.txt). `helper reset`, регистрация COLD, `check infrastructure`: PASS=4 FAIL=0.

## 1. REST API

[`results/01_api.txt`](results/01_api.txt). `check api`: PASS=8 FAIL=0. Вручную: без `X-API-Key` и с `bad/key` ответ 401.

- `POST /api/v1/documents`: не `application/pdf` или не `.pdf` даёт 415 `{"error": "UNSUPPORTED_FORMAT"}`. Иначе `docs/{X-API-Key}/originals/{uuid}.pdf` с метаданными `owner`, `filename`, `content-type=application/pdf` и тегами `type=original`, `visibility=private`, ответ 201 `{"doc_id", "filename"}`.
- `GET /api/v1/documents`: `list_objects_v2` по `docs/{X-API-Key}/originals/`, `filename` из `x-amz-meta-filename`, размер и дата из стандартных полей.
- `GET /api/v1/documents/{doc_id}/url`: нет объекта 404, `owner` не совпал 403, иначе `generate_presigned_url` с `ExpiresIn=3600`.
- `POST /api/v1/analytics/rebuild`: `list_objects_v2` по бакету, строка `owner,type,size_bytes` на объект (`owner` из метаданных или префикса `docs/{owner}/`, `type` из тега, размер из `ContentLength`), CSV в `analytics/{YYYY-MM-DD}/audit_report.csv`.

## 2. Структура и метаданные

[`results/02_structure.txt`](results/02_structure.txt). `mc cp --attr ... --tags ...` для `contract.pdf` и `public/example.txt`. `check structure`: PASS=8 FAIL=0.

## 3. Версионирование

[`results/03_versioning.txt`](results/03_versioning.txt). `mc version enable`, три версии `contract.pdf` (с теми же метаданными и тегами), `mc rm` создаёт delete marker. В `mc ls --versions` 4 версии: первая с этапа 2, до включения версионирования, поэтому `null`. `check versioning`: PASS=5 FAIL=0, проверка сама снимает delete marker.

## 4. Multipart

[`results/04_multipart.txt`](results/04_multipart.txt). `big.pdf` 50 МиБ, `mc put --part-size 5MiB`, ETag `...-11`. `check multipart`: PASS=2 FAIL=0.

`--part-size 5m` не проходит: для `mc` это 5 000 000 байт, меньше минимума части 5 МиБ.

## 5. Presigned URL и policy

[`results/05_access.txt`](results/05_access.txt). `mc anonymous set-json s3/policy.json`: `s3:GetObject` только на `arn:aws:s3:::docvault/public/*`. Анонимно `public/example.txt` 200, `contract.pdf` 403. `mc share download --expire 1h` даёт `X-Amz-Expires=3600`. `check access`: PASS=4 FAIL=0.

## 6. Lifecycle

[`results/06_lifecycle.txt`](results/06_lifecycle.txt), `mc ilm import` из `s3/lifecycle.json`:

| ID | Действие | Параметр |
|----|----------|----------|
| `ExpireOldVersions` | NoncurrentVersionExpiration, `Filter.Prefix: docs/` | 7 дней |
| `TransitionConverted` | Transition в COLD, `Filter.And.Tags: type=converted` | 1 день |
| `ExpireAnalytics` | Expiration, `Filter.Prefix: analytics/` | 30 дней |

Третья строка таблицы в PDF задания обрезана. В семинаре lifecycle состоит из правила Expiration по префиксу и очистки незавершённых multipart-загрузок. `AbortIncompleteMultipartUpload` этот MinIO не хранит: отдельным правилом отклоняет, а вместе с другим действием принимает, но при чтении его уже нет. Поэтому третье правило Expiration по образцу семинарского `ExpireLogs`.

`check lifecycle`: PASS=4 FAIL=1, `TransitionConverted: нет Transition`. `check.py` ищет у правила ключ `Transition`, а boto3 возвращает его как список `Transitions`. Само правило на месте, его показывает `mc ilm rule ls`.

## 7. События и конвертация

[`results/07_events.txt`](results/07_events.txt). `mc event list local/docvault` показывает правило из `helper reset`. `invoice.pdf` загружен через API, `.txt` в `docs/user-12345/converted/text/` появился примерно через секунду, с `owner`, `source` и тегами `type=converted`, `visibility=private`. `check events`: PASS=3 FAIL=0.

## 8. Erasure Coding

[`results/08_resilience.txt`](results/08_resilience.txt). `helper erasure`: md5 до и после удаления `drive3` совпадает, MATCH. `check resilience`: PASS=2 FAIL=0.

## 9. Analytics и S3 Select

[`results/09_select.txt`](results/09_select.txt). `POST /analytics/rebuild` пишет `analytics/2026-12-06/audit_report.csv`. `check select`: PASS=2 FAIL=2. Оба запроса из задания MinIO отклоняет: `unexpected token "GROUP"`, `GROUP BY` в его S3 Select не поддерживается.

## 10. Финальная проверка

[`results/10_final.txt`](results/10_final.txt): PASS=31 FAIL=3 SKIP=1.

- FAIL `TransitionConverted: нет Transition`: этап 6.
- FAIL два `GROUP BY`: этап 9.
- SKIP версионирования: delete marker снят на этапе 3.

`check.py` не менялся.
