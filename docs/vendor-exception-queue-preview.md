# ВОККЕР · Отзывы → Требуют внимания (только макет)

Статический независимый preview вне frontend, без API, cookie, реальных отзывов, провайдеров, отправки или runtime mount. Открыть локально index.html из labs/vendor-exception-preview/. Вымышленные рестораны, номера, время и статусы. Для демонстрации отказа в доступе имеется mock-параметр demoRole=not-owner; это НЕ серверная авторизация. Реальная авторизация обязательна на сервере.

## Интерфейс

Компактная настольная таблица и мобильные карточки, фильтры по территории и состоянию, независимые счётчики «не отправлялись» и «результат неизвестен». Никакой кнопки повторной отправки для неизвестного результата. Отзыв без попытки и с подтвержденным источником открывает сценарий свежей проверки и явного согласия владельца; в макете кнопка отправки всегда заблокирована. Непроверенный комментарий/источник не дают ручной попытки.

## Контракт и оставшиеся блокеры

- [Read-only synthetic contract](../labs/vendor_exception_contract.py) проверяет owner, точную route revision, статус/число claims, отсутствие legacy conflict/receipt, свежий source snapshot + proof + 225/75s margins, scope HMAC, exact confirmation ≤5min и повторную проверку при изменении записи. Возвращает **только** contract_valid_requires_real_atomic_claim. Нет API, DB, claims или отправки. Владелец и route в fixture вымышлены.
- Реальный сервер должен проверять авторизованную owner session, права/территорию и routing по БД до любого action; нельзя доверять фронтенд-параметрам, mock state или checkbox. Точно одна попытка возможна только через фактический immutable V2 atomic unique claim после свежего source proof и явного согласования конкретной записи. Нужна проверенная роль, V1/V2 dedup lineage (не мигрировать old unknown), exact fresh destination, актуальный grant, mTLS и actual provider response. Никакой отправки из preview.
- Для attempted/unconfirmed показываем неопределённый результат (не sent). Запрет повтора сохраняется; owner no-repeat или подлинная подтверждённая Telegram receipt reconciliation — отдельный процесс, не автоматический повтор. Нельзя скрывать неизвестность за «отправлено». Для pending без claim предусмотрена будущая ручная очередь; existing V1 #717 no-repeat для одной записи не авторизует изменение других.
- Независимость lane и storage ACK — отдельно в #718/#719 (staged). До реального выпуска требуются согласованный переход V1, точная schema/role/RLS/mTLS/source proof, защищённое получение source/комментария, production-shaped integration + браузер/мобильный сценарий реального owner endpoint и отдельное согласие. Этот макет нельзя использовать для текущих 37 pending.

## Проверки

Отдельный workflow запускает три synthetic contract tests и локальные Chromium desktop/390px tests. Снимки desktop queue, unknown detail, manual preview, mobile queue и unknown detail — artifact. No HTTP requests from mock screen. Screenshot proof относится только к макету, не рабочему кабинету; тесты не заходят на Vendor и не отправляют Telegram.
