# Расписание: отдельный образ и совместимость входа — OFF

Ничего не включается на VPS. Этот комплект дополняет #1154, использует **точный #1141** `1dcbed1988b2705103eae4b5e581ea693e484721`, без копирования всей системы. Оригинальные расчёты и интерфейсы сохраняются. Явки iiko не вызываются; фоновые процессы отсутствуют. Исходный адрес сайта и установленные Android/iPhone клиенты не меняются.

## Подготовить только образ читателя

На отдельной машине разработки с доступным Git-объектом указанного коммита, в новом каталоге:
```bash
python -B deploy/closed_portal_owner_off/schedule_stage_artifact.py --repo . --out ./schedule-off-context
docker build --build-arg READER_UID=10007 -t schedule-reader:off -f ./schedule-off-context/deploy/attendance_schedule_read_off/Dockerfile ./schedule-off-context
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --pids-limit 50 --memory=256m --cpus=1 schedule-reader:off
```
Ожидается **78**, это закрытая проверка, не работающий сервер Расписания. Скрипт проверяет точный commit и девять blob ID, не использует файлы рабочей копии, не пишет поверх существующих каталогов, не копирует настройки, секреты, PGDATA или общие модули. Docker-контекст не включает Табель. По #1141 интеграционную работу отдельного процесса с PG17, принудительной RLS, NOLOGIN, отдельным сокетом и синтетическими териториями уже проверяли.

Доступ к БД и сокет регистрации остаются HOLD до проверки реальных RLS/ACL, каталога, владельца/свежести источников, отдельного системного UID/GID и ключей канала. Живой Caddy/порт/Compose отсутствуют. Не запускать CI-only `ci_peer.py` на VPS. Два самостоятельных процесса и отдельные секреты обязательны; отдельный сокет не означает разрешения на внешние вызовы.

## Контракт старых клиентов

| Клиент | Маршруты и условия | Статус |
| --- | --- | --- |
| Desktop | `GET /schedule` и `POST /api/portal/schedule/{restaurants,overview,week}` (ровно три конкретных пути). Исходная проверка schedule.open, исходный prior /schedule, независимое подтверждение точного пользователя и актуального scope, установленные роуты и настоящий Caddy allowlist. | Source-only совместимость чтения; реальные допуски ещё не выданы |
| Редактор desktop | `/api/portal/schedule/day/save`, `/day/publish`, `/settings`, настройки компании/ресторана, история, межресторанные назначения | HOLD. Сохранять существующие schedule_repository и бизнес-правила; отдельный минимальный исполнитель записи, ревизии, запрет перепубликации, проверки до фиксации в одной транзакции. Не выдавать права записи читателю. |
| iPhone / мобильный веб | `GET /api/portal/mobile/personal-week/current`, `.../next` и `POST /api/portal/employee/mobile/team-schedule`, `.../team-schedule-v7`. Старые ключи `personal_week`, `team_schedule`, `team_schedule_v7`, независимые проверки сессии, публикации, ресторана, должности и истории тайного гостя. | HOLD, требуется отдельный адаптер. Не заменять личное расписание планировщиком desktop. |
| Android native | `GET /api/wokker/native/v1/personal-week/current`, `.../next` и `POST /api/wokker/native/v1/team-schedule`, `.../team-schedule-v7`. Старые native workspace identifiers `personal_week`, `team_schedule`, tiles `schedule`, `team_schedule`. | HOLD: реальный native mount, exact middleware/Host/Bearer и независимая scoped проверка до выдачи tile. Не пересобирать APK для смены адреса. |
| Явки | `/api/wokker/native/v1/team-attendance-day` | Сохранять исходный отказ/unavailable; не активировать автоматическое получение iiko. |

В #1154 реестр способен объявлять только desktop Schedule при наличии всех четырёх конкретных роутов и проверенного actor/scope. Мобильное расписание не объявляется даже при desktop-праве; штатная навигация Sales, Control, Табель остаётся как была. Важно, что реестр не заменяет авторизацию обработчиков. Новая запись/публикация не считается готовой на основании read-only изображения. Для исторических данных сохранить исходные разделение черновика и публикации, стабильные даты, ревизии, ручные смены и перерывы, корректность после перевода/архивации. Не сбрасывать существующие данные, не заменять неизвестное нулём.

Точные исходники: main `65f2deff806eac5ce31913ce66597437baf08af8` `routes/portal_schedule.py`, `routes/portal_pilot.py`, `utils/schedule_access.py`, `routes/mobile_week.py`, `routes/schedule_roster.py`, `routes/schedule_roster_v7.py`, `routes/wokker_native.py`, `frontend/portal-mobile.js`. См. #1141 `deploy/attendance_schedule_read_off/WRITE_READINESS.md` для блокеров записи. Этот PR не меняет ни один из этих исходников. При отказе монтировать старый серверный обработчик запрещено; закрыть новый route gate, а опубликованные операции сверить отдельно.
