# WOKKER ONE Mobile

Каталог мобильного клиента. Этап 1 содержит проектную структуру и правила разработки. Инициализация Vite и Capacitor, фиксация версий и генерация Android-проекта входят в первый прототип.

- [Технический анализ и архитектура](../docs/wokker-one-mobile/architecture.md)
- [План реализации и приёмки](../docs/wokker-one-mobile/implementation-plan.md)
- [Журнал решений и проверок](../docs/wokker-one-mobile/progress.md)
- [Инструкции для разработки](AGENTS.md)

## Структура после первого прототипа

```text
mobile/
  AGENTS.md
  README.md
  package.json
  package-lock.json
  index.html
  capacitor.config.ts
  vite.config.ts
  src/
    app/                        # Навигация, цикл жизни, состояния сессии
    api/                        # Мобильный транспорт, контракты и ошибки
    features/
      auth/
      workspace/
      control/
      sales/
      timesheet/
    platform/                   # Контракты и реализации нативных адаптеров
    storage/                    # Формат черновиков, миграции и синхронизация
    ui/                         # Токены ВОККЕР и общие компоненты
  tests/                        # Контракты адаптеров и проверки интерфейса
  android/                      # Gradle wrapper, манифест и нативные настройки
  ios/                          # Добавляется при переходе к физической проверке iOS
docs/wokker-one-mobile/
  architecture.md
  implementation-plan.md
  progress.md
.github/workflows/
  mobile-android.yml            # Проверка и сборка для Android
```

Серверные изменения размещаются в действующих `routes/`, `utils/`, `database/` и `tests/` с подключением через `app.py`. Платформенные зависимости сосредоточены в `src/platform/`. Web-сборка для тестов использует подменяемые адаптеры и синтетические данные. Сетевой адрес передаётся по окружению сборки. Пилотная сборка использует отдельный идентификатор приложения и изолированный стенд.

После создания прототипа обновить этот файл точными командами с установленными версиями для `npm ci`, web-сборки, Capacitor sync, Gradle, эмулятора и стенда. Сборка web-ресурсов предшествует `cap sync android`.
