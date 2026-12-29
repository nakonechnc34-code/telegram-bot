# WOKKER module boundaries: Control, Табель and Schedule (test-only)

**Standing product/security requirement:** all employees enter every module only
through the original WOKKER site, same HTTPS origin. No module gets a separate
public hostname, public listener, independent public login or direct access.
Existing auth/session issuance and logout remain centralized in Core; legacy
Bearer access in this synthetic fixture is a compatibility check of existing
Control code, NOT authorization to expose a separate Bearer service. Before
production routing, connect the actual same-origin WOKKER portal and prove its
current mobile context cookie/nonce and central session rules. Reject all
client-supplied internal identity/proof headers and arbitrary route forwarding.
Use exact server-side route+method+action allowlist, private container network
with no service/DB host ports, and authenticated private Unix socket or mTLS
between gateway/Core and module. Only HTTPS edge exposed; maintain existing
CSRF, origin, role, restaurant, guest identity and session revocation rules.
Each module independently checks a verified request-bound identity/scope and
its own object access; never infer role from URL or frontend visibility.

Keep one PostgreSQL17 on the same paid 4 vCPU / 8 GB / 80 GB VPS, one migration
operator, one reverse proxy. No different hosting fee needed in principle.
Avoid duplicating full app.py and default pools. Staged lean service budgets,
connection ceilings and actual concurrent load qualification remain necessary.
No live migration, VPS changes, keys, deployment or provider effects here.

## Control at main 8eb8241f

- Auth: POST /api/control/login, /mobile/login, /session/resume, /logout,
  /me; guest profile/directory/home/logout; desktop X-Wokker-Portal=control
  and mobile X-Wokker-Portal=control-mobile plus X-Wokker-Control-Context.
  Actual bound_user, same-origin, mobile context grant, session expiry and
  staff/guest checks are distinct from Sales. Keep centralized; do not
  add a new public login. Desktop control uses stricter portal admission.
- First isolated read: POST /api/control/checks/archive/list. Actual policy:
  mobile + Control access; owner/HR/project network, TU/auditor/mystery guest/
  standards network without author, ordinary admin own or explicit network.
  List *never* returns author even to privileged roles. Detail
  /checks/archive/detail has separate author and original source PDF policy.
  /checks/archive/download uses native cookie/hint or bound portal context.
  Leave detail/PDF/attachment access with Core until a separate reviewed
  privacy projection and historical guest masking qualification. Never copy
  original photos, author or free-text answers into an unprivileged box.
  Existing checks/operational/review is retired (410), do not revive its mutation.
- Candidate read-only after review: restaurants, settings, templates,
  assignment-catalog, guests (sensitive; privilege gate), checks list,
  registry, reports/manage/list|get|version|photo, checks/report,
  checks/operational, tasks list/history|assignees|evidence, documents list/read, receipts
  and /file, schedules, HACCP equipment/readings, academy/statistics,
  analytics/trends/corrections/rating, notifications. Every name is a
  *classification candidate*, not a grant. Some reporting routes contain
  private evidence, author/history or management-only state.
- Mixed/write execution lane: templates/save|delete, checks/assign,
  checks/self-start (self-catalog is execution-scoped read), draft|draft/save|draft/photo|draft/photo/delete|
  draft/receipt, checks/photo|complete, receipts/delete, task/change,
  HACCP equipment/save|readings/add, schedule/save|pause,
  documents/save|acknowledge,
  notifications/read, reports/manage/change. Preserve revision/locking,
  audit immutability, author/evidence publication, snapshot and photo
  history, receipt deletion protection; no broad path forwarding.
- Photos/PDF: checks/report/photo, checks/operational/pdf|download,
  checks/photos, checks/operational/evidence, /photos/{id}, tasks/photos, /task-photos/{id},
  archive/download, task evidence/photo. Exact MIME/private no-store,
  download disposition, session-scoped access, guest evidence revision,
  image byte limits/resource isolation. Photos/PDF/receipt content is
  kept in PostgreSQL (BYTEA) and certain shared /data paths; all files
  require ownership/scope. Do not mount or read them in list reader.
- Existing app.main unconditionally runs Control schedule_worker
  (scheduled check creation and expired receipt upload cleanup) and
  control_email.email_worker. Separate durable single ownership before
  extraction; /api/control/email/settings + /save are management only.
  No duplicate email, claim, notification, cleanup or schedule workers.
- UI/static: control.html/js/css, control-mobile-v3.html/js/css, mobile
  manifest/sw/icon and PWA assets, control-operational and report-v3 files,
  portal-control wrappers. /api/portal/control/{registry|report},
  legacy/mobile pages and native Control endpoints under own auth;
  versioned same-origin static routes and exact CSP, no separate site.

## Табель and Schedule

