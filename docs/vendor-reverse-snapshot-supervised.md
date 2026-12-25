# Vendor: следующая проверка на VPS и Amvera (только первая baseline)

**По умолчанию OFF.** Первое отдельно согласованное supervised наблюдение после №641 на действующем VPS подтвердило 74 строки по 14 активным точкам (оба сервиса). Listener не дошёл до bind: системный `LoadCredential` предоставил root-owned credential с POSIX ACL только для UID выделенной службы, mode 0440/0550, а исходный private reader отверг ACL mask. Порт остался закрыт, фактического переноса/ACK/рассылки не было; временный снимок и ключ очищены. Этот кандидат исправляет только чтение такой изолированной системной credential модели. Повторный рабочий запуск не выполнен.

В №638 реально подтверждён канал Amvera→VPS с mTLS в обеих логах. В
[синтетическом этапе](vendor-reverse-snapshot-fixture.md) проверена
транзакционная обработка разрешённого полного снимка и устойчивый ACK.
Здесь подготовлен **исполняемый** однократный startup worker и отдельный
VPS listener. Это не регулярный браузерный сбор и не отправка Telegram.

## Границы первого живого запуска

- Действующий владелец подтверждает право компании и поставщика на
  однократное supervised чтение видимого интерфейса и передачу только
  этих оценок по заказам в WOKKER. Не использовать, если такое право
  не подтверждено. Для unattended доступа требуется отдельное разрешение.
- Три интерактивных подтверждения (разрешение чтения, точные даты/точки/оба
  сервиса, разрешение передачи). Нет автологина, обхода CAPTCHA, скрытых
  API, подмены cookies или браузерных заголовков.
- Шаблон запуска требует существующий проверенный VPS-пакет №635, точную
  карту всех активных точек, подтверждённый binding/owner/mapping.
- Worker **только первая тихая baseline** в пустом feed/seen; уже
  существующий feed не изменяется. Исключение — точный текущий replay
  baseline для потери ACK, только read-only сверка, без записей.
  Если имеются pending/attempted/sent/suppressed/unconfirmed строки,
  первая baseline не допускается; legacy pending/attempted/unconfirmed
  текущей привязки также блокируют её. Никакого сброса существующей очереди.
- `WOKKER_VENDOR_OBSERVATION_SEND=0` обязательно **явно**. Внутренний
  baseline-адаптер повторно проверяет SEND, worker consent/config digest,
  прежний owner, binding, mapping, полный scope и свежесть до commit.
  Комментарии гостей и подтверждённые feedback ID здесь не передаются.
- Отзыв разрешения, неверный mapping/роль, неполное наблюдение, превышение
  199 строк, смена дня, просроченный cert, timeout или неопределённый ответ
  останавливают попытку. Никаких повторов по timer.

## Проверка готовности без перезапуска и изменения настроек

После выпуска (OFF) владелец входит в существующий desktop Admin →
Отзывы и жалобы → «Проверить готовность транспорта». Используется тот
же owner-only same-origin POST /api/admin/vendor-reviews/read с точным
JSON `{"observation_readiness":true}`. Нет нового общедоступного route,
выдачи credential или чтения Vendor. Возвращаются только booleans и
счётчики под существующими owner/binding/mapping/scope locks: наличие
feed, seen/pending/uncertain/sent, совпадение pins, готовность контекста
и флаги, отдельные агрегаты старого потока **текущей привязки**.
При чужом владельце счётчики заказного feed не раскрываются. Диагностика
не меняет БД, настройки, source permission или отправку.

- Пустой feed без orphan rows и без неразрешённых legacy claims:
  возможна первая baseline после отдельного согласия и подтверждения
  источника. Структурный кандидат не равен включённым runtime flags.
- Совпадающий существующий feed: этот startup worker не изменяет его.
  Точный свежий replay допустим только для исходной baseline без
  nonbaseline rows/claims; новый снимок всегда отклоняется.
