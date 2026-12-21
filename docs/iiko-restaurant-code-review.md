# Подготовка привязки ресторанов по коду без записи

Карточки WOKKER уже содержат числовой код точки (сохраняйте его как текст).
Это код, а не порядковый номер в списке iiko и не UUID. Официальное
[описание списка организаций](https://api.iiko.help/docs/en/guides/organizations-and-terminals/)
гарантирует id/name; [дерево сети](https://api.iiko.help/docs/en/guides/restaurant-chains/)
показывает organizationId/name/type. Sales берёт DEPARTMENT.code и получает
iikoUid для отчёта, но iikoUid не является доказательством organizationId явок.

Передайте ровно активные точки, без офиса, приватными CSV UTF-8:
- WOKKER: restaurant_key,iiko_code,iiko_name;
- iikoCloud из авторизованного списка: organization_id,name;
- необязательно: передайте проверенное дерево распознанного формата через --tree-json:
  учитываются только DEPARTMENT с code и явным organizationId из плоского списка.
  Совпадение имени подтверждает согласованность, но не публикует кандидата.
  Если UUID/код отсутствует или источники конфликтуют, код не восстанавливается из iikoUid.

Запустите локально:
```powershell
py -3 scripts/wokker_iiko_verify_restaurants.py --restaurants wokker-points.csv --organizations iiko-organizations.csv --preview preview.json
```

Просмотрите все кандидаты одним списком. Для каждой независимо проверенной
привязки подтвердите код, Cloud UUID и используемые типы рабочей явки
(`isPresence:true`, не выходной/больничный). Подтверждённый локальный CSV:
restaurant_key,iiko_code,organization_id,attendance_type_ids; UUID типов через
точку с запятой. По имени можно только предложить, не утверждать автоматически.

```powershell
py -3 scripts/wokker_iiko_verify_restaurants.py --restaurants wokker-points.csv --organizations iiko-organizations.csv --verified checked.csv --preview checked-preview.json --locations-out locations.csv
```

Используйте locations.csv с существующим `wokker_iiko_map.py`.
Сопоставление людей — только тому же ресторану и точному табельному номеру,
без удаления ведущих нулей. Скрипт не вызывает iiko, не читает пароли, не меняет
табель, настройки или production. Не отправляйте реальные CSV и полученную
карту в чат или GitHub.
