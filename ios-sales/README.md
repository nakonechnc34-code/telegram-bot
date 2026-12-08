# W|Sales для iPhone — первый пилот

Нативный SwiftUI, iOS 16+, без WebView. В пилоте: вход Sales, Keychain,
список доступных ресторанов, «Сегодня» / «Вчера», «Все каналы» / «Зал»,
план к минуте снимка iiko, факт, отклонение и детализация по часам.
Приложение использует существующие серверные права и не меняет планы,
выручку или права. «Обзор», рейтинг и произвольные даты не входят в этот пилот.

## Сборка без подписи

На macOS с Xcode и XcodeGen, из папки `ios-sales`:

```sh
xcodegen generate
xcodebuild -project WokkerSales.xcodeproj -scheme WokkerSales \
  -sdk iphonesimulator -destination 'generic/platform=iOS Simulator' \
  -derivedDataPath .build CODE_SIGNING_ALLOWED=NO build
```

Сборка симулятора не устанавливается на iPhone. Для установки через
TestFlight понадобится отдельная сборка с подписью команды Apple.
Не добавляйте сертификаты, пароли или ключи в репозиторий.
