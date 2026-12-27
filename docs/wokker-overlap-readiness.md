# Обновление WOKKER с минимальным простоем: предварительный аудит, OFF

Сборка lean №637 и обновление без разрыва — разные задачи. По [документации Amvera](https://docs.amvera.ru/applications/configuration/config-additional-settings.html) singleton и zeroDowntime взаимоисключающие; даже последний не гарантирует 0 секунд. Репозиторий `amvera.yaml` оставляет singleton=true, zeroDowntime=false. Не менять их в этом PR.

## Что уже видно в коде
- Startup: `run_migrations` берёт PostgreSQL transaction advisory lock 764250931 до DDL. Наличие блокировки защищает от одновременного выполнения этих миграций, но не гарантирует совместимость старого приложения с новой схемой и отсутствие длительных блокировок. Миграция ошибки пробрасывает; HTTP только потом стартует.
- `/api/health` возвращает JSON healthy/degraded, **HTTP 200 даже при ошибке БД**; curl -f не распознаёт degraded. Новый экземпляр может отвечать HTTP, но не быть готовым. Проверять статус тела и работоспособность; отдельный readiness контракт и проверка механизма маршрутизации Amvera необходимы.
- App запускает несколько фоновых циклов в каждом процессе, плюс lifecycle hooks News/FCM, iOS, schedule и roster warm. Общего lease нет.
- Sales Telegram и reminders: durable unique claim before send. При неопределённой доставке нет повтора. Vendor — отдельные DB и durable claim, периодическое чтение и receipt ACK требуют отдельного теста. Не считать общий DB доказательством отдельной Vendor DB.
- iiko Sales claim защищает конкретный restaurant key, iiko rating имеет отдельную lease. Process-local pacing и cache не гарантируют общий лимит на всю сеть при двух экземплярах. Не проверять это на реальном iiko.
- CONTROL schedule: SKIP LOCKED/unique keys. CONTROL mail: SKIP LOCKED claim, незавершённая попытка unknown. Нужно испытание реальных runtime функций с fake provider и обрывом после claim/accept.
- News legacy/FCM и unified/V7 имеют различные ACL и флаги; нужны отдельные synthetic DB и роли, не менять в данном PR. Current native, iOS and push delivery remain unverified. Одновременный HTTP не доказывает безопасность двух sender экземпляров.
- Локальные rate-limits/cache, /data, one-shot markers, uploads, polling / external requests и app cleanup необходимо проверить независимо.

## Изолированная репетиция
CI запускает два экземпляра **реального app.py** на пустой PostgreSQL 17 с отдельными портами, RUN_MIGRATIONS=true, без рабочих credentials; проверяет оба health JSON и доступность второго после завершения первого. Затем на той же, но уже остановленной HTTP-паре создаёт synthetic строки и выполняет реальные Sales tick и iiko _claim через два независимых подключения. Fake transport намеренно сообщает неопределённую доставку; повтор не допускается. Синтетические проверки не вызывают живых провайдеров. Это ограниченный тест текущей версии; не доказательство overlap старого/нового образа, всех провайдеров и политики балансировщика.

## Обязательный go/no-go до переключения
1. Зафиксировать точный текущий image SHA, будущий SHA, действующий singleton, flags и schema версий, без вывода секретов. Получить проверенную резервную копию обеих БД и /data; восстановить отдельно.
2. Убедиться, что новая схема обратно совместима со старой; только expand, затем приложение, затем отдельно согласованный contract. Проверить lock duration, timeout, конкурирующий DDL и rollback. Не откатывать БД автоматически.
3. Реальная репетиция старый+новый из immutable images на восстановленной копии, провайдеры заменены локальными fake sinks. Два независимых подключения/роли. На каждой due границе прервать процесс до claim, после claim, во время операции и после provider accept до terminal state. Проверить Sales/Reminders, Vendor, FCM/News (legacy и отдельно unified/V7/iOS), CONTROL/email, iiko network global pacing/429, one-shot и scheduler. Не повторять uncertain. Ноль дублей, отсутствие неверной территории, корректные terminal/unresolved states; после остановки старого новая доставка/синхронизация продолжается.
4. Доказать readiness нового экземпляра в условиях DB unavailable, startup fail и миграционной блокировки; не засчитывать HTTP 200 с degraded. Проверить полный login/portal/Sales read и сохранение synthetic session между двумя процессами; version-aware static cache, health/status и resource headroom. Проверить graceful SIGTERM и остановку background workers.
5. Если все условия доказаны: отдельно согласовать rollout, окно, операторский rollback, маршрутизацию Amvera (какой probe используется), разрешённый canary без рабочих рассылок. Наблюдать 502/503, body health, duplicate dispatch, queue, provider rate limit, DB locks. При любой аномалии остановить rollout и вернуть singleton на известной совместимой версии; сохранять все durable attempts, не переотправлять unknown, не откатывать схему вслепую.
6. Только после подтверждённого canary обсуждать production. Статус **BLOCKED** до полного прохождения; никаких текущих изменений флагов/Amvera/платного стенда.

