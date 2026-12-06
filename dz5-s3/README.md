# ДЗ 5. Объектные хранилища, DocVault

Бэкенд DocVault: PDF лежат в MinIO, worker по событию достаёт из них текст, владелец делится файлом через presigned URL. API на FastAPI + boto3.

Файлы стенда из `hw5.zip` (`compose.yaml`, `Dockerfile.tools`, `helper.py`, `check.py`, `worker/worker.py`) скопированы без изменений.

## Что в папке

| Путь | Что это |
|------|---------|
| `api/main.py` | REST API, 4 эндпоинта |
| `compose.podman.yaml` | дополнение к `compose.yaml` для Podman на Mac, см. ниже |
| `s3/policy.json`, `s3/lifecycle.json` | bucket policy и правила lifecycle |
| `scripts/make_samples.py` | генерирует тестовые PDF в `samples/` (в git не лежат) |
| `scripts/run_stages.sh` | проходит этапы 0-10 и пишет протоколы |
| `results/NN_*.txt` | протоколы: команда и её полный вывод |

## Запуск

```sh
python3 scripts/make_samples.py

podman-compose -f compose.yaml -f compose.podman.yaml build --no-cache
podman-compose -f compose.yaml -f compose.podman.yaml up -d minio worker minio-cold

cd api && python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000 &
cd ..

scripts/run_stages.sh          # все этапы с нуля, начинается с helper reset
scripts/run_stages.sh 6 9      # или выборочно
```

На Docker хватит `docker compose ...` из задания, только без COLD (см. ниже).

### Зачем `compose.podman.yaml`

Стенд писали под Docker. У меня Podman на Mac, и четыре вещи без этого файла не работали:

1. `helper` монтирует `/var/run/docker.sock`. На Mac это ссылка на сокет хоста, в контейнер Podman её не пробрасывает. Подключаю сокет изнутри виртуалки, `/run/user/503/podman/podman.sock`.
2. К этому сокету контейнер не пускал SELinux, отсюда `label=disable`.
3. `helper.py` настраивает алиас `local` только в `reset`, а каждый `run --rm helper` стартует с пустым `~/.mc`. В итоге `helper erasure` не мог ни залить, ни прочитать файл, и сравнивал md5 двух пустых ответов (`d41d8cd9...` и там и там, это md5 пустой строки). MATCH был ложный. Теперь конфиг `mc` у helper общий между запусками (`./.helper-mc`).
4. Уровень хранения COLD. В `helper.py` команда `mc ilm tier add minio COLD ...` без алиаса, правильно `mc ilm tier add minio local COLD ...`, так что COLD не регистрировался вообще. А с правильным синтаксисом MinIO зависает: `AddTier` держит блокировку и проверяет уровень пробной записью в `docvault-cold`, а эта запись ждёт ту же блокировку. Проверяла так: пока висит `tier add`, обычный `mc cp` в `docvault-cold` ждёт, после таймаута проходит за доли секунды. Поэтому холодное хранилище вынесено в отдельный MinIO `minio-cold`, и `run_stages.sh` регистрирует COLD на нём. В жизни холодный уровень и так отдельный кластер.

Ещё для Podman в настройках виртуалки прописан `host_containers_internal_ip = "192.168.127.254"`, иначе `host.docker.internal:host-gateway` не резолвится и helper не видит API.

## 0. Стенд

[`results/00_infrastructure.txt`](results/00_infrastructure.txt). После `helper reset`: бакеты `docvault` и `docvault-cold`, 4 диска online, EC:2, COLD в `mc ilm tier ls`. `check infrastructure`: PASS=4 FAIL=0.

## 1. REST API

`api/main.py`, протокол [`results/01_api.txt`](results/01_api.txt). `check api`: PASS=8 FAIL=0.

| Эндпоинт | Что делает |
|----------|-----------|
| `POST /api/v1/documents` | проверяет Content-Type и расширение (иначе 415 `UNSUPPORTED_FORMAT`), кладёт в `docs/{key}/originals/{uuid}.pdf` с метаданными `owner`, `filename` и тегами `type=original`, `visibility=private`, отвечает 201 |
| `GET /api/v1/documents` | `list_objects_v2` по префиксу владельца, `filename` из метаданных |
| `GET /api/v1/documents/{doc_id}/url` | 404 если объекта нет, 403 если `owner` в метаданных не совпал, иначе presigned URL на 3600 с |
| `POST /api/v1/analytics/rebuild` | обходит весь бакет, пишет `analytics/{дата UTC}/audit_report.csv` |

`X-API-Key` проверяется регуляркой `^[A-Za-z0-9_-]+$`, без заголовка или с `bad/key` ответ 401. Ключ сразу и владелец, и часть префикса, поэтому чужой ключ ищет файл в своей папке и получает 404. Так и задумано: по ответу нельзя понять, существует ли чужой документ.

Имя файла в метаданных экранируется (`quote`), потому что в заголовках S3 разрешён только ASCII, а имя может быть кириллицей.

## 2. Структура и метаданные

[`results/02_structure.txt`](results/02_structure.txt). Через `mc cp --attr ... --tags ...`, в `mc stat` видны `X-Amz-Meta-Owner: user-12345`, `X-Amz-Meta-Filename: contract.pdf`, `Content-Type: application/pdf`, в `mc tag list` оба тега. `check structure`: PASS=8 FAIL=0.

Метаданные и теги разные вещи. Метаданные пишутся вместе с объектом и потом не меняются, поменять можно только перезаписью. Теги можно менять отдельно, и по ним работают lifecycle и политики, поэтому `type` именно тег.

## 3. Версионирование

