# Native employee ordinary CONTROL read mount (OFF)

Based on permanent employee entry #1098 exact
851864454873c667036f4a9be79c02adf83d33cd. Existing Sales filter is untouched;
the optional `employee_control_filter` hook adds only the existing
ordinary report link /portal-pilot/control after original
connected_for/control_scope. No separate login, password verifier,
cookie/session secret, legacy /control, mobile execution, guest, HR finance,
photo/PDF, upload, create/delete/edit or other module access.

## Source and actual host boundary

- #1098 actual employee entry: native auth role/function-only connections,
  launcher exact public paths, same proxy guard and private session key.
  Do not overwrite or restart existing entry/Sales from this branch.
  Original `utils/native_employee_pilot.py` blob
  13f17b4e361abbac2cc028a33fb6d2c17f01b1a3, original portal_pilot.py blob
  d55495abf4ac8444f4c90370b8a0dad4371d2733.
- #1021 exact 88f55ff1453d8c86ae3cac0b3759864ea9e76473 staged physical
  Control read image with inert always-exit-78 guard. Verify prior captured
  THREE_READ_IMAGES_STAGED_OFF receipt/config ID, not arbitrary local tag.
  #1018 exact 832737249fc767c5c49dbce81ba7819948f49aab provides source.
  #968 ce0531f5cd869b7e9f000ac5beb825447b5818cf and #971
  b805edba6a035dcbc7f70069ed00ac42e1740162 prove real synthetic PG17,
  original CONTROL queries, Unix HMAC and independent restart.
  #1023 exact 3ef89765b1e883e6d2a31acc8433b7ddfb9aca70 contains the
  previous closed all-module seam. Do not mount that fixture runtime.
- Actual ordinary query methods unchanged: routes/portal_control.py blob
  bb00122766981456eb5dbc8d748d44434073ef51; UI original existing
  portal-control.html 9fc719f3e3e790daaccff6beaaac61ab7f600b4e,
  portal-control.js 2485a92310747ac2e10e2f042c0c567401d2056b,
  portal-control.css 435281a070e79abacfa3fab91df63fa2a743cfba.
  The original full /control UI contains writes and must remain closed.

## Review and next isolated staging sequence (NOT authorized to execute)

1. Verify exact source SHA and captured hashes of #1098 and #1021 current
   image and runtime receipt on VPS, preserve existing content/permissions.
   Park only this new reviewed code alongside exact public untouched files,
   in a new root-owned directory separate from live entry and protected DB.
   No mount or restart. Preserve Sales overlay source and existing cookie.
2. Independently qualify actual canonical active ordinary data and dedicated
   read-only scoped projections. Prior #939 proves four views only on
   disposable PG17. Required: restaurants active excluding office, ordinary
   control_template_versions, control_checks excludes guest rows and
   closed/office/unknown categories, control_check_photos only check_id and
   question_key (never image bytes). Dedicated read login and NOLOGIN view
   owner, no PUBLIC raw access/memberships, no write/DDL/TEMP/CREATE/other
   schemas/users/payroll/session data; actual catalog/effective ACL checked
   before any runtime start. Actual shared target has historical PUBLIC
   schema privileges; do not revoke all PUBLIC blindly. Independently scoped
   projection DB or narrowly reviewed ACL remedy, source/retention/row
   proof and owner approval remain HOLD. No DB grants or migrations here.
3. Build a new immutable candidate profile reusing exact locked #1021
   image/readonly source, no raw app.py, no original synthetic startup
   override. Verify UID10005/GID11005, network-none, rootless read-only,
   only approved private PG socket/reader credentials, no DB writer,
   no employee auth key, no external listener. Resource budget ≤512MiB,
   ≤0.75CPU, ≤96 PID. Dedicated /ctrl/read.sock owner UID10005 mode660,
   exact inode/ACL for actual portal UID19002, no public socket. Use a
   separately generated random 32-byte HMAC secret safely delivered only
   to the two respective read-only containers; no chat, logs, repo or
   shared Sales secret. Existing synthetic peer expects UID10003; do not
   start it. New peer source defines UID19002 and exact original protocol
   plus private /internal/control/scope digest receipt. No new public
   internal endpoint. The provided handler lacks a live runtime factory
   and ReaderBinding is intentionally fixture-only; a separately reviewed
   exact real-role launcher and readiness proof are mandatory.
4. Compose candidate portal overlay only after Sales integration is settled:
   pass `employee_control_filter=mount.workspace_filter` to existing
   native registrar, insert `mount.middleware()` between existing public
   proxy guard and exact entry boundary, never replace Sales mount/guard.
   It intercepts only GET /portal-pilot/control and its two static assets,
   POST /api/portal/control/registry and /report. Reuses existing cookie
   and department/role predicates; no external API. Mount constructor
   requires fixture_only=True in this draft; cannot activate as-is.
   Before live pilot, exact independent real transport authority and
   protected operator approval must replace that fixture barrier, not a
   hidden env flag. Caddy allowlist must separately add just these five
   paths, preserving existing route and session behavior; no /api/control
   wildcard or /control standalone link. Keep direct client authority
   headers and legacy Bearer forbidden.
5. Private actual read-only pilot: owner plus independently authorized
   ordinary HR/network and TU own territory, no US/employee/guest,
   closed/office excluded, foreign report 404, revoked session or
   permissions during response denied. Peer returns SHA256 of current
   scoped restaurant keys/territory in same READ ONLY query snapshot,
   then private re-read and central live principal comparison before
   release. Peer outage or scope drift => 503/403, never fallback to
   legacy DB. Verify actual result field allowlist and no photo IDs, raw
   answers or identities. Mobile normal read same canonical link and
   scope (no legacy mobile network override). Real UI and host egress
   smoke, exact no writes/provider, existing Sales and entry unaffected.
6. Only after actual authority and explicit release approval: enable one
   ordinary Control link in existing employee workspace. Independent
   per-container update/health/rollback later via #1078 after modules work.
   On failure revert only module overlay/route; original entry+Sales
   remain available, keep previous immutable slot and receipts.

The target CI in this branch exercises actual portal native employee
registrar and real cookie resolver with synthetic backend and peer:
workspace link permission, existing Sales filter, native mobile/TU scope,
owner read UI, denied roles/forged headers/writes, revocation after reply,
scope drift, outage, data-shape refusal, default OFF. No actual VPS,
production DB, real role/transport, real user, file write, provider,
main or Amvera. Earlier #968/#971 prove isolated actual PG reader, not
this branch's future actual runtime. Fixture-only policy retained.
