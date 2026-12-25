Только синтетическая проверка исходящего TLS Amvera → VPS, не Vendor.
Не запускается при старте WOKKER; не устанавливает правила firewall,
не работает с БД, браузером, профилем, секретами WOKKER или Telegram.

Предварительно требуется отдельное явное согласие на кратковременный listener
на TCP 8443 и на допустимость этой схемы в конкретном VPS. Порт не открывать
автоматически. Проверить, что он свободен и адрес привязан локально. При NAT
bind — локальный адрес; public — внешний адрес, проверяемый клиентом.
Не использовать 0.0.0.0 без необходимости. Не менять существующие аккаунты.

Сертификаты: оператор создаёт две отдельные одноразовые CA (24 часа), одну
для endpoint IP SAN и serverAuth, вторую для единственного клиента clientAuth.
Не переносить CA private keys, серверный ключ, доступы к Vendor или БД.
На VPS оставить server.crt, server.key, client-ca.crt и sha256 fingerprint
DER сертификата клиента (64 lowercase hex). На Amvera безопасно поместить
только server-ca.crt, client.crt, client.key через авторизованный закрытый
канал секретов/файлов; не чат, GitHub, Library, журнал или argv. В идеале
client.key генерируется там, где исполняется Amvera probe, а CSR подписывается
оператором вне сервиса. Временный synthetic client cert нельзя переиспользовать.
Сертификаты IP SAN, EKU, срок и fingerprint проверить перед запуском.

Изолированный transient systemd, если администратор уже разместил пробу и
сертификаты под /opt/wokker-reverse-probe и /root/wokker-reverse-probe-pki:
  install -o root -g root -m 0555 probe.py /opt/wokker-reverse-probe/probe.py
  (родительский каталог /opt/wokker-reverse-probe создать root:root 0755)
  (ключи в /root/wokker-reverse-probe-pki, 0700 каталог, 0600 файлы)
  systemd-run --unit=wokker-reverse-probe --property=DynamicUser=yes \
   --property=RuntimeMaxSec=330 --property=NoNewPrivileges=yes \
   --property=ProtectSystem=strict --property=ProtectHome=yes \
   --property=PrivateTmp=yes --property=PrivateDevices=yes \
   --property=CapabilityBoundingSet= --property=RestrictAddressFamilies=AF_INET \
   --property=TasksMax=8 --property=MemoryMax=96M \
   --property=LoadCredential=ca:/root/wokker-reverse-probe-pki/client-ca.crt \
   --property=LoadCredential=cert:/root/wokker-reverse-probe-pki/server.crt \
   --property=LoadCredential=key:/root/wokker-reverse-probe-pki/server.key \
   --property=LoadCredential=fingerprint:/root/wokker-reverse-probe-pki/client-fingerprint \
   /usr/bin/python3 -I /opt/wokker-reverse-probe/probe.py serve \
   --public-ip PUBLIC_IPV4 --bind-ip LOCAL_IPV4 \
   --ca /run/credentials/wokker-reverse-probe.service/ca \
   --cert /run/credentials/wokker-reverse-probe.service/cert \
   --key /run/credentials/wokker-reverse-probe.service/key \
   --client-fingerprint-file /run/credentials/wokker-reverse-probe.service/fingerprint
  journalctl -u wokker-reverse-probe -n 10 --no-pager
Заменить PUBLIC_IPV4/LOCAL_IPV4 фактическими проверенными адресами.
Строгий TLS, отдельные CA, exact Host, pinned client leaf, 5 минут, один
успешный ответ; никакого постоянного unit/timer или автоматического firewall.

Из фактического контейнера Amvera при наличии разрешённого exec:
  python3 -I probe.py probe --public-ip PUBLIC_IPV4 \
    --ca PRIVATE_DIR/server-ca.crt --cert PRIVATE_DIR/client.crt \
    --key PRIVATE_DIR/client.key
Программа возвращает только synthetic_probe=passed/failed, vendor_read=false,
telegram_sent=false, код 0/2. Никаких редиректов, прокси, подмены XFP/Host.
Проверить оба лога и остановить listener независимо от результата:
  systemctl stop wokker-reverse-probe
Удалить созданное оператором правило firewall (если оно было отдельно разрешено),
удалить одноразовый PKI с обеих сторон после окончания.

ВАЖНО: этот тест нельзя выполнить из нашего облака вместо Amvera.
Документация Amvera CLI не подтверждает exec в текущем контейнере:
https://docs.amvera.ru/general/cli.html
https://docs.amvera.ru/applications/run.html
Без поддерживаемого exec потребуется отдельный одобренный одноразовый запуск
в тестовом Amvera окружении (приёмка аналогичности сетевой среды отдельно);
не менять текущую prod команду запуска и не пересобирать без решения владельца.
Успех доказывает только защищённое соединение, не право на авто-сбор Vendor,
не наличие новых отзывов и не их доставку.

## Однократный startup probe (только после отдельного согласования выпуска)

Если exec внутри Amvera недоступен, допускается включение диагностического worker в текущем приложении вместо покупки второго проекта. По умолчанию OFF. Конфигурация: `WOKKER_VENDOR_REVERSE_TLS_PROBE_ENABLED=1`, `WOKKER_VENDOR_REVERSE_TLS_PROBE_RUN_ID=<новый UUID>`, `WOKKER_VENDOR_REVERSE_TLS_PROBE_IP=<публичный IPv4 VPS>`, `WOKKER_VENDOR_REVERSE_TLS_PROBE_UNTIL=<RFC3339 UTC не более 15 мин в будущем>`. Отдельные TLS credentials: `WOKKER_VENDOR_REVERSE_TLS_PROBE_SERVER_CA_PEM`, `WOKKER_VENDOR_REVERSE_TLS_PROBE_CLIENT_CERT_PEM`, `WOKKER_VENDOR_REVERSE_TLS_PROBE_CLIENT_KEY_PEM`. Ключ генерируется и передаётся только в закрытом авторизованном канале Amvera, публичные CA/сертификаты можно передать администратору VPS. Входящий TLS guard WOKKER и сервисные секреты не изменяются. Worker ждёт 10 сек, резервирует уникальный persistent marker (переотправка после рестарта исключена), делает одну HTTPS попытку с общим таймаутом 12 сек и выводит только fixed outcome. Никаких произвольных URL/заголовков/HTTP API. После теста выключить и удалить dedicated env credentials; не удалять marker ради повторной попытки. Создать новый UUID только после проверки причины и очередного явного разрешения.

## Ключевой обмен без передачи приватных ключей на iPhone

1. На VPS root создаёт отдельный каталог `/root/wokker-reverse-probe-pki` (0700).
   Локально создаёт только одноразовый серверный ключ и CSR с известным
   публичным IPv4. Серверный ключ остаётся на VPS. Передать оператору только CSR
   (публичный файл). Не использовать ключи браузера/WOKKER.
2. Оператор в отдельной защищённой среде создаёт две одноразовые CA, выпускает
   serverAuth сертификат с IP SAN на проверенный VPS и clientAuth для
   единственного клиента; ключ клиента напрямую в выделенный Amvera secret.
   Передать на VPS только server.crt, client-ca.crt и DER SHA-256 fingerprint
   client leaf (все публичные). Server-ca.crt и client.crt идут в выделенные
   поля Amvera; CA private keys не передаются. Проверить сроки и identity.
3. Только по отдельному согласованию открыть TCP 8443 (без автоматических
   изменений firewall), запустить transient service, выполнить один approved
   startup probe, затем остановить service/закрыть порт и удалить одноразовые
   credentials. В случае ошибки не повторять тот же UUID и не отключать TLS.
