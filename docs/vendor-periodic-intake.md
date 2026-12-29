# Vendor — автоматическая подготовка наблюдений из periodic mTLS (OFF)

Этот release развивает #652: разрешённый source reader на VPS, automatic
staging, реальное автоматическое принятие **наблюдений заказов** в
существующий WOKKER feed/queue, exact receipt. Это не autonomous review
dispatch. Номер заказа + ресторан не является доказанным стабильным
feedback ID; «Сегодня/Вчера» не доказательство момента публикации.
До получения разрешения поставщика на periodic visible access не
запускать reader или auto intake; не обходить CAPTCHA/login/paywall.

## Separate activation, existing #651 routes

1. Deploy exact release OFF first. Separately approve
   `docs/sql/wokker-vendor-periodic-intake.sql`: one new restricted
   receipt table; no changes to existing observation feed/seen, #651
   bindings/route table, #652 health tables or ratings. Fresh deployment
   requires separate database backup/restore and PG17/ACL checks. No
   automatic startup DDL. Receipt immutable wire SHA, source pins, owner,
   route HMAC, observed/prepare time, count, kind. Only state and ACK
   timestamp updatable by runtime; no raw orders, comments, Telegram IDs,
   deletion or reset. Migration rollback is transactional; after actual
   receipts preserve them, disable feature instead of dropping.
2. Source and transport separately confirmed, #652 reader and mTLS
   listener actually authorized/running, current exact source pins,
   accepted initial silent baseline through #649, active second territory
   #651 and both groups verified. Their frozen active restaurant sets
   must be disjoint **and cover the exact entire active registry**. Missing
   restaurant, membership drift, pin/owner change fail closed; no broad
   fallback. Existing role permissions remain unchanged.
3. Explicit opt-in on WOKKER (only after separate authorization):
   `WOKKER_VENDOR_PERIODIC_AUTO_PREPARE=1`,
   `WOKKER_VENDOR_PERIODIC_PREP_SOURCE_OK=1`,
   `WOKKER_VENDOR_PERIODIC_PREP_OWNER_ID=<exact configured owner>`,
   `WOKKER_VENDOR_PERIODIC_PREP_BINDING=<exact primary revision>`.
   Existing `WOKKER_VENDOR_PERIODIC_TRANSPORT_ALLOWED=1`, periodic PKI,
   token/source permission and #649 REVIEW_ENABLED/CURRENT_ALLOWED remain
   required; previous one-shot transport/probe disabled,
   `WOKKER_VENDOR_OBSERVATION_SEND=0`.
   **`WOKKER_VENDOR_PERIODIC_AUTO_DISPATCH` must stay OFF**.
   If set, worker refuses intake with identity/comment contract blocker.
   No fabricated operator session or comment attestation is used.

## Actual automatic flow

- Background poll every 300s only to the protected VPS mTLS listener, not
  the third-party source. If reader is mid-check, recheck our own staging
  endpoint after 30s; no extra Vendor request. Validate fresh heartbeat,
  fixed TLS/host/pins and immutable full snapshot under existing locks.
- First basis must previously have been accepted manually. On same day
  new monotonic snapshot, complete scope, no new ambiguity (changed or
  missing observations), no pending or uncertain claim in either queue:
  prepare automatically in existing #649/#651 transaction. New eligible
  current-day unseen order observations only; global hash and immutable
  per-claim destination used unchanged. Previous day or ineligible
  observations are silent baseline. The exact wire receipt is inserted
  in that *same* DB transaction. No send and no ACK while pending or
  uncertain exists. Never recreate history or override an existing claim.
- A quiet day transition may auto-baseline only if **zero unseen eligible
  current-day order observations** and no changed or unresolved rows.
  If newly visible eligible orders appear at rollover, stop and show
  that owner review is needed; do not silently discard or send them.
  Old-day missing history is not automatically backfilled.
- VPS reader may stage a newer snapshot while the old exact lease is
  held. Intake is blocked until pending is resolved; no feed replacement
  or suppression. #649 owner uses the existing exact order/point/rating/
  day and individually confirmed visible comment/absence; if lease
  expires, a fresh full exact matching snapshot can prove it. Owner
  must still send only after actual comment attestation. Never use
  metadata-only comment state as guest text/absence proof.
- After drain, auto worker revalidates exact durable receipt, current
  owner/pins/frozen route, same fresh feed and zero pending/uncertain.
  ACK exact digest, source idempotent marker; only confirmed peer ACK
  updates WOKKER receipt. Lost response: retry the exact own receipt even
  if peer returns empty or newer staged snapshot. Empty never proves an
  ACK. Old uncertain ACK replaced by a newly accepted snapshot remains
  `superseded_unconfirmed`, not falsely acknowledged. ACK is transfer
  receipt only, not Telegram delivery. A manually accepted snapshot with
  no auto receipt is not silently claimed/ACKed by this worker.
