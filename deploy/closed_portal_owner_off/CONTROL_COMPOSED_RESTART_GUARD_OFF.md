# CONTROL additive peer restart guard (OFF)
Exact #1116 current Sales UI restart/stop compatibility wrapper; no Control public module yet. No command to install this wrapper or modify real HBA/ident/socket/role is provided. Owner must separately authorize exact reviewed composite operator; if Android is already active, rebase to actual exact profile instead of replacing it.

Existing #1116 active_db validates prior HBA/ident/socket ACL exact. This wrapper retains all old UI state/source/approval/profile pins, image and native/Sales role/function/map checks, target PG identity, central pilot sessions zero, directory peer receipt, fresh/source roster and original Caddy. It does NOT fake old bytes to pass old guard. Instead it independently verifies exact previous baseline plus reviewed CONTROL additive delta, exact socket inode/ACL and only valid phases:
- BASELINE old HBA/ident/ACL, reader NOLOGIN
- IDENT_STAGED new ident only, reader NOLOGIN
- HBA_STAGED new ident + HBA, reader NOLOGIN
- ACL_STAGED full exact delta, reader NOLOGIN
- PRIVATE_LOGIN full exact delta, exact role LOGIN limit 2, locked OS peer account.
Any other mix, login before full approved delta, drift, extra privileges, missing file/approval pin or changed Android profile HOLD. Active catalogue preserves #1125 exact projections/owner/source grants with reader-only LOGIN limit 2, no password/member. #1120 exact callable digest and #1125 view digest retained in every phase.

Future actual transition must first stage root-owned composed-state and exact new restart drop-in with distinct explicit approval, daemon-reload (no Caddy change), prove currently running #1116 profile under new guard and BASELINE before any peer change. New wrapper run/stop reproduces original #1116 process/receipts/arguments and probe, no Control mount or route. Preserve existing entry session and old receipts. Then add locked account, exact ident/HBA/ACL CAS in order, validate catalogue, reload HBA, enable only reader role LOGIN limit2, exact private shadow peer proof. For rollback stop exact private reader, confirm zero sessions, NOLOGIN limit0, reverse ACL→HBA→ident, reload, BASELINE proof, only then restore original #1116 drop-in. This proposal has no live apply/install/rollback script, actual operator and combined Control portal isolated mount remain separate gate.

Disposable actual PG17 CI tests each valid intermediate/reverse phase, invalid mixes and active-before-full denied, exact active catalogue, actual Linux UID/peer/HMAC/ordinary report and fail-closed scope, rollback NOLOGIN/HBA/ACL. Full real #1116 profile/actual systemd restart is not tested on VPS and remains HOLD. No real changes.
