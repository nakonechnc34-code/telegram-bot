# Identity reconciliation: narrow preparatory Admin reads

The existing full list exposes names, login, phone and birth date. This is a
separate **OFF** preparation screen and API on the authorized same-origin **desktop Admin**,
not a production action. `WOKKER_IIKO_IDENTITY_REVIEW_ENABLED`
must remain unset or `0` until an explicit reviewed release. Then the existing
portal grant only allows HR administrators and superadmins, not project, TU,
ordinary, guest or mobile sessions. Session and restaurant scope are checked
on the narrow read; nothing updates the session, records or account state.

- `POST /api/admin/iiko-identity-review/export`, header `X-Wokker-Portal: admin`,
  same-origin desktop portal cookie and JSON `{"restaurants":["approved-key"]}`.
  Up to 50 explicitly selected active restaurants and 5,000 employees.
  The response is `{"items":[{"wokker_user_id":"41","restaurant_key":"example","personnel_number":"007"}]}`.
  Office, closed, departed, standards and guest accounts are excluded.
- `POST /api/admin/iiko-identity-review/preview`, same authorized session.
  JSON `locations` contains `restaurant_key,organization_id,attendance_type_ids`;
  JSON `employees` contains `organization_id,iiko_employee_id,personnel_number,is_fired`
  (boolean or null when not confirmed). Returns counts only and
  `onboarding_verified:false`. No row IDs, person details, global anchor lookup,
  network calls to iiko, writes, invitations or account creation.
  Client-controlled metadata is not authority to mark any account missing.

The official [iiko employee list](https://api.iiko.help/docs/guides/employee-lifecycle/#шаг-4-найти-сотрудника)
uses `id` (employee UUID), `mainOrganizationId`, `code` and `isFired`.
Use a separately authorized local export for approved venues, retain only the
four required fields, and don't paste credentials or raw payloads into chat.
Use a previously reviewed organization/working-type mapping. Never use OLAP IDs
or names as keys. Keep the matching data and map in a private local folder.

## Desktop workflow (only after separate authorization and activation)

Open Admin → **Сверка с iiko** and explicitly select one active restaurant.
Use the same two minimal CSV files below: the verified restaurant/work-type map
and the iiko employee export. The browser reads the contents locally and, on
**Проверить**, sends just the selected restaurant's matching organization and
confirmed active employees' code/IDs to this WOKKER instance; nothing is sent to
iiko. The server returns aggregate counts, never account creation instructions.
**Скачать поля Wokker для сверки** downloads the optional minimal three-column
JSON for the selected restaurant using the current authorized session. The files
aren't stored in the browser or retained on navigation. No flag changes here.

## Windows local preparation

Save the narrow WOKKER JSON and convert without opening it in Excel:

```powershell
$items = (Get-Content .\wokker-export.json -Raw -Encoding UTF8 | ConvertFrom-Json).items
$items | Select-Object wokker_user_id,restaurant_key,personnel_number |
  Export-Csv .\wokker-employees.csv -Encoding UTF8 -NoTypeInformation
```

Local iiko CSV columns: `organization_id,iiko_employee_id,personnel_number,is_fired`
(lowercase true/false, or blank for unavailable). Local point CSV columns:
`restaurant_key,organization_id,attendance_type_ids` (UUIDs separated by `;`).
Store personnel numbers as text and never strip leading zeros.

```powershell
py -3 .\wokker_iiko_map.py --wokker .\wokker-employees.csv --iiko .\iiko-employees.csv --restaurants .\restaurants.csv --valid-from 2026-12-21 --valid-until 2027-01-19 --out .\attendance-map.private.json
```

Use the reviewed date window, not the sample dates. Output contains stable IDs
but no personnel numbers or names; share only in protected configuration after
review. Console output is counts. The optional offline `--anchors` CSV is
`personnel_number,anchor_status`, prepared by a privileged owner after complete
exact lookup including inactive and other-site users. Never mark absent just
because the selected roster doesn't contain the number. That input changes
review counts only; neither this tool nor web preview creates an account.

### Offline aggregate remainder report (no written map)

For the same supplied CSVs, use `--report-only` **instead of** `--out`.
It runs the exact matching rules and prints only counts; even a report with
zero matches creates no map. The six disjoint WOKKER row categories sum to
`wokker_export_rows`:

- `matched_employees`;
- `wokker_outside_or_missing` (outside selected points or no number);
- `wokker_ambiguous_rows` (existing duplicate/ambiguous group checks);
- `wokker_unmatched_code_not_in_export` (no such number in supplied iiko CSV);
- `wokker_unmatched_unique_other_organization` (one globally unique active
  source row in a different mapped organization, not a match);
- `wokker_unmatched_unproven` (all other unmatched evidence, e.g. inactive,
  unknown status, duplicate number or outside the verified location list).

These are counts of the provided WOKKER export rows, not all employees,
attendance records, or evidence of live source coverage. The legacy
`unmatched_attendance_groups_excluded` counts both sides' groups; do not use
it as a missing-employee total. No source request, approval, onboarding,
write, transfer between restaurants or automatic validity extension occurs.

## Повторная сверка перед истечением карты

Действие карты заканчивается после последней включённой даты по Москве. Для окна до 27.12.2026 с 00:00 МСК 28.12.2026 прежняя карта недоступна даже при выборе вчерашнего дня. Нет действующей карты или свежего снимка — число явок неизвестно. Не продлевайте срок и не переносите старые подтверждения HMAC на новый набор данных.

1. В закрытом контуре зафиксируйте согласованные дату среза, перечень действующих точек, организацию и типы присутствия для каждой, владельцев проверки HR и iiko. Сверьте с тем же перечнем диагностику кеша за сегодня и вчера. Офис и пустые названия исключаются после нормализации пробелов и регистра. Счётчики сотрудников, фактов и строк источника имеют разные единицы.
2. Получите три свежих разрешённых набора по схеме выше. При выгрузке из Admin используйте только поля `items` и сохраните их локально с заголовком WOKKER CSV. Сохраните начальные нули. Отдельно учитывайте активные карточки без табельного номера, которые не входят в этот экспорт. Не передавайте в чат строки, идентификаторы, секреты или исходные файлы.
3. Выполните в закрытом каталоге только проверку, с заранее проверенными датами окна.

```sh
python scripts/wokker_iiko_map.py --wokker wokker.csv --iiko iiko.csv --restaurants restaurants.csv \
  --valid-from "$VALID_FROM" --valid-until "$VALID_UNTIL" --report-only
```

4. Сопоставьте число входных строк WOKKER с суммой совпадений и пяти групп остатка. Проверьте пропуски номера или точки, неоднозначные пары, отсутствие кода в экспорте, единственную другую организацию и недоказанные совпадения. Прежние 43/50 нельзя переносить на новый состав. Для сравнения именно тех семи случаев нужен закрытый перечень прошлых исключений или воспроизводимый исходный срез.
5. После независимой проверки новой ревизии отдельно согласуйте её ввод. Обозначение пакета сверки «reviewed v3» не меняет формат сетевой карты `version: 1`. Для проверки покрытия нового поколения дождитесь его собственных разрешённых наблюдений. Не запускайте принудительную синхронизацию из отчёта.