- Admin → Отзывы и жалобы → Автоматический приём снимков Vendor shows
  pending/uncertain, last preparation / confirmed transfer, blockers and current-process last attempt/result (if process restarts this transient field is unknown; durable receipt times remain).
  No external send, no DB writes in that status request. #652 heartbeat
  remains independent. To stop auto intake, turn its flag OFF; leave
  receipts and pending history unchanged.

## Remaining production evidence

Verified provider permission for unattended UI, actual recurring source
read and persistent mTLS, valid complete territory registry, exact
stable feedback identity and visible complete comment contract are not
established by isolated tests. For future dispatch use a genuine
authorized source event contract that proves stable feedback identity
and each review's exact text or explicitly proven absence, binds it to
current route/claim, and implements durable provider outcome handling.
The current observation envelope does not carry this proof. No automatic
review dispatch adapter or bypass is present. First actual new review
should be verified in Vendor and received via the existing #649 path;
never count synthetic fixtures as production success.


## Explicit automatic order alerts (OFF, separate authorization)

Not automatic review delivery: one at-most-once attempt per newly observed
order/restaurant. No stable feedback identifiers, publication timestamp or
multiple separate reviews per order are claimed. Scope is the two independently
verified frozen territorial routes. Before any activation, approve actual
source comment transfer and the recipients, complete the source proof rollout
and [its separate grant](vendor-periodic-staging.md), verify a real authorized
visible-text and explicit-absence case, and separately approve migration
`docs/sql/wokker-vendor-order-alert-claims.sql` (code first OFF; no startup
DDL). Only runtime SELECT/INSERT; immutable digest witness, no raw guest text,
no API access, no delete/update.

Keep `WOKKER_VENDOR_PERIODIC_AUTO_DISPATCH=0` and stable review proof flags OFF.
Existing auto intake gates and routes remain. After previous pending/uncertain
were resolved or explicitly closed under reviewed workflow, set
`WOKKER_VENDOR_PERIODIC_ORDER_ALERTS=1`,
`WOKKER_VENDOR_PERIODIC_ORDER_SOURCE_OK=1`,
`WOKKER_VENDOR_PERIODIC_ORDER_EPOCH=<root proof grant UUID>`,
`WOKKER_VENDOR_PERIODIC_ORDER_FROM=<same grant start>`,
`WOKKER_VENDOR_PERIODIC_ORDER_UNTIL=<same or shorter expiry, <=24h and
within validated transport window>`. Separately authorize actual sending, not
just reading/queue/transport. No use of legacy SEND=1. Restart only after
approval and inspect exact owner status. If the source stops, loses auth, proof
changes/missing, scope/permission/route changes or receipt is not exact, stop
sending and inspect; no implicit absent comment.