- Структурная возможность monotonic продолжения отмечается отдельно:
  тот же текущий московский день, совпадающий scope/owner/key epoch,
  нет pending/uncertain в заказном и старом потоке. Это не включает
  новый worker и не разрешает ingestion. Перед отдельным monotonic
  mode требуется read-only preview точного нового разрешённого снимка,
  числа новых текущих eligible rows и suppressions, повторная проверка
  pins/queue под транзакционными блокировками и явное согласие владельца.
  Путь должен использовать исходный `ingest_pull` без удаления/rearm
  истории, без повторного claim и с SEND=0. Никаких blind reset,
  скрытого suppress всех существующих отзывов или подмены feedback IDs.
- Смена дня, pending/uncertain, неверные pins, неизвестная схема/контекст
  требуют отдельного решения. Если источник уже передавал 87+ оценок,
  не assume пустой feed по старым отчётам: проверить этот диагностический
  результат, различая две таблицы identity.

## Подготовка после отдельного выпуска и согласия

1. Merge этого и базового PR отдельно подтвердить до Amvera deploy.
   Запустить сначала с новыми переменными отсутствующими. Проверить
   health и БД; по умолчанию не создаётся marker или socket.
2. Отдельно согласовать новое одноразовое PKI, public IP, local bind IP и
   временный TCP 8443. Не использовать старые ключи/сертификаты №638,
   не открывать широкие firewall правила. Сертификаты serverAuth/IP SAN,
   clientAuth, отдельные узкие CA, pin клиентского leaf. 
   На VPS создать **отдельного** no-login пользователя `wokker-transport`
   после согласования (не браузерного пользователя); root-owned package
   под /opt/wokker-vendor. У него нет доступа к браузерному профилю.
3. Подготовить приватный новый каталог output (0700, владелец
   wokker-browser) вне profile и state. Выбрать точные UUID generation,
   binding и mapping из согласованной WOKKER конфигурации, не из источника.
   Запуск из текущей интерактивной Xvfb-сессии:
   
   ```sh
   bash /opt/wokker-vendor/deploy/vendor-vps-snapshot-capture.sh \
      PROFILE STATE VERIFIED_MANIFEST DISPLAY XAUTHORITY OUTPUT GENERATION BINDING MAPPING
   ```

   После трёх подтверждений скрипт печатает только число видимых строк
   и создаёт OUTPUT/snapshot.json с 0600, не перезаписывает существующий
   снимок. В нём order numbers - приватные рабочие данные. Не отправлять
   в чат, GitHub/Library или журнал; root передаёт лишь локально через
   systemd LoadCredential. Снимок живёт не более 10 минут от чтения;
   при истечении удалить и остановиться.
4. На VPS listener получает только snapshot, manifest, dedicated client CA,
   server cert/key и client leaf fingerprint. Отдельный receipt UUID
   привязан к одному неизменяемому снимку. Пример команды после явного
   разрешения, с проверенными абсолютными путями:

   ```sh
   bash /opt/wokker-vendor/deploy/vendor-reverse-snapshot-listener.sh \
     --permit-supervised-transfer LOCAL_IPV4 PUBLIC_IPV4 GENERATION BINDING MAPPING \
     UNTIL SNAPSHOT MANIFEST CA CERT KEY FINGERPRINT RECEIPT_UUID
   ```

   Новая необязательная предварительная проверка тех же credentials без bind/GET/ACK: перед `--permit-supervised-transfer` добавить `--verify-credentials-only`. Успех — фиксированное `snapshot_credentials=verified`, отказ — фиксированный `failure_phase` без содержимого. Проверяется только точный системный `/run/credentials/wokker-reverse-snapshot.service`, ожидаемые шесть имён, защищённые root-owned родительские директории без symlink, root-owned mode 0550/0440 с точным Linux POSIX ACL (root + единственный UID службы, без group/other), либо private service-owned read-only mount. TLS загружает проверенные file descriptors; pin/cert checks не меняются. Обычный private reader для произвольных файлов и ACK receipt не ослабляется. Использовать только ещё свежий снимок, не продлевать TTL ради диагностики.

   Listener bind только конкретный адрес, TCP 8443, не открывает firewall.
   Не используется постоянный unit/timer; максимум 330 секунд systemd,
   до 5 минут самой программы, не старее 10 минут с момента чтения.
   `StateDirectory` хранит один приватный digest ACK; никакой raw
   history и второй бизнес-очереди. С той же receipt directory разрешён
   повтор только для того же ещё свежего снимка, после отдельного решения.

