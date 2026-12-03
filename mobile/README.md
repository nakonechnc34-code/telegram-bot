# WOKKER ONE Mobile

Пилотная сборка Android 0.3.0, `versionCode=3`, идентификатор `ru.wokker.one.pilot`. Вход с действующей учётной записью, восстановление сессии, меню по серверным правам и выход работают через Android-мост. Браузерное превью показывает экран входа с отключёнными полями.

- [Архитектура](../docs/wokker-one-mobile/architecture.md)
- [План реализации и приёмки](../docs/wokker-one-mobile/implementation-plan.md)
- [Журнал решений и проверок](../docs/wokker-one-mobile/progress.md)
- [Инструкции для разработки](AGENTS.md)

## Версии

| Компонент | Версия |
| --- | --- |
| Node.js | 24.22.3 из `.nvmrc` |
| Capacitor Android, Core, iOS и CLI | 8.6.3, Splash Screen 8.0.1 |
| Vite, TypeScript, Playwright | 7.3.8, 5.9.3, 1.65.2 |
| JDK | Eclipse Temurin 21.0.13.1+2 |
| Gradle Wrapper, Android Gradle Plugin | 8.14.3, 8.13.0 |
| Android SDK | compile/target 36, минимальный API 24, Build Tools 35.0.0 для Capacitor и 36.0.0 для приложения |

## Сборка

В каталоге `mobile/` настройте `JAVA_HOME` и `ANDROID_HOME`, затем выполните команды. На Linux x64 workflow загружает Temurin с проверкой SHA-256. Gradle Wrapper проверяет контрольную сумму дистрибутива.

```bash
nvm use
sdkmanager 'platforms;android-36' 'build-tools;35.0.0' 'build-tools;36.0.0' 'platform-tools'
npm ci
npm run android:sync
(cd android && ./gradlew :app:assembleDebug :app:lintDebug)
```

APK находится в `android/app/build/outputs/apk/debug/app-debug.apk`. Gradle использует локальную debug-подпись. Для обновления APK одной сборкой поверх другой потребуется одинаковая подпись. Релизная подпись и канал обновлений запланированы отдельно.

GitHub Actions собирает APK при отправке коммита в `feature/wokker-one-native` и публикует артефакт `wokker-one-pilot-android-debug` с SHA коммита, SHA-256, сведениями о подписи и пакете. Срок хранения — 14 дней. Задание эмулятора использует тот же APK, временный TLS-сертификат и отдельную PostgreSQL. Проверяются вход, восстановление после завершения процесса, потеря сети, повторное подключение, выход и повторный вход. [Workflow](../.github/workflows/mobile-android.yml)

## Проверки

```bash
npm run typecheck
npm test
npm exec -- playwright install --with-deps chromium webkit
npm run test:browser
```

Для HTTPS-проверки поднимите новую PostgreSQL 16 на порту 54329. Эти параметры предназначены для одноразовой тестовой базы. Из корня репозитория установите Python-зависимости в отдельное окружение, затем запустите команды из `mobile/`.

```bash
docker run --name wokker-mobile-test-db --rm -d \
  -e POSTGRES_USER=mobile_ci -e POSTGRES_PASSWORD=mobile_ci_fixture \
  -e POSTGRES_DB=wokker_mobile_test -p 127.0.0.1:54329:5432 postgres:16
docker exec wokker-mobile-test-db pg_isready -U mobile_ci -d wokker_mobile_test
npm run test:stand
docker stop wokker-mobile-test-db
```

Стенд запускает существующее aiohttp-приложение с локальной TLS-подписью, применяет его миграции и создаёт синтетические записи и сессии. Проверки проходят через действующие обработчики `/api/health`, фото и PDF CONTROL, Excel SALES и Табеля. Сертификат доверен только Node-процессу теста. Для TLS используется loopback, а внешний `DATABASE_URL` не влияет на DSN стенда. Для выбора Python из виртуального окружения передайте `MOBILE_STAND_PYTHON`.

## Структура

- `src/app/` — запуск и навигация оболочки. `src/ui/` и `public/` содержат оформление и фирменный знак.
- `src/api/` — контракт HTTPS-транспорта, список допустимых операций и обработка JSON, фото и документов. Прототип транспорта модулей проверен стендовым Node-клиентом. Авторизация использует нативный Android HTTP-адаптер с фиксированным origin и узким набором маршрутов.
- `src/platform/` — нативный контракт сессии Android и интерфейс iOS Keychain. Android хранит refresh в AES-GCM с неэкспортируемым ключом Keystore. Access находится в памяти. На iOS запланирован Keychain с `whenUnlockedThisDeviceOnly`.
- `android/` — исходники Gradle и приложения. `cap sync android` генерирует ресурсы из Vite и конфигурацию плагинов. `tests/` содержит проверки оболочки, транспорта, стенд и тест установки.


## Вход на изолированном стенде

Мобильный API включается с `ENABLE_MOBILE_SESSIONS=true`. По умолчанию тестовый APK обращается к `https://127.0.0.1:18443`. Для отдельного стенда с доверенным сертификатом задайте `WOKKER_MOBILE_API_ORIGIN` до запуска Gradle. HTTPS origin проверяется при сборке, перенаправления отклоняются. Официальной пилотной среды со стабильным адресом на этом этапе нет.

Для проверки опубликованного APK используйте Android-эмулятор, одноразовую PostgreSQL и зависимости Python из раздела выше. Команда из `mobile/` запускает локальный сервер, связывает порты через ADB, временно передаёт публичный сертификат тестовому APK и выполняет вход.

```bash
bash tests/run-android-stand.sh "$PWD/android/app/build/outputs/apk/debug/app-debug.apk"
```

Доверие к этому сертификату включается только в debug-сборке для точного loopback origin. Временный закрытый ключ и синтетические учётные данные остаются на тестовом раннере. Для обычного HTTPS действует системная проверка сертификатов.

При потере сети приложение скрывает данные меню и предлагает восстановить связь. Выход сразу удаляет локальные данные сессии. Если сервер недоступен, приложение сообщает, что удалённый отзыв не подтверждён. Серверный сеанс прекращается по сроку или после отзыва администратором.

## Рабочее пространство 0.3.0

Главная, навигация и данные рабочих экранов используют ограниченные маршруты `GET /api/mobile/v1/workspace/{section}`. Персонал, рестораны, новости и стандарты показываются в пределах прав, полученных из мобильной сессии. CONTROL открывает разрешённые проверки, SALES — выручку за семь дней, Табель — доступные рестораны и личные утверждённые часы текущего месяца. График будущих смен и нативный push не подключены.

В Android-задании публикуется отдельный артефакт `wokker-one-android-screens-0.3.0` со скриншотами установленного APK на синтетических данных. Для локальных браузерных снимков задайте `WOKKER_BROWSER_SCREENSHOTS` с путём каталога и запустите `npm run test:browser -- --project chromium`.