The worker only claims pending observations belonging to its **own** fresh
current auto receipt (not prior manually staged #654 or old history), validates
complete per-order evidence and immutable route before any attempt, commits
proof digest + attempted atomically, obtains fresh exact mTLS proof again, then
revalidates owner, route, evidence and claim before the existing Telegram sender.
Provider uncertainty or proof loss after durable claim remains terminal
attempted/unconfirmed, no automatic retry. Only exact drained receipt is ACKed.
If the five-minute lease is lost after a pending intake and a new snapshot no
longer matches that receipt, fail closed for operator review. Redacted bounded
guest text travels only over the authorized proof lease and into the configured
notification; no text in database, logs, receipts, or status. Health alert
remains independent opt-in. Actual production provider/Telegram validation is
not established by the synthetic tests. Stop the new flags and source proof
grant on permission expiry/revocation; retain immutable claim/history.

Legacy AUTO_PREPARE_SOURCE_ALLOWED/AUTO_PREPARE_OWNER_ID/AUTO_PREPARE_BINDING remain accepted only when the equivalent short PREP_* setting is absent or exactly equal. Explicit disagreement (including an empty value) blocks intake and order alerts.


## Explicit one-time recovery of current #654 pending (OFF)

Separate from ordinary auto receipts or older pending. Apply the separately
approved `docs/sql/wokker-vendor-cutover-recovery.sql` after #657 claim schema
(code first OFF), rehearse rollback. Requires exact #654 origin: current
accepted feed after the previous baseline and no later than actual second
territory activation, full two verified frozen routes, current exact source
snapshot, all pending first seen in that feed, no changed/missing/uncertain or
legacy pending or #653 receipt. No new historical inference.

Keep AUTO_PREPARE, ORDER_ALERTS, AUTO_DISPATCH, legacy observation SEND and
health alert OFF during recovery. Existing current/review/V2 and exact permitted
periodic mTLS required. Configure actual separate transfer authorization and
short ORDER_SOURCE_OK/EPOCH/FROM/UNTIL only after approved permission, enable
`WOKKER_VENDOR_CUTOVER_RECOVERY_READ=1`. UI owner previews exact counts and
explicitly authorizes reading once. Receipt stores no guest text or raw order
list. Copy the generated private canonical manifest to
`/etc/wokker-vendor-periodic/cutover-recovery-manifest.json` root:stage 0640,
no extra ACL, using protected operator transfer (never chat); copy the exact canonical byte string from the private textarea without adding a newline, verify SHA256 against the owner receipt. It is bounded to
30 minutes, same current date and within the separate proof grant epoch/expiry.
Source must include `utils/vendor_cutover_recovery_wire.py`, use
`WOKKER_VENDOR_PERIODIC_CUTOVER_PROOF=1` in reader/transport environments,
with `ORDER_PROOFS` OFF if only one-time rereading approved. Stop/restart the
two services separately after approved root setup, preserving latest baseline.
Only manifest cards are reread for transfer: exact rendered current order,
restaurant/day/rating, text or explicit absence, sanitized contact patterns.
No raw text in journal or DB. The dedicated proof is bound to the exact leased
snapshot and manifest digest, and removed on graceful stop; expiry/permission
loss fails closed. Never reconstruct missing cards.

Owner checks proof for the complete batch and sees counts by territory and
comment state. Independently approve actual batch notification, enable
`WOKKER_VENDOR_CUTOVER_RECOVERY_SEND=1`, then explicit confirmation once.
Send-start receipt and exact proof/snapshot digest are immutable for this
attempt; each pending row gets a separate durable claim in same transaction as
attempted before an independent fresh proof, owner and immutable route check.
No duplicate/uncertain retry; if request or provider response lost, do not
press send again. No ACK of this recovery snapshot because it was not ingested.
Any remaining pending can receive a new explicitly approved receipt only after
old expiry and no pending-claim uncertainty, current day, still exact origin;
never revive sent, baseline, suppressed, changed or old-day records. Stop
both recovery flags and source proof mode on completion/expiry; remove stale
private manifest/proof, retain immutable DB history. Then independently enable
normal new-order preparation/alerts if approved. No auto feedback identity
claim or publication inference. Production permission, actual guest text and
Telegram not tested by fixture.


## Explicit current gap after source epoch transition (OFF)

If source-only collection observed today's orders before a transfer epoch, they
may appear WOKKER-unseen with no ordinary first-observed alert proof. Never
silently consume those rows as a quiet baseline. After all former cutover
pending are resolved and exact approved #660 unknown quarantine is retained,
preview the **fresh current** snapshot. With independently approved source and
queue preparation, keep ORDER_ALERTS/AUTO_DISPATCH/legacy observation SEND and
both recovery flags OFF, run only AUTO_PREPARE. A same-day current prepared
receipt atomically freezes newly eligible pending and both verified routes.
Stop AUTO_PREPARE before the next phase; no Telegram or ACK while pending.

Apply separately approved `docs/sql/wokker-vendor-current-gap-recovery.sql`
after the quarantine migration. It adds one nullable immutable FK to the old
recovery receipt, retains the exact legacy origin constraint condition, and
requires later feed time for a genuine #653 current origin. No old rows are
rewritten. Enable `WOKKER_VENDOR_CURRENT_GAP_RECOVERY=1` in addition to
QUARANTINE and RECOVERY_READ only after exact source grant and both routes are
confirmed. Ordinary sender remains OFF. Existing receipt must be current-day,
prepared, after real second territory activation, exact queued count, no ordinary
auto-alert claim from it, all pending exact, no unknown except individually
approved no-retry dispositions. UI explicitly labels this origin. Follow the
same private exact manifest, fresh reread, proof check and separate owner send
confirmation above; #660 bounds each HTTP attempt. Source proof format and VPS
bundle unchanged. Do not send history, changed, missing, uncertain or claimed
records; read time is not publication or first-seen proof.

If another snapshot appeared during recovery, inspect its exact coverage and
ordinary proofs before enabling live sender. Proof age/epoch limits remain; if
there is a further gap, use another approved current prepared receipt rather
than an unverified claim or quiet baseline. Turn off GAP and recovery flags on
completion; only independent permitted new-order automatic preparation/alerts
may run. A drained #653 receipt may be ACKed only on exact peer confirmation;
otherwise it can be superseded-unconfirmed by a later accepted exact snapshot.
No production source or Telegram behavior established by synthetic fixtures.


## Partial ordinary comment evidence (OFF)

A full list and an individual rendered comment are distinct proofs. Apply the
separately approved `docs/sql/wokker-vendor-deferred-comment.sql` after #661.
Deploy code OFF first. The reader/listener and WOKKER must agree on the separate
`WOKKER_VENDOR_PERIODIC_PARTIAL_PROOF=1` gate; include
`utils/vendor_partial_order_proof.py` in the exact VPS source bundle. All ordinary
source/transfer, mTLS, owner, receipt and territory flags remain required. Start
with a fresh actual transfer epoch after the prior latest capture and resolve
pre-epoch current gap via #661; never manufacture a ledger for earlier data.

Only an exactly identified visible current card's ambiguous text, changed text
or reserved scan-budget deferral may become an explicit unverified v2 marker.
No raw text is persisted in the metadata witness ledger. Auth/activity/origin,
filter, incomplete layout, decreasing count and identity drift still stop the
entire source; a final full rendered-set check precedes publishing. Ordinary
partial reader waits passively after the already verified selector, sampling the
same visible total and rendered card count until three consecutive samples
match (at most six samples, five one-second waits). No provider refresh,
pagination click, or selector reapply in the passive wait. The full existing
pagination, card parsing and identity checks then still run. A decreasing
total/rendered count, unknown structure or any permission/access/filter change
stops; mere card-count instability without proven total growth is fatal.

A verified increase during ordinary partial reading after a same-day,
same-grant baseline may abandon the entire candidate and defer at most two
consecutive regular five-minute cycles, with a separate max 15-minute age from
the last verified capture at deferral time. The old snapshot/proof/metadata
ledger remain byte-identical; health checking or stale (no transport) preserves
the existing ten-minute transport age cap; no accelerated requests, ACKs or
sends. The next complete read validates all prior identities and uses only its
own observation time. A third consecutive increase, unknown layout, decrease,
permission/login/access/filter/identity error or static manual exact recovery
failure stops. Dynamic signed mailbox receipt remains independently strict
about every exact comment; no incomplete recovery proof can be served. The fixed journal codes VENDOR_PERIODIC_DEFER and
VENDOR_PERIODIC_DETAIL contain no guest or order data; generic source_incomplete
does not prove a changing list. This does not retry blocked source access or
change Telegram/queue semantics; fixtures cannot establish the real cause of
a previously generic stop. Ordinary v2 source
markers retain genuine first-observation time, and each cycle rechecks current
cards with fresh capture time; a changed text is not treated as absence. Exact
#659/#661 recovery remains strict and independent. On graceful same-grant
restart, ordinary proof text is removed but metadata-only ledger retained;
missing/mismatched same-epoch ledger fails closed. Revocation/expiry discards
ledger. Never reset a baseline to fix this. Prior-day unresolved rows remain
explicit in the DB; no historical notification replay.

Before any ordinary claim, every new pending needs explicit exact proof. A
missing proof (for example pre-epoch current gap) still blocks the batch. An
explicit unverified proof is durably deferred with immutable own receipt,
frozen route, epoch and HMAC; no attempt, no text, no claim of absence. A valid
proof near source/permission lease expiry can also be held for a fresh read.
Other exact verified rows can independently enter the existing at-most-once
claim/sender. A transport ACK may be confirmed only when all nondeferred pending
are drained and remaining deferred are durable; **ACK is transfer, not message
receipt**. Owner status separates total pending, durable deferred, past-day
expired and uncertain attempts. Later fresh same-epoch proof can send an exact
current deferred row once even with zero newly queued observations; route drift,
missing/expired old proof, other unknown attempts or grant loss never authorize
sending. Never automatically suppress deferred records on rollover or disable.
OFF returns to the strict old guard (pending deferrals block), not automatic
replay. Actual guest text/provider or Telegram behavior not established by
fixtures; inspect live aggregate status and source permission separately.


## Signed exact recovery mailbox (OFF; optional provisioning)

This is a distinct transport-only opt-in `WOKKER_VENDOR_PERIODIC_RECOVERY_MAILBOX=1`
in Amvera and both VPS processes. Never combine with the manual
`WOKKER_VENDOR_PERIODIC_CUTOVER_PROOF=1`. Existing source grants, TLS
client certificate/pin, role/owner permission, ordinary partial/order proof
gates and exact receiver read authorization are retained. The mailbox mode
does not activate recovery SEND, Telegram, ordinary auto prepare or a new
source.

Before enabling, provision once for the current actual order grant and exact
two-territory routing (not per receipt):
- root-owned canonical JSON `/etc/wokker-vendor-periodic/recovery-mailbox-grant.json`
  0640 root:wokker-vendor-stage, with version `wokker-vendor-recovery-mailbox-v1`,
  same `epoch`, `pins`, exact `until` from the order grant, SHA256 of both
  raw root grants (`base_grant_sha256`, `alert_grant_sha256`), existing leaf
  `client_fingerprint` and exact receiver `route_sha256`, exact
  `routes` object mapping every privately configured restaurant key to one
  of the two immutable territory binding UUIDs, `max_items` 1..199 approved
  by owner, and `provider_allows_signed_recovery_transfer:true`. No raw guest
  comment or order number goes in this policy. Obtain route/pins from a verified
  existing owner receipt/scope; never infer or expand them. A change to route,
  grant, pins or certificate requires new reviewed provisioning.
- Root creates a **dedicated** empty
  `/var/lib/wokker-vendor-recovery-mailbox` owner wokker-transport, group
  wokker-vendor-stage, mode 2750, no symlinks or extra ACLs. Add only this path
  to the transport service's `ReadWritePaths` drop-in (`ProtectSystem=strict`
  retained). Reader sees the path read-only via its existing supplementary
  stage group; do not broaden access to the prior receipt dir, browser profile,
  credentials or root config. No root helper or extra listener.