[`results/03_versioning.txt`](results/03_versioning.txt). Первая версия залита на этапе 2, до включения версионирования, поэтому у неё `versionId = null`. После `mc version enable` ещё три, всего 4. `mc rm` не удаляет данные, а кладёт сверху delete marker (`v5 DEL`), и `mc stat` говорит, что объекта нет. `check versioning` удаляет сам маркер по его `versionId`, и `contract.pdf` снова отдаётся последней версией. PASS=5 FAIL=0.

Важно, что каждая из трёх версий залита с теми же метаданными и тегами: после восстановления `check structure` смотрит именно последнюю.

## 4. Multipart

[`results/04_multipart.txt`](results/04_multipart.txt). `big.pdf` 52 429 431 байт, `mc put --part-size 5MiB`, ETag `...-11`: 50 МиБ / 5 МиБ = 10 полных частей и маленький хвост. У `mc cp` флага размера части нет, поэтому `mc put`. `check multipart`: PASS=2 FAIL=0.

Суффикс `-N` появляется, потому что ETag multipart-объекта это не md5 файла, а md5 от склеенных md5 частей плюс число частей.

## 5. Presigned URL и policy

[`results/05_access.txt`](results/05_access.txt). Политика `s3/policy.json` разрешает анониму только `s3:GetObject` на `arn:aws:s3:::docvault/public/*`. С хоста без ключей: `public/example.txt` 200, `contract.pdf` 403. `mc share download --expire 1h` даёт ссылку с `X-Amz-Expires=3600` и `X-Amz-Signature`. `check access`: PASS=4 FAIL=0.

Presigned URL ничего не хранит на сервере: это подпись ключом владельца поверх пути, метода и срока. MinIO при запросе пересчитывает подпись и сверяет время, поэтому отозвать одну такую ссылку нельзя, только сменить ключ. Максимум 7 дней.

## 6. Lifecycle

[`results/06_lifecycle.txt`](results/06_lifecycle.txt), правила в `s3/lifecycle.json`:

| ID | Что делает |
|----|-----------|
| `ExpireOldVersions` | неактуальные версии в `docs/` удаляются через 7 дней |
| `TransitionConverted` | объекты с тегом `type=converted` через 1 день уезжают в COLD |
| `ExpireAnalytics` | отчёты в `analytics/` удаляются через 30 дней |

Третье правило в PDF задания потерялось на разрыве страницы. Сначала поставила `AbortIncompleteMultipartUpload`, MinIO его не принимает (`XML ... did not validate`). Взяла удаление старых отчётов: их всегда можно пересобрать.

`check lifecycle`: PASS=4 FAIL=1, `TransitionConverted: нет Transition`. Это ошибка в `check.py`: он ищет у правила ключ `Transition`, а boto3 отдаёт переходы списком под ключом `Transitions`. В протоколе вывод `get_bucket_lifecycle_configuration` тем же boto3: `"Transitions": [{"Days": 1, "StorageClass": "COLD"}]`, и `mc ilm rule ls` показывает `TransitionConverted ... type=converted ... 1 ... COLD`. Никакой правильный JSON эту строку не пройдёт.

## 7. События и конвертация

[`results/07_events.txt`](results/07_events.txt). `mc event list local/docvault`: `arn:minio:sqs::primary:webhook s3:ObjectCreated:* prefix="docs/" suffix=".pdf"`. `invoice.pdf` загружен через свой API, `.txt` появился примерно через секунду, с метаданными `owner`, `source` и тегами `type=converted`, `visibility=private`. Текст внутри: `Invoice No 77 / Total: 1000 RUB`. `check events`: PASS=3 FAIL=0.

Worker конвертирует и `big.pdf`: событие `CompleteMultipartUpload` тоже `ObjectCreated`.

## 8. Erasure Coding

[`results/08_resilience.txt`](results/08_resilience.txt). `helper erasure`: md5 до и после стирания `drive3` одинаковый (`15d72613...`), MATCH. `mc admin heal` показывает объекты жёлтыми: читаются, но одной части не хватает. Через несколько секунд MinIO сам переформатирует пустой диск, и `mc admin info` снова пишет 4 drives online. `check resilience`: PASS=2 FAIL=0.

EC:2 на 4 дисках: каждый объект режется на 2 части данных и 2 части чётности. Прочитать можно с любых двух дисков из четырёх, писать можно, пока живы три.

## 9. Analytics и S3 Select

[`results/09_select.txt`](results/09_select.txt). `POST /analytics/rebuild` пишет `analytics/2026-12-06/audit_report.csv`, первая строка `owner,type,size_bytes`.

`check select`: PASS=2 FAIL=2. Оба запроса с `GROUP BY` MinIO отвергает: `ParseSelectFailure ... unexpected token "GROUP"`. S3 Select в MinIO (как и в AWS) понимает агрегаты, но без группировки, так что эти два запроса не выполнятся на любом CSV. Что сам S3 Select работает, видно по тем же числам, только с `WHERE` по каждой группе:

| Запрос | Ответ |
|--------|-------|
| `COUNT(*) WHERE s.owner = 'user-12345'` | 6 |
| `SUM(CAST(s.size_bytes AS INT)) WHERE s.type = 'original'` | 52 430 642 |
| `SUM(CAST(s.size_bytes AS INT)) WHERE s.type = 'converted'` | 124 |

`CAST` нужен, потому что в CSV все поля строки, и без него `SUM` не посчитается.

## 10. Финальная проверка

[`results/10_final.txt`](results/10_final.txt): PASS=31 FAIL=3 SKIP=1.

- FAIL `TransitionConverted: нет Transition`: ошибка в `check.py`, этап 6.
- FAIL два `GROUP BY`: MinIO не поддерживает группировку в S3 Select, этап 9.
- SKIP версионирования: delete marker уже снят на этапе 3, это и было восстановление.

Остальное зелёное. `check.py` не правила, задание просит файлы стенда не менять.
