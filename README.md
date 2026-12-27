# WOKKER — корпоративная рабочая система ресторанов

Единая веб-система для работы сотрудников и руководителей сети: рабочий стол, управление персоналом, расписание, табель, продажи, контроль, заказы, обучение и интеграции. Ресторанные данные доступны в пределах серверных прав сотрудника. Telegram — канал отдельных уведомлений и отчётов, а не основной интерфейс системы.

## Отсутствие оценки в полной выдаче Vendor (кандидат, OFF)

В отдельном opt-in режиме `WOKKER_VENDOR_PERIODIC_TERMINAL_MISSING=1` только действующий standing scope допускает исчезновение из полной, независимо проверенной выдачи. Это означает «снята из выдачи», не доказанное оспаривание и не дата публикации. Реальная подмена рейтинга, точки, отображаемой даты, неполное покрытие/пагинация и неясный источник по-прежнему останавливают работу. Для двух территорий WOKKER отдельно под транзакционными блокировками допускает только точные исчезнувшие записи в терминальных состояниях baseline/sent/suppressed, без незакрытых pending/attempted/unconfirmed/deferred. История отправки и минимальный технический идентификатор сохраняются, видимость становится false; точное повторное появление не создаёт повторную очередь. Новые текущие наблюдения проходят прежние проверки первого наблюдения, категории, комментария, матчинга, разрешения и claim. Это не меняет исторические агрегаты или Telegram. Для действительных рейтинговых отчётов используется отдельная фактическая выдача агрегатов, без пересчёта по уведомлениям.

Включать только после отдельного согласования VPS и Amvera с выключенной отправкой, актуальной сверки и проверки обоих компонентов; см. [runbook](docs/vendor-periodic-staging.md). При неполноте, нетерминальном исчезновении, потере/несовпадении служебного списка или смене grant требуется сверка владельца, не переустановка базы. Настройки и production этим PR не меняются.

### Опциональная ранняя публикация снимка (OFF)

Отдельный исходный флаг `WOKKER_VENDOR_PERIODIC_EARLY_PUBLISH=1` предназначен только для существующего standing/partial режима с уже проверенными 5-минутным циклом и 30-секундным внутренним FAST_PULL. Не меняет период обращения к Vendor, полноту снимка, TLS, конечную проверку, разрешения, first_seen, повторное подтверждение комментария, 225-секундную границу claim или отправителя. Раньше ограничивает работу с комментариями (не более 16 фактических DOM-проверок за цикл и динамический запас времени на полный final guard, публикацию, внутреннее чтение и доставку). Непроверенные записи явно остаются scan_budget; никакой подстановки пустого комментария. В текущем процессе очередь проверок вращается по давности фактических попыток среди действующих witness, с самым ранним first_seen при равенстве; после рестарта начальное состояние консервативно восстанавливается из последнего валидного proof. Не создаёт дополнительного постоянного списка идентичностей и не знает, какой witness уже доставлен. Неполный источник или неудачный final guard по-прежнему останавливает цикл.

### Диагностика этапа автоматического приёма Vendor

Если обычный статус `unavailable_or_unconfirmed`, отдельный фиксированный журнал `Vendor intake diagnostic: phase=... category=...` различает чтение health/снимка, проверку старого receipt, подготовку, proof/claim и ACK. Никаких raw ID, комментариев, секретов, SQL или текста исключений. Не меняет интервалы, повтор, разрешения, правила приёма/отправки или состояние очереди; неизвестный тип ошибки остаётся `unexpected`.

### Неопределённая обычная попытка Vendor (OFF)

Отдельный owner-only режим `WOKKER_VENDOR_ORDER_ALERT_QUARANTINE=1` при выключенных отправщиках предназначен для одной обычной unconfirmed попытки. Сверка показывает ресторан, оценку, время claim и proof state; свежий digest требует явного согласия «никогда не повторять». Отдельная immutable таблица связывает exact ordinary claim, origin receipt, proof, owner/pins/route; не используется таблица cutover для обычного сообщения. Статус остаётся unconfirmed, receipt NULL, повтор запрещён; последующие не затронутые наблюдения обрабатываются прежними правилами. Не является подтверждением доставки и не хранит raw Telegram link. До отдельной SQL миграции, проверки и согласования OFF.

## Отчёт Яндекс Еды и Деливери

Для выбранного владельцем расписания первой территории `WOKKER_YANDEX_RATINGS_VENDOR_ONLY_SCHEDULE_ID=<UUID>` предусмотрены две карточки по 6 ресторанам без Карт. Пн/Ср/Пт в 15:30 МСК за 3/2/2 закрытых дня. На 28 декабря требуется 42 подтверждённых ячейки за 25–27 декабря по 14 точкам и отдельный свежий снимок рейтингов сети с точным прогнозом для шести точек. Отсутствие данных блокирует соответствующую карточку даже после 15 минут ожидания. [Порядок приёма и проверки](docs/wokker-yandex-release.md). По умолчанию выбор выключен. Проверка не запускает сбор и отправку.

## Модули

| Раздел | Назначение | Документация |
| --- | --- | --- |
| WOKKER Users / портал | Единый вход, рабочий стол, профиль, новости, справочник ресторанов и разрешённые переходы | [Единый портал](docs/unified-portal.md) |
| Админ-панель | Сотрудники, рестораны, доступы, настройки и журнал операций согласно правам | [Доступы платформ](docs/admin-platform-access.md), [серверная политика](utils/auth_helpers.py) |
| WOKKER Расписание | Планирование и публикация смен, личный и командный график, назначения на разные точки, явки iiko | [Расписание](docs/wokker-schedule-v1.md), [назначения](docs/wokker-schedule-cross-assignments.md), [мобильное расписание](docs/mobile-roster-v7-rollout.md), [охват явок за сегодня и вчера](docs/iiko-roster-network-mapping.md), [сверка активных точек и сотрудников перед истечением карты](docs/iiko-identity-review-export.md) |
| WOKKER Табель | Учёт времени, согласование, начисления, индивидуальные ставки, экспорт и платёжные реестры | [Порядок выпуска](docs/attendance-release-runbook.md), [реестры](docs/timesheet-payment-registers.md) |
| WOKKER Sales | Продажи, план-факт, исторические периоды, разбивка по каналам, рейтинг продаж, Excel и iiko | [Интеграция iiko](docs/sales-iiko-network.md), [Telegram-отчёты](docs/sales-telegram-schedule.md) |
| WOKKER CONTROL | Проверки, чек-листы, фото, отчёты, чеки и задания тайного гостя | [Проверки выпуска](docs/control-release-checklist.md), [безопасность](docs/control-v3-security.md) |
| Заказы | Заявки ресторанов, согласование и взаимодействие с поставщиками | [Заказы](docs/supplier-orders.md) |
| Медкнижки и Академия | Сроки медосмотров и документов, материалы и обучение | [Мобильные медкнижки](docs/mobile-medbooks-draft/README.md), [Академия и права](docs/admin-platform-access.md) |
| Мобильный клиент | Нативный Android без WebView; на iPhone — веб-приложение/PWA | [Исходники Android](android-native/), [приоритет первого открытия Sales в клиенте](android-native/sales-parity.md), [аудитория OTA](docs/android-update-audience.md) |
| Уведомления и отзывы | FCM, Web Push и Telegram, в том числе настройки получателей, событий и расписаний доставки | [Единые уведомления](docs/wokker-notifications-release.md), [Яндекс](docs/wokker-yandex-release.md) |