- Exact VPS runtime includes `utils/vendor_recovery_mailbox.py`; preflight
  the dedicated Python venv's cryptography (RSA-PSS, certificate UTC validity
  properties) before enabling. Source/transport accounts and systemd sandbox
  unchanged. Do not copy client private key to VPS; Amvera already owns it.

The existing owner preview and exact explicit read authorization transaction
must succeed first. Only the server then signs that canonical immutable
manifest using domain-separated RSA-PSS/SHA-256 and the already configured
client key; it verifies certificate/key match, never logs the body or key.
One POST to a fixed path inside the existing leaf-pinned mTLS server, with
unchanged Host/TLS/length constraints, can stage that receipt. Reader also
verifies the signature and the root-pinned leaf fingerprint, exact
epoch/route/pins, every item and its assigned binding, sorted unique identity
and time bounds. Receipt is immutable until expiry; exact immediate replay
is idempotent and cannot replace a live receipt. A late transfer (more than
two minutes since authorization or under six minutes remaining), expired
receipt, out-of-scope item, wrong signer, changed policy, or malformed file
is refused. One atomic transport-owned 0640 file; no plaintext credential
is copied. Transport purges valid expired envelopes during its local loop;
if abruptly stopped, expired protected order metadata may remain until
next authorized transport start but cannot be served.

