# Combined technical peer transition (OFF / NOLOGIN)
Exact #1139 guest-held v2 active 26-mount profile only. Separate lane approval,
not public release. The other lane need not be approved and stays BASELINE.
Both read-only reviews from the common baseline are needed because the shared
restart gate validates both existing NOLOGIN catalogs. The currently mounted
employee portal, Caddy, role passwords, session store and business data are unchanged.

1. Complete core collection and verify current profile. Obtain independent
   Control and Sales read-only review receipts (review.json + six before/after
   files) while both roles are NOLOGIN. Do not copy secrets.
2. Place only the eight exact files (operator + guard.FILES) from reviewed
   source in a new root-owned 0700 directory. Verify exact source bundle pin
   emitted by target CI. Root invokes with `python3 -I -B`:
```
python3 -I -B <source>/combined_reader_transition_off.py apply-nologin \
  --source-dir <source> --approved-source <exact CI bundle SHA256> \
  --control-review <control-review-dir> --control-plan <64hex> \
  --sales-review <sales-review-dir> --sales-plan <64hex> \
  --lane sales --approved-plan <sales-plan> --approval-ref <distinct owner-approval SHA256>
```
   The operator validates exact common baseline and both catalogs, prepares
   protected state with only Sales approval, installs future restart wrapper
   before ident/HBA/ACL, reloads PostgreSQL config (not restart), verifies exact
   unchanged public container/Caddy profile. No OS user/LOGIN grant is made.
   Result `COMBINED_READER_SELECTED_LANE_ACL_STAGED_NOLOGIN_PUBLIC_UNCHANGED sales`.
3. Separately approved exact Sales private runtime may create its locked
   technical UID10008/GID11008, set LOGIN limit2 and validate active private
   catalog, perform offline shadow smoke. Not implemented by this transition.
   CONTROL stays BASELINE; original Control UI/full writes remain a separate
   migration. A later Control technical approval can use the installed
   operator with `apply-nologin --lane control --approved-plan ... --approval-ref ...`;
   no need to re-stage Sales. Same shared flock.
4. Rollback selected lane only after its private worker has stopped and role
   is NOLOGIN with zero sessions. Use installed exact operator (below).
   Reversal removes only reviewed ACL/HBA/ident delta, preserving other lane,
   reloads PostgreSQL, checks same public container. If both baseline restore
   original guest-held v2 drop-in, daemon-reload only; retained state is
   terminal audit material, not reusable for a new installation.
```
python3 -I -B /mnt/wokker-db-secure/employee-combined-peer-composed-v1/combined_reader_transition_off.py rollback \
  --lane sales --approved-plan <sales-plan> --approval-ref <new rollback approval SHA256> --approved-rollback
```
No app deployment, no business write, no new public route, no external provider
calls, no Caddy change. A crash or unreviewed config drift causes HOLD; no
blanket ACL restoration or role termination. If protected stage completes but
drop install fails, rollback recognizes original baseline and makes no edit.
Actual VPS orchestration not tested here, only all exact phase/order and source
contracts plus prior disposable PostgreSQL isolated peer checks.
