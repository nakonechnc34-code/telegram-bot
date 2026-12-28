# Readiness приложения WOKKER (кандидат, не включение Zero Downtime)

В [документации Amvera](https://docs.amvera.ru/general/k8sprobe.html) Kubernetes probes настраиваются отдельно в интерфейсе в YAML для Deployment; не переносить их в amvera.yaml без подтверждённого поддерживаемого формата. [singleton/zeroDowntime](https://docs.amvera.ru/applications/configuration/config-additional-settings.html) взаимоисключающие. Оба Dockerfile сейчас используют curl -f /api/health. Этот исторический endpoint возвращает HTTP 200 и JSON degraded при недоступности PostgreSQL; его контракт и действующий Docker HEALTHCHECK не меняются, чтобы не превратить падение БД в непроверенную перезагрузку.

Новый `GET /readyz` отдаёт HTTP 200 {"status":"ready"} после успешного SELECT 1 из async PostgreSQL pool, иначе HTTP 503 {"status":"not_ready"}. Ограничения времени acquisition/query/return; no-store, без подробностей DB. AppRunner стартует после startup migrations. Проверяется лишь HTTP и async pool, не sync pool, schema совместимость, worker/provider gates или работа каждого маршрута. При недоступной БД старый public /api/health по-прежнему 200 degraded.

**Предложение для будущего согласованного тестового переключения**, не применено:
```yaml
readinessProbe:
  httpGet:
    path: /readyz
    port: 8080
  periodSeconds: 5
  timeoutSeconds: 4
  failureThreshold: 2
  successThreshold: 1
```
Сохранить отдельную liveness policy, не использовать readiness как liveness. Сначала подтвердить фактический probe/traffic handling и rollback на отдельном стенде; никакой правки интерфейса Amvera в данном PR.

## Изолированные проверки
Actual app.py в двух процессах на выделенной PG17; реальная остановка и пауза контейнера PG, проверки 503/таймаута, восстановление без перезапуска, старый health contract, остановка одного из двух экземпляров. Все данные синтетические, ни один реальный provider не вызывается.

Остальные стоп-гейты из #695 остаются: dual-image old/new schema, graceful SIGTERM, полная матрица durable claims с отдельной БД/ролями (Vendor, FCM, iOS, schedule, mail, Telegram, iiko), failure after claim/accept, no replay of unknown, storage and workers, actual Amvera routing/resource budget.

- `middleware/rate_limit.py` _request_rates и `utils/security.py` _login_attempts локальны процессу, lock threading не PostgreSQL. При перекрытии две независимые квоты на один IP. Разделить безопасность от readiness: подготовлены отдельные OFF-кандидаты [общей квоты login (включая обе first-login POST-точки)](wokker-login-shared-limit.md) и [общей квоты POST](wokker-post-shared-limit.md). Они не подтверждают рабочую схему, роль, единый ключ и идентичную конфигурацию всех процессов; до overlap необходим согласованный traffic-free cutover, actual role/ACL/DB load и old/new ingress проверки. Не заменять на общий in-memory lock.
- iiko `_claim` атомарен на ресторан; процесс-local _StartPacer не глобальная квота на сеть. Разные ключи могут захватываться одновременно, и 429 pause распространяется только после записи durable state. Реальный тест claim по двум разным ключам демонстрирует этот стоп-гейт. Минимальный будущий патч: атомарная DB reservation общей pacing/429 границы в том же claim/recheck перед внешним запросом, с явными TTL, recovery и no extra request. Не включать до отдельных cross-process тестов.
- Legacy Vendor `claim` использует durable row lock/attempted, проверяет 10/h и lock_binding, no-repeat; не доказано для полного актуального periodic auto-intake/sender + отдельная DB. Нужен изолированный fixture с actual gates, current receipt, attempts and quota boundary, fake provider. Не путать с legacy Vendor.
- Notification unified rehearsal уже проверяет 3 параллельных claims по News/Schedule/iOS на restored PG и предыдущие legacy роли. Это SQL contract, не полная runtime/provider проверка, legacy RLS production блокируется независимо (#678). Не расширять права.
- Login boundary тест намеренно показывает 5 разрешённых попыток на процесс для одного синтетического IP; это blocker, а не утверждение защищённости.

Ни эта проверка, ни успешный /readyz не дают разрешения отключить Singleton или масштабировать WOKKER.