The reader checks the active receipt on each ordinary cycle boundary and
before each exact comment read. No extra refresh/navigation. It emits only
the existing full exact recovery proof after all selected cards pass,
independent of ordinary proof. Missing/changed exact card or ambiguous
comment never yields partial recovery evidence; ordinary proof can continue
only with unchanged full-source guards. Source auth, scope, identity,
permission, layout and repeated instability remain fail-closed. On expiry
the ordinary reader proceeds without a service restart and discards stale
recovery proof on its next successful cycle. The listener serves no distinct
recovery proof before a fresh exact snapshot and active signed receipt; a
prior ordinary five-minute lease may delay availability until the next
regular cycle. No ACK/claim/send is triggered by installation or reading.
The receiver's existing immutable DB receipt/route/proof check and separate
owner send approval remain mandatory. If one transfer attempt is
unconfirmed, do not blindly retry or reauthorize until expiry; check that
exact receipt safely. Existing manual path stays available only when this
mode is OFF. Real provider behavior and production deployment are not
established by synthetic mTLS tests.

Owner read authorization diagnostics: a fixed `409` reason and `receipt_created_by_attempt:false` are returned only for the owner-authenticated decision checks known to occur before any receipt INSERT. Generic conflict, database errors, and lost responses do not establish that no receipt was committed. A committed receipt with `manifest_transfer:unconfirmed` remains a receipt; do not retry before checking the state and expiry. No digest, source freshness, signature, routing, proof, send, ACK, or claim guard changes.

Exact receipt scheduling: the already authorized signed receipt's exact targets are re-read immediately after full visible-list validation and comparison, before the ordinary partial witness scan consumes its bounded budget. Only a complete validated same-capture result can be reused for identical ordinary candidates; ordinary first-seen and change checks, full final coverage, current grant/receipt verification and existing time caps remain. The fixed, text-free reader journal `VENDOR_PERIODIC_RECOVERY: <reason> targets=<n> verified=<n>` distinguishes `verified`, `no_active_receipt`, `before_authorization`, `receipt_changed`, `target_changed`, `comment_unverified`, and `scan_budget`. No protected proof is published for incomplete results, and ordinary snapshot/transport/Telegram gates are unchanged. The ordinary partial scan may retain its existing explicit `scan_budget` statuses when unrelated cards exceed the cycle budget.

The owner-only read-only `recovery_check` returns fixed `409` reason enums with `check_completed:false` for context, snapshot GET, protected proof GET, immutable receipt, reconstructed proof, exact pending list or already-started/empty check. It never includes raw order IDs or guest text, never retries, never sends and does not change guards. Generic transport/database failures remain inconclusive and cannot authorize a send.


### Explicit abandoned prior-day recovery batch (OFF)

`WOKKER_VENDOR_CUTOVER_DISPOSE=1` is separate from all collection and send
permissions. With all senders and automatic preparation OFF, use the owner
panel's **Закрыть прежние ожидающие без отправки** with the exact expired
receipt UUID, only after Moscow day rollover. Preview verifies the complete
pending set against the immutable receipt SHA, current owner/pins/routes,
no claim/attempt, no unresolved unapproved uncertainty, and no active recovery
receipt. Confirm the exact counts/digest once. Only those pending observations
become terminal suppressed, with existing witness/history and route/receipt
records retained; raw pending order numbers are cleared as in existing
disposition. No source/Telegram network call, no ACK, no feed advance.
Refresh read-only status after any uncertain result, never repeat blindly.
Disable this flag after use; it never enables a sender. A fresh complete
snapshot with zero unseen current candidates can use ordinary rollover. If any
new-day potentially eligible observations already exist, do NOT silently
accept a baseline: owner review is required before advancing.


