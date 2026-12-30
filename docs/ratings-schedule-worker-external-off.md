# Scheduled Yandex ratings/complaints/fives external process (OFF)

Separate from ordinary Vendor intake and live Vendor/Maps alerts (#935).
Existing exact binding, owner, scope, source freshness, Moscow schedule,
selected dates, report periods, destination and unique durable dispatch
slots are unchanged. No historical replay, no additional source requests,
no new sender or correction/recovery path. Existing opt-in manual correction
and proven-unsent recovery remain distinct authorized actions, not a way
for this worker to replay scheduled cards.

Independent advisory lock and operator control row, exact dedicated role
attestation, live owner/mode/epoch/session witness and 90-second deadline.
Check on candidate read, provider preflight, durable claim and finish, and
immediately before actual upload. Row-share lock prevents operator epoch
change while preflight/upload already authorized, without retaining business
locks across preflight. Unknown receipt or crash after attempted claim
retains attempted/unconfirmed; old slot cannot be selected by restarted
scheduler. Deadline is refusal, not permission to steal an active lock.
Existing safe known-pre-send SQL retry remains bounded and rechecks fence.

Startup `python -m scripts.ratings_schedule_worker` only with explicit
external control mode, matching owner/epoch and existing Yandex flags,
dedicated DB role and separately verified primary witness. The same
compatible inline runner cannot start in external mode. No app.py or
public HTTP changes. Default existing inline preserved until operator
installs OFF control row. Separately approve cutover after proving all
old versions quiescent and real authoritative source/recipient credentials.
Do not start old unmodified copies alongside external. Rollback stop
external, freeze uncertain attempts, row OFF; switch to inline with
fresh epoch only under separate authorization. Heartbeat cycle_complete
does not assert receipt; actual canonical dispatch row remains authoritative.

Synthetic isolated PostgreSQL tests check real selected territory A/B,
ratings and complaints/fives overview scope, Moscow absolute date, competing
process, real child crash after durable scheduled claim, duplicate restart,
unknown mock receipt, and ACL drift. No real provider, VPS, production
role/provisioning or actual live scheduled delivery verified.