## Конфигурация Amvera (только при отдельном разрешении)

Использовать существующие source-allowed/binding/mapping/generation
и отдельный observation credential, не заменять их или расширять scope
автоматически. Worker дополнительно требует:
- `WOKKER_VENDOR_REVERSE_SNAPSHOT_ENABLED=1`
- `WOKKER_VENDOR_REVERSE_SNAPSHOT_RUN_ID` — новый канонический UUID
- `WOKKER_VENDOR_REVERSE_SNAPSHOT_IP` — проверенный public IPv4
- `WOKKER_VENDOR_REVERSE_SNAPSHOT_UNTIL` — RFC3339 UTC не более 15 мин
- `WOKKER_VENDOR_REVERSE_SNAPSHOT_TOKEN` — тот же отдельно согласованный
  observation credential, проверяемый по существующему SHA256.
- `WOKKER_VENDOR_REVERSE_SNAPSHOT_SERVER_CA_PEM`,
  `WOKKER_VENDOR_REVERSE_SNAPSHOT_CLIENT_CERT_PEM`,
  `WOKKER_VENDOR_REVERSE_SNAPSHOT_CLIENT_KEY_PEM` — выделенные секреты.

Не передавать приватные ключи/токен в командной строке, screenshot,
репозиторий, Library, чат, логи. Передача клиентского ключа только
в авторизованный закрытый канал secrets. Не запрашивать серверный
приватный ключ с VPS. Не запускать одновременно предыдущий TLS probe.
Worker фиксирует UUID в /data; не удалять marker ради повторной попытки.
Само соединение фиксированное, прямое HTTPS с проверкой IP SAN/CA и
clientAuth, общий timeout 12 секунд на GET или POST; никакого прокси,
редиректов или входящего TLS guard изменения.

После одобренного временного restart ожидаем:
- Amvera `Vendor reverse snapshot: baseline_acknowledged` и VPS
  `snapshot_transfer=acknowledged`. `empty` не считается доказательством
  нового успешного импорта; проверить сохранённый receipt прежнего запуска.
- В WOKKER read-only проверить точный feed generation/binding/mapping,
  observed_at и число baseline; pending/sent должны быть нулевые. Ни один
  отзыв не отправлен.
- Убедиться, что listener остановлен, 8443 не слушает, удалить snapshot
  и новый одноразовый серверный ключ, удалить только переменные этого
  временного теста Amvera и перезапустить для очистки. Удалять только
  подтверждённый тестовый материал; реальный профиль и БД не трогать.
- В случае неопределённого ACK не повторять старый UUID и не заменять
  snapshot; точный ещё свежий baseline допускает read-only resolution
  с новым согласованным run ID. Если feed уже существует и не точный
  baseline — остановиться, не чистить/перезаписывать.

Следующий отдельный этап после baseline: авторизованный **новый**
видимый заказ с живой квитанцией WOKKER/Telegram и restart без дублей;
никаких исторических отправок. Только затем, при разрешении
поставщика на unattended режим, рассмотреть постоянный worker и PKI.

## Проверки кандидата

`tests/test_vendor_reverse_snapshot_worker.py` использует реальный
асинхронный протокол startup worker и исполняемый listener на локальном
mTLS, приватный snapshot и digest receipt, смену pin/неполные/устаревшие
данные, consent drift после commit, restart. Существующий disposable
PostgreSQL collector test дополнительно проверяет first-baseline only,
rollback при drift, запрет SEND=1, прежний feed и отсутствие рассылки.
Docker CI проверяет бездействие по умолчанию и marker 1→0 в двух
отдельных контейнерах. Это не проверка живого VPS systemd, настоящего
Vendor или production RLS.