Ordinary partial collection (no active exact recovery receipt) stops initiating
new optional comment operations once 180 seconds of the 5-minute cycle or 150
seconds since capture have elapsed. A single operation/final guard can still
take longer, so this is not a guaranteed lease; the sender retains its strict
3m45 capture-age ceiling and >75s grant margin. All remaining witnesses are
published as explicit scan_budget/unverified only when the complete snapshot
and final source check succeed. The next cycle prioritizes those witnesses.
Active exact receipt proof and all fatal guards remain unchanged.


Before an ordinary partial cycle in the final five minutes of a Moscow day,
the reader waits until the real next date without a provider request, retaining
the previous snapshot and checking health. Permission is revalidated during
the bounded wait. Normal strict date/filter checks then apply to the fresh
rolling URL; no wrong-window acceptance or automatic retry.


### First new-day owner-reviewed queue (OFF)

If the ordinary rollover has zero unseen potentially eligible current orders,
use the existing ordinary baseline/ACK. If there are any, do not accept a
silent baseline. Optional `WOKKER_VENDOR_ROLLOVER_QUEUE=1` (all auto/senders
OFF, existing current-gap + quarantine + read permission required) gives a
separate preview and confirmation for the complete adjacent-date snapshot of
the same grant, with unchanged previous-day overlap and exact routes. It
creates one existing-format current prepared receipt and atomically stages only
the unseen current eligible order observations; old history is retained. It
cannot establish publication time, and sends nothing/ACKs nothing. As the
existing reader resets ordinary proof ledger at Moscow rollover, use the
separate exact current-gap recovery proof before dispatching these observations;
don't turn on automatic sender blindly while this pending gap remains.


### Opt-in automatic adjacent-day current observations (OFF)

Set `WOKKER_VENDOR_PERIODIC_ROLLOVER_CURRENT=1` separately on the permitted
reader and WOKKER (only with existing auto prepare, order alerts, partial proof,
current pins and explicit source/comment grant). It does not activate any
other flag. A full previous source snapshot and its root-protected same-epoch
witness metadata must still be valid. The two captures must span adjacent
Moscow dates, be no more than 15 minutes apart, and preserve the prior current
day's complete unchanged overlap. The reader emits only exact new current
identities with actual first-observed timestamp, not publication time.
WOKKER independently enforces adjacent-day same-grant continuity against its
durable feed, previous-day overlap and unchanged route/owner/pins, unresolved
pending/uncertain fence, and requires a matching explicit source proof marker
for every net-new eligible identity before transactionally staging the normal
current prepared receipt. Unknown comments remain exact deferred; only
verified visible/absent comments may enter the existing irreversible claim
path, with its unchanged >75s safety fence and no retry. If evidence is
missing, an expired grant, a changed prior-day card, a larger gap or an active
recovery receipt, do not advance the old feed or infer a new baseline. Use the
separate reviewed rollover workflow. Zero eligible continues ordinary silent
rollover. Older historical identities never become pending. All previous
behaviour remains unchanged while this flag is OFF.


Integrated release order: deploy application with new flags OFF; stage exact
reader-only runtime through the existing root-owned package checks; verify the
ordinary healthy source and unchanged transport. Separately approve enabling
the continuous rollover flag on reader and WOKKER if the source/comment grant
and existing automatic order-alert path are ready. Manual rollover queue
remains a fallback for a discontinuity; either rollover protection flag blocks
a silent manual commit of eligible current observations. New flag activation
does not extend any grant or approve past observation recovery.


### Owner-approved exact new starting cutoff (OFF)

Use `WOKKER_VENDOR_START_BASELINE=1` only with existing owner recovery read,
source/comment epoch and quarantine permission, while legacy/recovery/ordinary
auto send and preparation are OFF. A current complete healthy protected snapshot
must match the exact owner-approved count and SHA of the canonical source set
(no timestamp). Preview classifies overlap changes into display-group-only
versus rating/restaurant; the latter always blocks. Require zero global
pending, zero unknown except exact previously approved no-retry quarantine,
no active recovery receipt, and pinned complete two-territory routing.
The owner explicitly confirms only that exact starting set. The commit
must inspect another distinct protected capture 15s–6min later with identical
set and prior HMAC-bound durable feed/state/route. Any growth, disappearance,
identity/point/rating change or changed anchor requires new owner review;
the earlier approved count never permits silent expansion. The exact current
group-only shifts may be adopted as mutable display evidence, not publication
dates; old identity hash, state, first_seen, rating, route, delivery receipt,
claim and quarantine are preserved. Previously unseen members become
baseline with no raw order number, no provider send, no ACK. A normal prepared
rollover receipt queued=0 records the exact accepted cutoff and allows the
existing automatic pipeline to resume only once separately authorized.