Некоторые документы описывают исторические этапы или планы выпуска, а не текущее состояние production. При расхождениях ориентируйтесь на актуальный код, точный SHA релиза и проверенное окружение.

## Роли и разграничение доступа

- **Суперадминистратор** — сетевое управление, права и интеграции.
- **HR / руководитель проекта** — рабочие разделы сети в рамках разрешений конкретного модуля; специальные HR-операции не наследуются руководителем проекта.
- **Территориальный управляющий (ТУ)** — рабочие данные своей территории. При явно назначенном `admin_access` доступна ограниченная десктопная админ-панель: сотрудники и рестораны своей территории; создание и редактирование сотрудников требуют прежних индивидуальных прав. Нет сетевых настроек, управления правами, глобального аудита и сброса паролей через этот территориальный режим. Смешанные назначения, которые нельзя однозначно ограничить территорией, не раскрываются.
- **Управляющий сменой** — свой ресторан и разрешённые действия.
- **Сотрудник** — личные данные и разрешённые рабочие разделы.
- **Специалист по стандартам** — только разрешённые профильные модули, включая отдельно выданный доступ к медкнижкам; командное расписание не открывается.
- **Тайный гость** — назначенные проверки CONTROL, без расширения доступа к другим корпоративным разделам.
- **Поставщик** — отдельный ограниченный вход к своим заказам.

Отображение кнопки не заменяет авторизацию. Сервер повторно проверяет действующую сессию, роль, выдачу права, объект и территорию на каждом защищённом запросе. Справочник ресторанов не выдаёт права на чужие рабочие данные, а отдельно разрешённый доступ в модуль не даёт прав других модулей.

## Состояние проекта — 25.12.2026

Снимок на базе `main` после PR №626 (`178b0b6`); его запуск в Amvera пока не подтверждён, предыдущий №623 запущен. Состояние кода отличается от утверждения о текущей доступности всех функций:

| Направление | Подтверждённое состояние и следующий шаг |
| --- | --- |
| Территориальная админ-панель | PR №623 слит, сборка Amvera запущена. Территориальный контракт и десктопный сценарий проверены на изолированном PostgreSQL и в браузерных тестах; вход реального ТУ нужно проверять отдельно. |
| Android | OTA 1.0.8 (versionCode 19) опубликован для всех допущенных пользователей. Это доступность обновления, а не подтверждение, что все его установили. Запуск именно подписанного APK на физическом устройстве отдельно не подтверждён. |
| Расписание и явки | Нативное расписание и фактические явки подключены; сохранены действующие ролевые ограничения. Сверка полноты данных iiko и защита от ошибок продолжаются. |
| Sales и Sync Core | Расчёт чеков по каналам и заполнение исторических пропусков остаются в работе; нулевое значение не должно подменять отсутствие данных. [Sync Core](docs/WOKKER_SYNC_CORE.md) и [CLI исторического импорта](scripts/sales_iiko_history.py) описывают защиту снимков и контролируемую сверку. Наличие кода не доказывает полноту истории или снижение задержек в production. |
| Первый вход | Реализован режим индивидуального временного пароля; выключен. Требуются отдельная подготовка БД и согласованное включение. В карточке сотрудника предусмотрен отдельный сброс по серверному разрешению с подтверждением, прекращением прежних сеансов и одноразовым показом замаскированного временного пароля; неопределённый ответ не повторяется автоматически. Существующие пароли автоматически не изменены. Диагностический пакет №624 (первый вход и кэш iiko) включён в объединённый PR №626, слитый в main. Одноразовая диагностика первого входа и кампания остаются выключенными; слияние не подтверждает их запуск. [Инструкция](docs/wokker-employee-first-login.md). |
| Единые уведомления | Код массового режима и схемы подготовлены, новый режим выключен; рабочая БД и очереди ещё не готовы к переключению. Нужна отдельная проверка физической доставки FCM/Web Push и актуальных версий клиентов; публикация APK не включает этот режим. [Инструкция](docs/wokker-notifications-release.md). |
| Яндекс Vendor | Наблюдения из разрешённой видимой страницы, территориальная маршрутизация и доставка отдельных отзывов в Telegram проверялись. На отдельном VPS два supervised чтения подтвердили 123/123 оценки 14 активных точек обоих сервисов. 26.12.2026 в 00:29 МСК одноразовый mTLS Amvera→VPS прошёл с обеих сторон; временные ключи удалены, порт закрыт. Автономный сбор и отправка без оператора ещё не подтверждены. [Сборщик](docs/wokker-vendor-visible-robot.md). |
| Яндекс Карты и сводки | Подготовлены настройки источников, рейтинги и расписания отчётов; постоянный автоматический сбор Карт требует полномочий на источник. Не считать отчёт, синтетические данные или тестовое сообщение доказательством реального получения новых отзывов. [Порядок подключения](docs/wokker-yandex-release.md). |
| Web Core | Изолированная экспериментальная QuickJS/Wasm-проверка фиксированных тестовых данных. Успешный запуск лабораторного сценария на Amvera не означает поддержку произвольных сайтов, автономное подключение Vendor или подтверждённую браузерную изоляцию. |
| Проверки безопасности | [CVE-2026-137940](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9) остаётся открытой (Pillow ≤13.0.0, исправление заявлено в 13.1.0). На 27.12.2026 [PyPI](https://pypi.org/project/pillow/) и [официальные релизы](https://github.com/python-pillow/Pillow/releases) показывают 13.0.0; исправленная стабильная версия ещё не опубликована. Проверяемые пути обработки фотографий, PDF и XLSX не вызывают ImageMath. Это ограничение поверхности обработки, а не исправление библиотеки. После публикации стабильного исправления проверить совместимость, обновить нижнюю границу Pillow и повторить аудит без исключений. |
| Внешние изображения | Фото CONTROL и вложения PDF открываются только декодерами JPEG/PNG. Предел на изображение 5 МиБ, 20 млн пикселей и один кадр. Декодирование внутри процесса не обеспечивает изоляции памяти или CPU. Импорт табелей и продаж пропускает рисунки XLSX. При обновлении openpyxl проверить совместимость внутреннего API чтения объединённых ячеек через `python -m pytest tests/test_image_inputs.py tests/test_attendance_preview.py`. |
| Сборка Amvera | В кандидате ускорения выбран облегчённый Dockerfile, полный диагностический образ сохранён. Выпуск только после отдельного согласования отключения локального Firefox preflight либо достоверной проверки завершения текущего one-shot. [План перехода](docs/amvera-build-profiles.md). |

Зимнее оформление десктопа и iPhone при включённой теме приходит в HTML с общим CSS. [Кадры и замеры первого отображения](tests/browser/winter-evidence/README.md).

Перед рассмотрением прав legacy News см. [проверку RLS, репетицию недостающих примитивов и границы исправления](docs/news-rls-review.md). Реальная установка DDL и запуск отправителей заблокированы до сверки и восстановления копии; существующие флаги не меняются.

## Технологии и структура

- Сервер: Python 3.11, aiohttp; PostgreSQL (psycopg2/asyncpg). GitHub Actions проверяет PostgreSQL 16 и, для отдельных контрактов, 17.11.
- Веб-клиент: HTML, CSS, Vanilla JavaScript, PWA; Chromium и WebKit в CI. Android — отдельный нативный Java-клиент (Android Views). FCM-реализация выделена в отдельную конфигурацию сборки.
- Интеграции: iiko, Telegram Bot API, Web Push/VAPID, Firebase, отдельный контур Яндекс. Сторонние API и данные подключаются только в требуемых режимах, с проверками области доступа.
- Развёртывание: Docker / Amvera; `amvera.yaml` задаёт одиночный контейнер, порт 8080 и точку постоянного хранения `/data`.

| Путь | Содержание |
| --- | --- |
| [app.py](app.py), [config.py](config.py), [db.py](db.py) | Точка входа, конфигурация, доступ к БД и запуск |
| [routes/](routes/) | API, вход, модули портала и интеграции |
| [utils/](utils/), [middleware/](middleware/) | Авторизация, ограничения запросов, расчёты и сервисная логика |
| [frontend/](frontend/) | Адаптивные веб-экраны, PWA и рабочий стол |
| [database/](database/), [migrations/](migrations/) | SQL и управляемые миграции |
| [android-native/](android-native/) | Исходники, сборка, тесты и обновления Android |
| [web_core_fixture/](web_core_fixture/) | Изолированные синтетические эксперименты Web Core |
| [scripts/](scripts/), [ops/](ops/) | Диагностика, импорт, эксплуатация |
| [tests/](tests/), [tests/browser/](tests/browser/), [.github/workflows/](.github/workflows/) | Python, PostgreSQL, браузерные и интеграционные проверки |
| [docs/](docs/), [docs/sql/](docs/sql/) | Инструкции, контракты, планы выпуска и отдельные схемы |

## Локальный запуск

Нужны Python 3.11 и отдельная тестовая PostgreSQL. Не используйте рабочую БД, настоящие учётные записи, ключи провайдеров или Telegram-темы в разработке.

```bash
git clone https://github.com/nakonechnc34-code/telegram-bot.git
cd telegram-bot
python -m venv .venv
source .venv/bin/activate
cp .env.example .env
# Заполнить .env только параметрами изолированного окружения.
python -m pip install -r requirements.txt
python app.py
```

В Windows для PowerShell используйте `.venv\Scripts\Activate.ps1`. При штатном первом запуске с пустой базой приложение устанавливает миграции и создаёт первого суперадминистратора из `ADMIN_LOGIN` и `ADMIN_PASSWORD`. Ошибка миграции останавливает запуск. Не выключайте миграции для обхода ошибок.

```bash
curl -f http://localhost:8080/api/health
```

Проверка здоровья приложения и БД не подтверждает работоспособность внешних поставщиков, флагов и доставки.

### Docker

```bash
docker build -t wokker-bot .
docker run --rm -p 127.0.0.1:8080:8080 --env-file .env wokker-bot
```

Для кандидата Amvera используется `docker build -f Dockerfile.lean -t wokker-lean .`; обычный `Dockerfile` сохраняет полный образ для диагностики и отката. Lean отличается от префикса полного образа только проверяемой заменой Python Playwright wheel на фиксированный Node из уже закреплённого fixture build-stage; приложение, CA, шрифты и offline Web Core сценарии сохраняются. Полный Dockerfile не изменён; локальный браузерный preflight требует full. [Условия выпуска и откат](docs/amvera-build-profiles.md).

### Основные параметры

Используйте [образец окружения](.env.example). Реальные значения хранятся в защищённом хранилище; `.env` не коммитится.

| Переменная | Назначение |
| --- | --- |
| `DATABASE_URL` | Подключение PostgreSQL |
| `ADMIN_LOGIN`, `ADMIN_PASSWORD` | Явно задайте для первичной установки |
| `ENV`, `PORT` | Окружение и порт (8080 по умолчанию) |
| `RUN_MIGRATIONS` | Штатные миграции включены по умолчанию |
| `TRUSTED_PROXY_CIDRS` | Только подтверждённые сети доверенного прокси |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` | Web Push при согласованной настройке |
| `SENTRY_DSN` | Необязательный мониторинг ошибок |

Модульные переключатели, отдельные SQL-схемы и секреты описаны в инструкциях [первого входа](docs/wokker-employee-first-login.md), [единых уведомлений](docs/wokker-notifications-release.md), [Android OTA](docs/android-update-audience.md), [iiko](docs/sales-iiko-network.md) и [Яндекс](docs/wokker-yandex-release.md). Не включайте новые функции только потому, что их код уже в main. Флаги и реальные значения среды перепроверяются перед каждым включением.

## Тестирование

```bash
python -m pip install -r requirements.txt
python -m compileall -q app.py config.py db.py routes utils middleware tests
python -m pytest tests/ -q -rs
bash -n scripts/backup_postgres.sh scripts/verify_restore_postgres.sh
python -m pip install --upgrade 'setuptools>=84.1.0' pip-audit
python -m pip_audit
```

Полный тестовый прогон может пропустить сценарии PostgreSQL без настроенного отдельного тестового экземпляра; смотрите причины пропусков и конфигурацию соответствующих [workflow](.github/workflows/). Не направляйте тесты на production.

Браузерные тесты (Node.js 22; отдельная локальная тестовая среда):

```bash
cd tests/browser
npm install --no-audit --no-fund
npx playwright install --with-deps chromium webkit
npm test
```

Для WebKit используйте список сценариев из [control-mobile-webkit.yml](.github/workflows/control-mobile-webkit.yml). Для Android из корня репозитория:

```bash
# JDK 17+; для сборки Android SDK Platform 35, Build Tools 35.0.0.
bash android-native/test.sh
bash android-native/build.sh
```

Это базовая неподписанная сборка, не инструкция публикации OTA. Для выпуска используйте актуальную конфигурацию Android/Firebase, версию и существующий ключ подписи; см. [FCM-сборка](android-native/fcm-production/README.md). Не переносите ключ или пароль подписи в репозиторий. Проверяйте отдельно реальный подписанный APK, разрешения, отзыв сессии, обновление и доставка на устройстве.

Инструкция исторической сверки Sales (без записи): параметры `--coverage` и `--preview-totals` документированы в [CLI](scripts/sales_iiko_history.py). Preview одной точки охватывает не более семи дней; импорт с `--apply` — отдельная разрешаемая операция.

## Безопасность и эксплуатация

- Серверная авторизация по действиям и объектам, защита ролей и территории; отдельные сессии модулей и отзыв доступа.
- Ограничение запросов и входа, XSS-защита, защита пути и заголовки CSP/HSTS/X-Frame-Options.
- Журнал админ-действий; изоляция чувствительных данных, минимальные права БД и RLS в отдельных новых схемах.
- Не отключать TLS, браузерную изоляцию, RLS или аудит ради запуска интеграции. При отзыве доступа, ошибке источника или неполном ответе — остановка либо сохранение последнего подтверждённого снимка согласно контракту.
- Резервное копирование и репетиция восстановления — [операционный регламент](docs/operations.md). Не публиковать дампы, персональные данные и ключи в GitHub, CI, логах или документации. Существование скриптов не подтверждает наличие актуальной резервной копии.

## Правила выпуска и актуализации README

1. Разработка — отдельная ветка и PR; узкие изменения, тесты реального пользовательского сценария и проверка CI точного SHA. Не считать пропущенные сценарии или синтетическую проверку подтверждением production.
2. Перед изменениями БД проверить резервирование и восстановление либо зафиксировать отдельное согласованное исключение; SQL, миграции и флаги включать только по согласованному плану.
3. Main и автодеплой Amvera — только по отдельному подтверждению владельца. Проверять запуск и `/api/health`, функциональные сценарии, внешние источники и готовность отката. Результаты CI доступны на вкладке [Actions](https://github.com/nakonechnc34-code/telegram-bot/actions).
4. После каждого существенного изменения модулей, ролей, интеграций, способов запуска, версий клиентов или режима выпуска обновлять этот README и связанные релизные заметки в том же PR. Указывать дату, точный проверенный коммит в отчёте выпуска, состояние флагов и ограничения. Отдельно различать код в main, деплой, включение и проверку на реальных данных.


### Yandex: явное уточнение уже отправленного рейтинга

Сначала выпускается код с выключенным флагом (новый DB witness допускает точное защищённое отношение, если оно установлено). Затем, после отдельного согласования ручной миграции `docs/sql/wokker-yandex-rating-corrections.sql` и включения `WOKKER_YANDEX_RATINGS_CORRECTION=1` владелец desktop-портала может проверить свежие данные и отдельно отправить уточнённую карточку рейтингов для сегодняшнего подтверждённого слота неизменённого расписания либо явно выбранного вчерашнего слота до истечения 24 часов с назначенного времени. Вчерашнее уточнение разрешается только на основе свежих полных данных обоих источников и количества пятёрок для каждой точки; новая карточка явно датирована сегодняшним днем и ссылается на прежнюю отправку. Нет автоматического повторения отчётов. Требуются прежнее разрешение отправки, действующая сессия владельца, текущая карта/территория и исходная тема. Недоступные рейтинги/пятёрки остаются пустыми. Одна отправка на версию отображаемых данных; повтор снимка с новой меткой времени не разрешает дубль. Сводка жалоб, исходная запись отправки и время расписания не меняются. Неподтверждённая попытка не повторяется. Откат — выключить флаг; таблицу/историю не удалять.

### Vendor: проверка защищённого транспорта без отправки

Отдельная операция `preflight` в существующем token endpoint проверяет текущую защищённую TLS-границу, credential и закреплённые owner/binding/mapping/territory при выключенной отправке. Только пустое JSON-тело, только фиксированный `ready`; не читает очередь или отзывы, не меняет БД и не отправляет Telegram. [Порядок проверки и границы автоматизации](docs/wokker-vendor-observation-preflight.md).

### Vendor reverse TLS diagnostic (optional, OFF)

A one-shot synthetic check for an explicitly authorized outbound Amvera→VPS HTTPS connection. It does not collect Vendor data, publish messages, access the database or weaken the existing inbound transport. See [operator surface and trust boundaries](docs/vendor-reverse-tls-probe.md). A successful check alone is not proof of provider authorization or autonomous delivery.


### Vendor: синтетический pull снимка и устойчивый ACK (без запуска)

[Локальный mTLS fixture и границы следующего этапа](docs/vendor-reverse-snapshot-fixture.md) проверяют протокол GET → транзакция существующего order-observation ingest → ACK хеша снимка. Не создаётся вторая бизнес-очередь, внешнего endpoint/worker нет, реальный сбор и Telegram не подключаются. Новый транспорт не запущен.


### Vendor: явно разрешённая первая baseline через VPS (OFF)

[Операторский запуск](docs/vendor-reverse-snapshot-supervised.md): один полный supervised снимок, новый mTLS, временный listener и startup worker. Он может установить только пустую тихую baseline либо подтвердить её точный replay; `SEND=0`, без pending/Telegram. Код не активируется по умолчанию; настоящее наблюдение/разрешение источника и выпуск проверяются отдельно.

[Смена дня существующей базы](docs/vendor-reverse-snapshot-rollover.md): отдельный временный режим с owner-only read-only сверкой, явным подтверждением digest и проверкой изменений под блокировками. Ранее ожидающие оценки не сбрасываются: только точное повторное наблюдение допускает по одному явно подтверждённому восстановлению прежнего durable claim, после явной операторской сверки видимого комментария или подтверждённого отсутствия, без повторной попытки неопределённой отправки. По отдельному подтверждению владельца весь точный набор просроченных pending (>24 ч), без неопределённых попыток, можно терминально закрыть без отправки, сохранив hash, ресторан, оценку, день и first_seen, с отдельной повторной сверкой перед сменой базы. Новые unseen на границе даты — тихая база, не история для рассылки. Отдельный временный CURRENT_ALLOWED=1 допускает подтверждённую same-day сверку: сначала полный снимок без ACK/рассылки, затем по одному точному текущему pending после ручной проверки комментария, затем отдельный ACK точного снимка при пустой очереди. Без новых попыток для прежних sent/uncertain, без истории или чужой территории. Автосбор не включён. При выключенных флагах поведение прежнего источника и sender неизменно; production не проверен новым кодом.

Проверка VPS после №641: supervised снимок 74 строк/14 точек, обе службы; перенос остановился до сетевого bind из-за фактического root-owned POSIX ACL системных credentials. [Узкий ACL-фикс и проверка без сети](docs/vendor-reverse-snapshot-supervised.md) сохраняют выделенного пользователя, точные пути/имена, pinned TLS, старый private reader и запрет рассылки. Следующий рабочий запуск требует отдельного разрешения и свежего снимка.

Владелец может без изменения настроек и дополнительного перезапуска открыть «Отзывы и жалобы» → «Проверить готовность транспорта»: отдельные агрегаты существующего order feed/старого потока, совпадение pins и структурные варианты baseline/продолжения. Monotonic ingestion существующего feed пока не включён; reset запрещён.

Подготовка Vendor V2: [две отдельные территории, без повторной истории и изменения рейтингов](docs/vendor-observation-territories.md). Функция OFF, требуется отдельная SQL-миграция, подтверждение второй группы и разрешённые supervised проверки.

Подготовка Vendor: [постоянное разрешённое чтение, mTLS staging и диагностика/alert](docs/vendor-periodic-staging.md). По умолчанию OFF; автоматическая отправка отзывов не включена, разрешение источника и identity/comment contract остаются обязательными.

Подготовка Vendor: [автоматический приём разрешённых staged-снимков и точный ACK](docs/vendor-periodic-intake.md) — OFF, отдельная SQL-миграция/разрешение, автоматическая отправка отзывов не реализована.

### Vendor: подтверждённое включение второй территории без потери новых наблюдений (OFF)

`WOKKER_VENDOR_TERRITORY_CUTOVER_ALLOWED=1` — отдельный owner-only
режим поверх ранее подтверждённых двух территорий. Старое длинное имя
`WOKKER_VENDOR_OBSERVATION_TERRITORY_CUTOVER_ALLOWED` совместимо, но при
разных значениях обоих имён режим закрыт. Только свежий защищённый
полный снимок текущего дня: точная сверка показывает новые потенциально
подходящие наблюдения отдельно для двух групп, предыдущий день и исключённые
категории. После явного подтверждения exact HMAC одной транзакцией включает
вторую территорию и фиксирует новые текущие ожидающие записи с неизменяемыми
маршрутами. Старые отправки не повторяются, Telegram/ACK не вызываются.
Без подтверждения или при изменении снимка/маршрутов, неполном охвате,
потере наблюдений, pending/uncertain — отказ. Подпись времени активации
использует реальное серверное время. Ранее не виденное наблюдение не является
доказательством времени публикации отзыва; комментарий проверяется отдельно.
Автоматическая отправка отзывов не реализована. См. [порядок включения](docs/vendor-observation-territories.md).

### Vendor: optional per-order comment proof transfer (OFF)

Separate root-managed permission for authorized visible guest comment transfer, strict current-day exact order witness, sanitized bounded proof and dedicated pinned mTLS lease. Existing source metadata-only and manual receiver unchanged OFF. No stable feedback ID or publication time claims; no automatic sending. See [source runbook](docs/vendor-periodic-staging.md).

### Vendor: separate automatic order-observation alerts (OFF)

Independent opt-in one-at-most-once notification attempt for an exact new order observation with verified per-order comment/absence and frozen territory. Durable proof digest/attempted claim, no raw DB guest text, no review ID/publication claim, no historic replay, no uncertain retry. Separate approved SQL and real source/Telegram validation required. [Runbook](docs/vendor-periodic-intake.md).

### Vendor: one-time exact current #654 pending recovery (OFF)

Private owner-approved manifest, exact current visible per-order proof, separate batch send approval and immutable attempted claims. Preserves prior sent/history, no blind retry or historical replay, no raw guest comment DB persistence. Separate SQL/transfer permission required; no new observation ingestion or ACK. [Runbook](docs/vendor-periodic-intake.md).

### Vendor: неопределённые попытки (без повторной отправки)

Отдельный режим `WOKKER_VENDOR_CUTOVER_QUARANTINE=1` (по умолчанию OFF), требует отдельной миграции [quarantine SQL](docs/sql/wokker-vendor-cutover-quarantine.sql). При выключенной отправке и **после истечения** исходного разрешения владелец сверяет и явно фиксирует запрет повтора точных неизменяемых попыток. Их статус остаётся attempted/unconfirmed; подтверждение Telegram не выдумывается. Нетронутые записи проходят новую точную сверку и разрешение чтения/отправки. В этом режиме каждая операция HTTP выполняет одну попытку; до необратимого claim проверяется запас 75 секунд до минимального срока lease/разрешения. UI последовательно запрашивает следующие под первоначальным точным разрешением и останавливается при неопределённости; при закрытии страницы не продолжает автоматически. Независимый автоматический приём и отправка новых наблюдений игнорируют только точные утверждённые запреты повтора, не остальные неопределённые попытки. Все прежние права, мTLS и проверки источника остаются обязательными.

### Vendor: текущие оценки между эпохами доступа (OFF)

Отдельный режим `WOKKER_VENDOR_CURRENT_GAP_RECOVERY=1` с [условной миграцией origin](docs/sql/wokker-vendor-current-gap-recovery.sql). После завершения текущего #654 backlog только разрешённый #653 auto prepare (без отправки) атомарно принимает свежий текущий снимок, создаёт exact prepared receipt и pending для ранее не учтённых текущих наблюдений. Затем auto prepare выключается; новый режим допускает разовую #659/#660 сверку и защищённое повторное чтение только этих pending с immutable origin FK и фактическим временем активации. История, уже отправленное и неопределённые попытки не повторяются, обычные auto-alert claims не смешиваются. Разрешение на чтение и отправку отдельное. Режим не утверждает дату публикации/first-seen источником, не заменяет разрешение и не переводит старый снимок в ACK. После завершения старый auto receipt подтверждается только точным источником; при недоступности может стать superseded_unconfirmed, но не falsely acknowledged. Подробнее [операционный порядок](docs/vendor-periodic-intake.md).

### Vendor: раздельная обработка неподтверждённых комментариев (OFF)

`WOKKER_VENDOR_PERIODIC_PARTIAL_PROOF=1` отдельно на разрешённом reader/listener и WOKKER, только с новой действительной эпохой и [immutable deferred migration](docs/sql/wokker-vendor-deferred-comment.sql). Полный снимок остаётся достоверным только после повторной сверки DOM, авторизации, фильтров, количества и точных карточек. Неоднозначный текст конкретной подтверждённой карточки получает явный `unverified` без текста (не отсутствие). WOKKER записывает exact deferred claim-free pending и proof HMAC, не подтверждает доставку, остальные доказанные отправляет в свои темы. ACK означает передачу всего снимка с сохранёнными отложенными записями, не отправку. Свежий exact reread в той же эпохе может завершить отложенную запись не более одной попыткой; прошлый день/истекшая эпоха остаются неподтверждёнными, видимыми отдельно. Неопределённые Telegram попытки всё ещё блокируют повтор. Metadata-only witness ledger переживает разрешённый restart, без raw comment. Старая строгая политика OFF по умолчанию, старые ручные потоки не подавляют durable deferred. См. [операционный порядок](docs/vendor-periodic-intake.md).


### Vendor: ограниченное восстановление чтения при росте списка

Только в разрешённом обычном partial-режиме после точной проверки выбора ресторанов — короткое пассивное ожидание трёх одинаковых видимых итогов и числа DOM-карточек (до шести проб, пяти секунд ожидания), без лишнего refresh, запроса, применения фильтра или пагинационного клика. Полный штатный проход и проверки идентичности остаются. При доказанном росте общего числа неполный снимок и proof отбрасываются полностью; допускается не более двух подряд штатных 5-минутных отсрочек после проверенной базы той же даты и эпохи, не старше 15 минут на момент отсрочки. Transport остаётся закрыт, десятиминутный TTL не меняется, прежняя база/ledger byte-identical. Третий рост подряд, снижение total/DOM-count, неоднозначная структура, права/авторизация/фильтры/идентичность и статическая ручная exact recovery строго останавливаются. Фиксированные коды журнала без данных гостей; режимы отправки и миграции не меняются. [Runbook](docs/vendor-periodic-intake.md).


### Vendor: закрытие прежнего точного ожидания без отправки (OFF)

Отдельный optional `WOKKER_VENDOR_CUTOVER_DISPOSE=1`: только владелец, когда все отправщики/автоприём выключены, после истечения точной квитанции предыдущего московского дня. Под общей блокировкой сверяются неизменяемый manifest SHA, весь pending список, owner/pins/route/дата, отсутствие попыток/claims и точный HMAC подтверждения. Только эти pending переходят в терминальный `suppressed` без отправки, raw order numbers очищаются по существующей политике, история/маршруты/квитанции не удаляются. Новые снимки, настройки, source permission и автоматическая отправка не меняются; отдельное согласие на включение остаётся обязательным.

### Vendor: защищённая передача exact recovery receipt без ручной пересылки (OFF)

Отдельный optional `WOKKER_VENDOR_PERIODIC_RECOVERY_MAILBOX=1` после root provisioning текущей эпохи, двух маршрутов и точного TLS leaf pin. Только уже разрешённая владельцем неизменяемая DB квитанция подписывается действующим клиентским ключом Amvera (domain-separated RSA-PSS), передаётся одной попыткой по существующему pinned mTLS и проверяется повторно выделенным reader. Atomic mailbox с отдельным доступом без root helper; не передаёт ключи или guest text. Просроченный/неподтверждённый или неоднозначный proof не допускает отправки, обычное чтение может продолжиться в той же действующей эпохе. Старый ручной режим отдельно, Telegram SEND/ACK/claim не меняются. Отдельные причины отказа owner-авторизации до создания квитанции видны в интерфейсе; неопределённый ответ БД/сети не означает отсутствие квитанции, не повторяется автоматически. Активная точная квитанция читается после полной проверки списка, до длинной очереди обычных комментариев; при нехватке времени, изменении цели или непроверенном комментарии выдаётся только агрегатный код, защищённое доказательство не публикуется. [Runbook](docs/vendor-periodic-intake.md).

Owner-сверка комментариев показывает фиксированную стадию отказа: снимок, защищённый proof, контекст, квитанция, несовпадение доказательства/очереди. Это только read-only диагностика; отправка, HMAC, mTLS, сроки и маршруты без изменений.


Optional `WOKKER_VENDOR_PERIODIC_ORDER_STANDING=1` (OFF) supports an explicitly
verified standing order-alert authority for at most 31 days within its real
base/provider grant; legacy 24-hour authority unchanged. Exact root grant digest
and exact two-territory route digest derive a new immutable epoch and must match
`ORDER_SCOPE_SHA`/`ORDER_ROUTE_SHA`/ORDER_EPOCH in Amvera. Changed route stops
standing intake. Existing five-minute mTLS leases, ten-minute proof TTL, 225s/75s claim
fences, owner/pins/routes and fail-closed revocation/expiry/provider-error stops
remain. No automatic extension of provider permission or restart, recovery
mailbox/one-off recovery modes are incompatible, no historical replay. Separate
aggregate/rating/forecast source permission still required. [Runbook](docs/vendor-periodic-staging.md).

Vendor ordinary partial scan: optional ordinary per-card reads stop starting at
180 seconds into the 5-minute cycle or 150 seconds after capture, whichever
comes first. Full list/final guard and exact receipt proof are unchanged.
Late/unread comments remain explicitly unverified, all witness markers remain,
and the next cycle prioritizes them. This is a conservative reserve, not a
guaranteed Telegram delivery window; the existing 75-second claim fence remains.

Optional `WOKKER_VENDOR_PERIODIC_FAST_PULL=1` (OFF by default) uses a
30-second poll of the existing private pinned mTLS staging endpoint after
a successful acknowledgement or empty result, exclusively with the enabled
order-alert, source and partial-proof flags. The already-existing checking
interval stays 30 seconds; refusals and errors retain five-minute backoff.
This breaks a stable receiver/reader phase offset without increasing the
five-minute Vendor browser refresh rate, increasing permissions, changing
the exact 225-second freshness / 75-second grant margin, or adding any
provider retry or Telegram claim. At most ten successful/checking polls
per five minutes; each complete cycle still uses the existing authorization,
proof, ACK and deduplication rules. Enable only after independent deployment
approval and verify staging service capacity; not a delivery guarantee.
`lease_margin` means insufficient snapshot freshness or grant time; this cadence
is not an ACK repair. `ack_unconfirmed` and other transfer failures retain
backoff, and owner `last_result`/`last_acknowledged` remain the diagnostics.

Vendor ordinary partial-proof recovery: if an older prepared receipt has
unclaimed pending entries and its 225-second claim margin has elapsed, a
strictly newer complete same-day lease can re-certify precisely those entries
with fresh per-order proofs in the same live epoch and immutable routes. The
original receipt and first-seen remain unchanged. The durable hold is recorded
without any Telegram call; ordinary intake then accepts the newer snapshot,
and the existing claim path rechecks fresh proof. An otherwise valid late lease
may advance the feed with all claims still deferred; the 225-second send margin
is unchanged. Missing/changed proof, revoked permission or prior attempts stop it.
No new schema, source request, historical replay, false ACK, or relaxed TTL.
Applies only in the existing explicitly permitted partial-proof pipeline.


Before an ordinary partial cycle in the final five minutes of a Moscow day,
the reader waits until the real next date without a provider request, retaining
the previous snapshot and checking health. Permission is revalidated during
the bounded wait. Normal strict date/filter checks then apply to the fresh
rolling URL; no wrong-window acceptance or automatic retry.


`WOKKER_VENDOR_ROLLOVER_QUEUE=1` (OFF by default) adds explicit owner-reviewed
staging for first adjacent Moscow day, if a complete fresh snapshot contains
unseen current-day orders. It requires the existing current-gap and quarantine
permissions, same active epoch, exact two-territory route, stable prior-day
overlap and clear unresolved queue. It preserves current unseen eligible
observations as exact prepared pending, not historical publication times and
not a delivery. With this mode the ordinary quiet commit is rejected if such
candidates exist. Missing or unknown comment proof still requires the separate
existing exact current-gap workflow; automatic sender flags are unchanged.


### Vendor: автоматическая смена даты с точными новыми наблюдениями (OFF)

Отдельный `WOKKER_VENDOR_PERIODIC_ROLLOVER_CURRENT=1` синхронно на reader и WOKKER, только при действующем разрешении на видимое чтение и комментарии, обычных auto prepare/order alerts и partial proof. Соседние московские даты, две полные сверенные выборки одной эпохи ≤15 минут друг от друга и неизменённое покрытие прежнего текущего дня. Только ранее неизвестные текущие наблюдения получают source first-seen witness; это не дата публикации. WOKKER независимо проверяет свою прежнюю точную базу, полный overlap, идентичность, действующие pinned маршруты, pending/uncertain fence и все source proof markers, затем атомарно создаёт обычную prepared receipt. Комментарии проверяет действующий sender; неизвестные остаются unverified/deferred. Без доказательства сохранение прежней базы и ручная проверка обязательны; история не пересылается, старые флаги OFF не меняются.


**Совместимый выпуск Vendor:** режим ручного сохранения первого нового дня,
автоматический режим непрерывной смены даты и резерв времени reader проверяются
вместе. Новые режимы по умолчанию OFF; тихая база не может поглотить подходящие
новые наблюдения при включённой защите перехода даты. Старая история и
подтверждённые запреты повторов сохраняются. Установка reader отдельно от
Amvera, только под действующей точной grant и после проверки хэшей.


### Точная стартовая база Vendor · только будущие наблюдения (OFF)

Отдельный `WOKKER_VENDOR_START_BASELINE=1` только для владельца при остановленных
отправщиках/автоприёме, действующей epoch и закреплённых территориях. Согласованное
количество и контрольный SHA полного списка должны совпасть с защищённым
снимком и с отдельным следующим неизменным снимком в пределах шести минут.
Изменение состава, количества, оценки или точки блокирует фиксацию. Разрешены
только подтверждённые сдвиги отображаемой группы даты (не публикация).
История, идентичности, исходные first_seen/оценки, маршруты, квитанции и запреты
повтора сохраняются. Новые ранее неизвестные идентичности этого согласованного
списка становятся тихой baseline без отправки и raw order numbers, с точной
обычной rollover receipt queued=0. Никаких ACK/Telegram/auto flags при фиксации;
будущие новые подтверждённые наблюдения идут через существующий sender.


### Точная стартовая база с ростом (OFF)

`WOKKER_VENDOR_START_BASELINE_GROWTH=1` разрешает только уникально доказанное исключение не более двух дополнительных строк из двух одинаковых свежих полных снимков (до 100 строк). Сам согласованный SHA и количество не меняются. Только новые текущие строки вне согласованной базы, отсутствовавшие в истории, с точным маршрутом, сохраняются в очереди с неизменяемым claim. Нет отправки, нужен отдельный разрешённый точный комментарий; исчезновение или изменение любой строки блокирует операцию. Не восстанавливает остановленный сборщик, не допускает очистки истории или witness-метаданных.

При отдельно подтверждённом оператором сдвиге всей прежней выборки из «Сегодня» в «Вчера» reader может один раз восстановить источник по точным прежним wire/ledger SHA (`WOKKER_VENDOR_PERIODIC_GROUP_RECOVERY=1`, `..._WIRE`, `..._LEDGER`). Все прежние строки должны сохраниться с неизменными рейтингом, номером и рестораном; новый ряд только «Сегодня». Прежние witness сохраняются как epoch-HMAC метаданные, старый комментарий не используется. В WOKKER отдельный `WOKKER_VENDOR_START_BASELINE_GROUP_SHIFT=1` и exact `..._PRIOR_COUNT`, `..._PRIOR_SET_SHA256` доказывают исходную выборку восстановлением метки даты; из неё уникально выделяется одобренная тихая база. Только две отдельно закрытые владельцем добавленные прежние оценки становятся `suppressed` без отправки, новые текущие (до 10) становятся `pending` с обычным маршрутом. Отдельная миграция не нужна. Флаги восстановления только временные; не закрывают другие оценки и не отправляют сами.

При продлении источникового разрешения прежняя зафиксированная в БД контрольная точка может предшествовать новому разрешению только для этого точного сверенного группового перехода с прежним SHA. Контрольная точка должна быть соседнего дня, не старше 24 часов, с прежними owner/pins/scope; оба свежих снимка обязательно получены в пределах текущего разрешения. Обычная база и рост без доказанного группового перехода не пересекают эту границу; никакой задней даты разрешения и никаких изменений VPS/DB-схемы.


### Исправление двойного HTTP-сжатия мобильной и сезонной оболочки
- Удалены два вызова `response.enable_compression()` из обработчиков мобильного JS и сезонного CSS. Единственный существующий слой сжатия HTTP-ответов WOKKER — `gzip_middleware`; содержимое JS, CSS, HTML и JSON, API, авторизация и данные не изменены.
- Причина подтверждена без внешнего прокси на байтах фактического мобильного JS: при одном объявленном `Content-Encoding: gzip` тело 29 832 байта требовало двух последовательных распаковок (29 804 → 107 061 байт), тогда как identity совпадал по SHA-256 с результатом второй распаковки. Это не ошибка JavaScript.
- Учитываются точное имя кодировки и запрет `gzip;q=0`; сохраняются существующие `Vary` и `Content-Encoding`. Регрессия проверяет исходный сервер и прозрачный прокси, обычные и объединённые сезонные CSS, мобильную HTML-оболочку, JS и синтетический JSON с одним декодированием.


### Первый вход и сброс пароля: код №693 слит, режимы OFF

Утверждённая карточка сброса пароля в оригинальной админ-панели (№689) и двухполевая обязательная смена пароля после обычного входа (№688, включая №679) объединены в одном кандидате. Сценарий «Обновите пароль»: одноразовое 5-минутное разрешение после успешного ввода действующего/временного пароля, атомарное потребление, новый пароль, отзыв старых сессий и рабочий стол без повторного входа. Мобильный legacy сохраняется. Исправлено чтение именованной колонки pending в RealDictCursor (Android и портал), а операторский старт кампании прекращается при RLS, скрывающей состав сотрудников.

Включение только после отдельно согласованных роли, резервной копии и миграций 065/067/068 (четыре таблицы), проверки обратной совместимости на физических устройствах. Слияние кода не запускает кампанию, не сбрасывает пароли и не создаёт рабочие таблицы. Подробнее: [регламент](docs/wokker-employee-first-login.md).

### Пилот объединённого отчёта iiko Sales (OFF)

Кандидат переносит проверенный подход прежнего №559 на актуальную базу. Для одной явно выбранной карточки (`IIKO_SALES_COMBINED_CHECKS_RESTAURANT_KEY`) первый отчёт NET+checks сверяется с независимым итогом по часам: штатно два OLAP-отчёта вместо трёх; если данные не подтверждены — только NET-only fallback, не более трёх отчётов. 429 или Retry-After прекращает запросы, в том числе в обычном режиме выбранной карточки и при переходе на fallback. Общие чеки, скидки, фильтры, схема данных, права и интервал не изменяются. Существующий guard не ослабляется. Синтетическая проверка не заменяет согласованную read-only сверку одной реальной закрытой даты перед отдельным включением; флаг по умолчанию отсутствует. См. [пилот и условия запуска](docs/sales-iiko-network.md).

Перед реальной активацией — отдельно согласованная read-only закрытая дата:
[минимальный протокол и критерии matched](docs/sales-iiko-network.md#минимальная-read-only-сверка-одной-закрытой-даты-перед-пилотом-не-запускалась).


**Кандидат безопасного overlap (OFF):** [отдельный /readyz](docs/wokker-readiness.md) и [общая квота входа](docs/wokker-login-shared-limit.md). Singleton, public health, Docker probe и provider flags неизменны. Блокеры перед Zero Downtime: оба first-login endpoints, общий POST limiter, iiko network pacing, полная матрица фоновых worker/provider claims и old/new schema, реальная маршрутизация Amvera. Пробный выпуск OFF не означает включение overlap. Android CI: после тестового системного обновления APK однократное синхронное relaunch через `am start -S -W`, прежние проверки версии, UI и отсутствия повторного входа сохранены; при ошибке только диагностика, без автоматического повтора.


### Vendor: ограниченная повторная авторизация до отправки

Если PostgreSQL сообщает SQLSTATE `55P03` при проверке уже зафиксированного claim, но до вызова Telegram, тот же процесс может ещё дважды повторить только авторизацию того же claim с повторным получением и проверкой точного доказательства. Срок разрешения, маршрутизация и свежесть не обходятся. После начала вызова Telegram повторов нет; неопределённые старые попытки не переотправляются и не получают вымышленные квитанции. Смена схемы не требуется. Проверки включают изолированное PostgreSQL-соревнование блокировок до и после вызова провайдера.

### Vendor: independent attempted HOLD (OFF by default)
 
Only the current owner may privately preview and explicitly approve exactly one ordinary attempted claim while this new runtime's sender switches are OFF. The five-minute HMAC binds owner, pins, route, original claim/proof, timestamp and state. It is not proof of cancellation, absence of delivery, or old runtime termination. No existing seen/claim/route/receipt is edited; the original attempted remains unknown. If an old already-authorized in-memory token finishes its original invocation, only its actual provider outcome updates the original row under the shared locks. No application may recreate a pending claim for that identity. New runtime always checks the immutable hold before provider entry, even with the feature OFF.
 
Automatic intake, stale-refresh, claim/resume, adjacent-day automatic staging and transfer ACK blockers exclude the exact active held identity. The existing explicit owner-reviewed adjacent-day queue staging (up to 24h gap, unchanged prior-current visible cards, exact wire and live permission) may also exclude that identity, but stages new pending only; no manual recovery/cutover send rules are broadened. Earlier durable deferred pending remain pending, never silently rolled into a baseline. No stale old order is sent from a new-day source lease. Status counts held unknown separately from a no-repeat disposition. Existing uncertain claims without this exact owner hold still block. Old V1 code sees unresolved attempted as a blocker; immutable pending-only claims and shared transaction locks serialize competing workers. After a later exact source lease commits, existing feed and receipt checks reject old tokens before I/O. Old V1's dedicated role attestation also rejects new connections after the new relation is granted; already-attested connections still obey the original token rules.
 
The staged SQL is `docs/sql/wokker-vendor-attempt-hold.sql`, operator-only PG17, empty immutable append-only RLS table, runtime SELECT/INSERT only. No provider calls or data mutation. Separate approval required for migration, feature enable, owner decision, and automatic mode restore. No stop proof or artifact digest is inferred. A source change or outdated/missing proof still blocks under the existing rules; old pending dates are not guessed or silently discarded. A held rating missing from a fresh full snapshot may only refresh visibility under the existing approved missing-mode guard, never become a disputed/deleted/sent state.


### Предзапусковая диагностика обязательной смены паролей (OFF)

Дополнение к №693: фактический runtime preflight проверяет четыре таблицы 065/067/068, effective ACL/RLS, отсутствие доступа Data API, полномочия отзыва четырёх групп сессий и агрегаты пригодности логинов. Диагностика по-прежнему одноразовая, opt-in, read-only; не запускает кампанию и не меняет пароли. [Контрольный лист запуска и отката](docs/wokker-employee-password-launch-checklist.md) требует защищённой реальной backup/restore и физического пилота; synthetic CI не заменяет эти prerequisites.

Защищённая свежая установка использует один атомарный операторский файл после проверки backup/restore и фактического владельца runtime: [четыре таблицы + Data API/default ACL](docs/wokker-employee-ddl-install.md). Не выполнять исторические 065/067/068 отдельно при default grants; новые флаги остаются OFF, активация не входит в выпуск.
