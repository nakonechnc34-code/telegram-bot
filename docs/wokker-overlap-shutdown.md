# Завершение реплики WOKKER по SIGTERM (overlap OFF)

Точный старый образ исходников: main 148eb86cd1e524a5d655b9c6754f285fde21ef57. В этом коде сервер ожидает Event без обработчика SIGTERM. POSIX SIGTERM завершает процесс без штатной ветки finally. Новый кандидат после DB startup/migrations регистрирует обработчик SIGTERM до открытия HTTP, завершает фоновые workers, перестаёт принимать новые соединения, выполняет aiohttp runner cleanup и закрывает оба пула. SIGINT / обычная отмена сохраняют путь finally. Обработчик снимается после cleanup. Windows fallback сохраняет прежнюю отмену asyncio, это изменение для Linux-контейнера.

Репетиция использует отдельный пустой PG17 и старое дерево на закреплённом SHA, затем запускает новый actual app.py. Миграции и HTTP startup выполняются приложениями. Синтетическая admin-сессия создаётся на старом экземпляре, проверяется одновременно на двух и после остановки старого. Сравнение SIGTERM: старый baseline выходит с сигналом, кандидат должен завершиться без принудительного kill с кодом 0 и отметкой штатного cleanup, другая реплика продолжает отвечать. В отдельной фазе реальные Sales tick и iiko _claim идут по двум отдельным процессам старого/нового деревьев, после остановки HTTP и без provider credentials. Fake recipient записывает локальный durable accept, процесс аварийно завершён до terminal state; второй/restart не должны повторить попытку. iiko проверяет только per-restaurant claim, без provider calls.

**Границы**: не проверяет shutdown во время DB startup/migrations, реальный in-flight HTTP drain на нагрузке, provider accept/cancel поведение всех фоновых систем, runtime-role/RLS или rollback реальных DB schemas. Python to_thread cancellation не прерывает синхронное I/O; bounded provider timeouts и платформенный terminationGracePeriod ещё не подтверждены. Кандидат не утверждает безопасность overlap активных Vendor/push/mail/CONTROL/Telegram/iiko workers. Никаких изменений amvera.yaml, schema, production flags, legacy quota modes или provider traffic. 

По [основному плану readiness](wokker-readiness.md) остаются:
- общий login/POST schema + key/ACL/runtime preflight и traffic-free переключение; код OFF, не подключён к реальным схемам;
- глобальный iiko network pacing, не per-restaurant lease;
- отдельная матрица Vendor DB, all push/schedule/email/CONTROL durable claims, сбой до/после provider acceptance, no replay of unknown;
- backup/restore обеих БД и /data с разрешением владельца, actual role, dual images/old-new migration compatibility;
- Amvera probe/ingress routing, resources, termination grace period, controlled canary, rollback; singleton=true и zeroDowntime=false до отдельного согласования.

Не считать зелёную репетицию разрешением включить zeroDowntime.