### Owner-confirmed bounded growth after start cutoff (OFF)

Enable separately `WOKKER_VENDOR_START_BASELINE_GROWTH=1` only together with the existing temporary starting-baseline mode, while all senders are off. The exact previously approved anchor count/SHA remain required. The server proves one unique subset of the full capture by excluding at most two rows (full list cap 100); both complete, distinct captures must have identical normalized full set. Newly added identities must be absent in durable history, current day, and have a unique eligible territory. They are staged as pending with immutable route, not sent or acknowledged by the cutoff. Existing automatic/current recovery must independently verify a fresh comment and exact claim; never retry an uncertain attempt. Any larger growth, missing anchor row, changed rating or point, or failed source proof blocks. This feature does not restart the source or accept stale captures.


### Exact group-only source recovery and split start (OFF)

Only with explicit owner confirmation of the original source wire and ledger SHA, enable `WOKKER_VENDOR_PERIODIC_GROUP_RECOVERY=1`, `WOKKER_VENDOR_PERIODIC_GROUP_RECOVERY_WIRE`, `WOKKER_VENDOR_PERIODIC_GROUP_RECOVERY_LEDGER` on the existing reader. Live authorization, complete snapshot, normal origin/blocker checks, same day/date scope and every old identity/rating/point must match; all old rows must move from today to previous day and all added rows must still be today. Any other change rejects. One private metadata-only archive stores epoch-keyed witness HMACs, first seen/group/rating/point and original digests; never order numbers or comments. The old markers cannot be reused as current evidence. Only new current rows enter normal comment scan and active witness ledger. Remove temporary flag and digest settings after proof; no transport change.

For cutoff reconciliation, enable `WOKKER_VENDOR_START_BASELINE_GROUP_SHIFT=1` along with starting baseline and growth flags when the owner explicitly approves exactly the two additions from the prior full capture to close without sending. `WOKKER_VENDOR_START_BASELINE_PRIOR_COUNT` and `WOKKER_VENDOR_START_BASELINE_PRIOR_SET_SHA256` must be the operator-confirmed historical full normalized list; previous-day rows transformed back to their original today label must reproduce it exactly. Unique subset of approved count/SHA separates approved silent baseline from precisely two previously added identities. Both fresh captures must have identical normalized full set. Exactly those two unseen prior-group additions become immutable suppressed history without raw order numbers, no receipt or delivery claim; new unseen current rows (at most ten) get ordinary pending routes. Other additions, changed point/rating, missing rows, ambiguous subset or absent scope fail closed. No old comments sent; automatic delivery remains a separate permitted activation. No schema migration.

If the source grant was renewed after the previous feed was durably recorded, the exact approved group shift alone may refer to that historical DB cutoff. The feed must still match owner/pins/scope, be the adjacent prior day and no more than 24h old. The source observations in both preview and commit must be within the currently active grant. No ordinary baseline, arbitrary growth, mismatched prior SHA, or pre-grant snapshot can bridge the boundary. Do not backdate the permission or patch the database. No source reader change.


### Separate OFF gate: missing exact unclaimed deferred comment

`WOKKER_VENDOR_PERIODIC_DEFERRED_MISSING=1` is receiver-side only, default OFF.
Requires the already authorized standing partial proof and terminal-missing
source mode (`ORDER_STANDING`, `PARTIAL_PROOF`, `TERMINAL_MISSING`, existing
exact owner, route, epoch and grant window, ordinary order-alert sender).
It does not enlarge source access, retry, query cadence, coverage, or the VPS
tombstone permission. Do not enable as part of the OFF release.

For an otherwise complete unchanged same-day snapshot, independently prove
each disappeared pending row has its exact durable deferred-comment record:
original own auto receipt, generation/binding/mapping pins, immutable current
route and epoch, exact pending state/order, no receipt, ordinary claim or
cutover claim. This is separate from terminal/held evidence. The decision
HMAC binds the entire private missing deferred witness and live grant; the
existing locked intake revalidates it before any update. Bad original proof,
changed row, ordinary unclaimed pending without deferred evidence, claim
uncertainty, or missing route still fail closed.

The existing ingestion sets visibility false, retains original pending
state/first_seen/order/reference and does not create any claim or receipt for
that missing row. New independent current eligible rows use ordinary pinned
routes and exact proof; ACK still requires all nondeferred rows drained and
revalidates every invisible deferred record. Owner status can show
`deferred_not_visible`; the exception view retains current_presence_missing.
This is not dispute/removal or a notification. Exact reappearance never
creates a new pending identity. Without independently current exact proof it
stays held; if an existing deferred row is offered for sending under this
mode, proof checked_at must equal current snapshot observation and be
strictly later than original deferred evidence, with original first_seen
and unchanged row/route. Source tombstones intentionally do not manufacture
new proof for reappearance. No old comment or absent assertion may be reused.
First disappearance at a rollover is not relaxed; an already invisible
deferred row remains pending through the existing quiet next-day baseline,
without replay. All other manual, prior-day and uncertain fences unchanged.
No schema or production configuration changes are required or performed by
this code draft.

