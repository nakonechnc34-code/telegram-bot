# Three read-only module image staging (OFF)

Не production. Три отдельные read-side образа Control, Табеля и Заказов плюс внутренний dependency layer; только сборка, не запускается ни одного контейнера приложения. Действительная центральная cookie/маршруты/scope проверены прежним #968/#970/#971 на синтетической PG17; этот этап не меняет ни права, ни реальную БД, ни центральный портал и не активирует частные peers. Нет накладных, payroll, write, уведомлений, фотографии/PDF, внешних iiko, Telegram и поставщиков. Для реального запуска и следующих функций отдельный проект и разрешение.

## Точные входы

- #971 b805edba6a035dcbc7f70069ed00ac42e1740162 и #1018 832737249fc767c5c49dbce81ba7819948f49aab: exact read peer/contract transformations.
- Exact app library c38418a3a908f80a6838cb773ed09adb0ed46704 (config/db/routes/utils/middleware; без секретов, файлов миграций, scripts и production entrypoint); 280 файлов суммарно, публичная библиотека и peer overlays в read-source.tar.gz, 798923 bytes, SHA256 af6f10afa0fc6d8e1326a20fb523e0754d78bb8e3d319779083ff77ed7030f03. CI независимо собирает тот же архив из Git и #1018. Это закрытый read pilot source only, не полнофункциональный перенос всего маршрутизатора.
- Existing exact `wokker-source-base/python:central-v1` linux/amd64 config ID SHA256 `179b34bd0da8f57b02f2efb4ae3025b2c47cd232ee12c143be868bfdc6335666`; #963 18 wheels. 17/18 побайтно уже в #1020 full wheelhouse (не менять версии на новые). Отдельно нужен exact `attrs-26.1.0-py3-none-any.whl`: fetch_wheels.py attrs NEW_PRIVATE_DIR на отдельной машине подготовки. Не перезаписывать attrs в #1020. Точные файлы установит ограниченный offline pip helper **в слое образа**, не на серверный Python и не в работающий peer.

## На уже подготовленном VPS, только после delivery и сверки всех ожидаемых SHA из точного коммита

Доставить 3 файла `stage_images.py`, `read-source.tar.gz`, `wheels.json` рядом в приватный каталог, root-owned, non-writable by group/others. SHA256 оператора `ebb4294bf617f4e1ab89606a69676112669900ac555519b9937628c0b7902b3d`, wheels.json `0e546b0585e32f258f41b96f9b0ea7df88150c1aecdc57dfa328d921be139f38`. Сверить через sha256sum вместе с вышеуказанным SHA архива. Wheels - каталог root:root 0700, отдельными обычными файлами 0400. При отдельном attrs каталоге также root:root 0700. Сеть для подготовки public inputs, если требуется, и сама сборка разделены; **ни одного сетевого обращения builder**. Нужен прежний Debian 13 / Docker 26.1.5+dfsg1 / Compose 2.26.1-4 и >=3GiB свободно. Команда из закрытой среды (родитель state существует и root-owned mode700, destination отсутствует):

```sh
sudo unshare --net -- python3 -IB /root/three-reader-kit/stage_images.py --build-off /root/wokker-night-stage-20270101/build-module-read-images /absolute/existing-portal-wheels /absolute/extra-attrs26
```

Можно не передавать extra-attrs26, если все прежние 18 точных wheel уже в одном приватном каталоге. В случае отсутствия wheel, SHA или прав — HOLD; никаких скрытых скачиваний. Если root/состояние/точная версия не совпадает — HOLD. Оператор откажется при существующем state/tag/любых контейнерах. Исключения не очищают чужие образы или состояние; повтор только после отдельно проверенной очистки этого незавершённого staging результата. Образ deps запекается один раз, app layers общие. `docker ps -aq` пусто до/после каждой сборки (builder intermediates cleanup; нет проектных `run/create/start/compose up`). Публичные порты/БД вообще не монтируются. Guard всегда exit78; при случайном запуске не монтирует app или listener. Никаких env/envfile, network/ports/volumes/DB в compose.OFF.json. Не запускайте его.

Успех: `THREE_READ_IMAGES_STAGED_OFF` receipt с тремя immutable config ID + deps. Каждая сборка --pull=false --network=none, <=1536 MiB/1 vCPU. Рекомендованные лимиты будущих read peers: Control 512 MiB/0.75 vCPU, Табель 256 MiB/0.25, Заказы 256 MiB/0.25, каждый 96 PID. Профиль только config validation; runtime нужно реализовать и согласовать отдельно, preserve existing per-actor scope.