- Auth: legacy /api/timesheet/login/logout separate hashed session,
  _timesheet_user and timesheet_allowed; existing same-origin cookie
  X-Wokker-Portal=timesheet uses primary_enabled and fresh session touch.
  Ordinary admin attendance reads limited to GET workspace, POST restaurants,
  POST matrix, not payroll or rates. TU scoped by actual restaurant territory.
  HR/project/owner network with current grants. Guests denied and historical
  guest identity filtered in non-privileged reads. Tenant restrictions are
  server policy, not a signed client-supplied role.
- First read candidate: POST /api/timesheet/restaurants (no payroll).
  Then GET workspace/audit, POST matrix, GET cell-edits, GET report-center,
  POST reports, accruals, approval/status and GET approval/overview,
  rates/history/rate-employees, import history/partial reports/file,
  export_excel, /kol, /kol/excel, /kol/attribution, /kol/plans.
  **Matrix portal path performs FOR SHARE on actor and chosen restaurant**,
  removes payroll fields and guest identities, locks scope. A naive
  read-only role/forwarded identity would break this fence; keep Core until
  exact review of the transaction and safe scoped projection. Payroll data,
  employee identity, rates, audit changes and imported source files need
  different least-privilege read lanes. Office only when actual Табель
  scope permits; schedule/Control/Sales filters differ.
- Mixed/write: GET/POST rounding, workspace, GET/POST/DELETE matching,
  POST save_cell, import_attendance/{stage,preview,delete} and import itself,
  partial report preview/stage, settings/save, accruals/add|approve|reject,
  payments/add|employee (review exact body), approval/transition,
  individual-rate, rate-requests/decision, kol/plans, kol/attribution.
  Preserve advisory locks, approved-month immutability, version/revision,
  wage rounding, payment register receipts, no duplicate imports/replays.
- /api/timesheet/payment-registers (actual PREFIX in timesheet_payments):
  list, policy/accounts/account-history/legacy-periods/companies/
  supplement-kinds/supplements and register Excel/detail are protected
  payroll operations, some GET+POST mixed. preview/create, transition,
  company coefficients/edit, supplement submit/edit/decision create or
  approve authoritative payment state. Keep in a separate tightly scoped
  payroll lane after read-only role and lifecycle tests, not generic staff.
- Portal /api/portal/timesheet/{restaurants|matrix|export|edit|approval|transition}
  has own policy and object-level scope. Original static timesheet.html/js
  and portal-timesheet JS/CSS must stay same-site and version-compatible.
- Schedule /api/schedule/restaurants|week|overview|settings are read
  candidates, day/save and company/restaurant settings/save are writes.
  /api/portal/schedule operation dispatch includes publication and iiko
  roster/attendance lanes (V7 and earlier pilots). Employee own published
  shift; TU territory, HR/RP/owner network; office/closed restrictions,
  mobile read-only UI vs desktop edit; iiko source identity mapped exactly.
  Retain schedule_repository/workspace/settings transactional semantics,
  roster admission and separate notification/FCM owner. No iiko calls
  or job migration from a read-only test. schedule page, JS/CSS and portal
  assets same origin, no direct standalone public page.

## Concrete fixture

Two real HTTP processes, original full registered core (but NOT app.main
worker loop) and synthetic read-only archive process. Actual original Control
mobile Bearer control_user and archive.policy authenticate, test-only Core
bridge signs a 5-second Ed25519 assertion bound to exact method/path/raw body
SHA256, network/own key and reader's fresh one-use nonce/epoch. No raw bearer,
user row, identity or author-disclosure grant passes to reader. Wrong host,
client assertion, cookie/portal headers, body substitution, reader replay and
old epoch after restart rejected. The synthetic direct reader can be called
only on runner loopback; not a proposed public endpoint. Production requires
private authenticated transport and central cookie/mobile context proof.

Reader uses operator-owned security-barrier projection views returning only
completed-check id/key/time/score/guest boolean and public restaurant labels
plus opaque grouping rank instead of territory manager ID. No raw guest_id,
completed_by, answers, definition, user row, session, photos, PDF, writes,
author history or underlying table access. Tests inspect actual grants and
denials. View predicates reuse exact current archive constants and shared
validated_list/summary; synthetic SQL scope and grouping response is compared
against real original HTTP for eight roles and filters, including closed/
office/draft/trash/unknown. Original Core detail keeps identity policy
(owner/HR/RP only for guest report; others hidden), not extracted. Actual
reader stop/restart while original Core reads remains responsive; logout
revokes next request at Core. No extra production rights. Existing mobile
cookie/portal-context, actual TLS pinned role/projection security, RLS policy
inventory, real private transport, broader Control routes, photos/PDF/email/
notifications and production performance remain separate gates.

Production plan: central login/auth gateway and exact route deny-by-default;
qualify narrow read list; refine read boundaries (Control metadata, then
Табель restaurants, then scoped matrix) without adding public endpoints.
Only after read proofs move write workflows with separate transactional
roles/single-owner jobs. Each approved image can update independently after
per-box health and scope verification, keep old Core serving until authorized
switch. No migration or external port changes.