### Optional reviewed prior-day absence (OFF)

`WOKKER_VENDOR_ROLLOVER_REVIEWED_MISSING_PRIOR=1` is separate from all collection and send flags. Only the already authorized paused owner rollout preview may accept up to ten absent prior-day visible rows, with at least one unchanged prior-day witness. Exact immutable current scope, routes, unchanged ratings/points, no unseen historical identity, no unresolved non-deferred/held states or active receipt remain mandatory. A sent row needs receipt and matching route; baseline/suppressed rows require no order number or receipt; deferred rows require the exact verified original receipt/route/epoch, held attempts the exact existing approved no-retry hold. Neither absence nor a hold proves a dispute, cancellation or delivery. Preview and HMAC bind the counts and exact witnesses, and owner confirmation stages only the three-day source's unseen eligible current orders without sending. Existing history and old pending deferrals are retained; only visibility follows full source capture. This does not resolve separate current-gap proof or authorize dispatch. Flag OFF retains the strict overlap rule.


### Owner ordinary-proof preflight before current-day rollover stage (OFF)

`WOKKER_VENDOR_ROLLOVER_QUEUE_PROOF_PREFLIGHT=1` is an independent opt-in for the paused `preview_rollover_queue` / `commit_rollover_queue` owner route. Requires already authorized current ordinary partial-proof transport; no source permission expansion. Under the same exact mTLS lease, GET only the snapshot and `/vendor-periodic/order-alert-proof`; validate the canonical exact snapshot digest, epoch, current-day proof timestamps and states. Match every eligible unseen current identity under the existing locked owner/routing decision. Preview exposes aggregate visible, absent, explicit unverified and missing markers, never raw IDs, comments or digests of individual proofs. Missing proof blocks staging; an explicit unverified marker is not a comment absence and may later become an existing ordinary deferred hold, never a send. Exact whole proof digest and counts bind the existing decision HMAC; commit reacquires and validates the same proof and snapshot before any durable update. No ACK, sender activation or production permission changes. The proof is time-bounded and a later normal send still requires independent fresh ordinary proof and all existing claim, route, fencing and provider checks.

Receiver standing authority remains ON during this bounded owner review. The ordinary runtime continues to reject standing plus recovery READ. Only the guarded paused rollover route may validate its own READ flag, with every other incompatible flag and sender OFF, exact partial proof grant/matching derived epoch, and the same HMAC-pinned complete two-territory route comparison. No standing permission is disabled, extended or inferred; invalid flags, route pin or epoch fail closed.


### Terminal ordinary uncertainty isolation (OFF)

`WOKKER_VENDOR_ORDER_TERMINAL_UNKNOWN=1` is a separate, explicitly enabled
policy. Install and attest `docs/sql/wokker-vendor-terminal-unknown.sql`
under the existing dedicated PostgreSQL role procedure first; no startup DDL.
Only the same ordinary live invocation that receives a terminal unconfirmed
provider outcome may insert the immutable, HMAC-bound exception in the
transaction that records the outcome. It is not owner approval or a receipt.
No past row is retroactively converted. A crashed/in-flight attempted claim,
missing table, invalid join, altered HMAC or conflicting disposition remains a
batch blocker, never eligible for a repeat. The original state remains
unconfirmed, with null receipt and order number. Existing owner hold/quarantine
semantics and the sender's proof/route/claim/time fences are unchanged. The
separate exception admin view displays the automatic terminal uncertainty for
manual review; it cannot send or confirm delivery. If the policy is switched
OFF, unresolved terminal rows block intake again; no automatic replay is
possible. No provider permission or route scope is expanded.


### Bounded incomplete-capture recovery (OFF)

`WOKKER_VENDOR_PERIODIC_INCOMPLETE_BACKOFF=1` is a separate reader-only
opt-in, under the same existing standing/partial proof authority. A known
incomplete **new** capture (e.g. missing rating, count/layout mismatch) may
wait to the next regular five-minute cycle, then at most one ten-minute
backoff. Both retries share the existing maximum of two consecutive growth/
incomplete deferrals. The passive current-page origin, blocker, filter and
permission check must succeed before waiting; permission is checked during
the wait. Same-day previous complete snapshot and unexpired unchanged grant
are mandatory. No retry across midnight or beyond the 30-minute last-good
window. Complete list/current proof and the final full guard remain mandatory.
No incomplete snapshot/ledger/proof is published, no new baseline/history
is fabricated, no send is possible in the reader, and the listener remains
unavailable while checking. Unknown or local retained-proof failure, identity
change, auth/CAPTCHA, permission, scope/filter, activity/rate limit, or cap stops
immediately; repeated incompleteness stops after the bounded retries. Fixed
source proof detail codes contain no source IDs/order/card/comment data.
Deploying cloud code does not install this source reader package; separately
review and authorize its guarded update and activation. Default OFF.
