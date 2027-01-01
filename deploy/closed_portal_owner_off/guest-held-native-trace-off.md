# Guest-held web asset repair + native diagnostic overlay OFF

Exact #1137 browser proof: original guest OFF/404 hides mobile login and shows desktop error; corrected assets show existing staff form, true guest 5xx stays error, authenticated staff Sales unchanged. Exact active #1127 Android profile required. Runtime retains original auth/Sales/UI/Android receipts and Caddy config, additionally binds exact new two assets and diagnostic native mount. Android authentication algorithm, HMAC, TTL, scope/rights, response and status unchanged. Fixed traces only route LOGIN/WORKSPACE, stage, HTTP status, fixed error category. No account identity, body, passwords, bearer, IP, SQL/exception text. CI tests exact old v16 Java NativeHttp+NativeSessionTicket against disposable PG17.12 actual native auth via loopback-only shim (no actual APK/device), plus operator exact mount/rollback.
 
Root-owned 0700 source dir, exactly four files root-owned 0600:
- portal-pilot.js (frontend)
- portal-mobile.js (frontend)
- android_existing_native_mount.py (diagnostic-only)
- public_employee_guest_held_runtime.py
Operator separately root-only. Empty root0700 review dir. 
```
python3 -I -B "$OP" review --source-dir "$SRC" --output-dir "$OUT"
python3 -I -B "$OP" activate --source-dir "$SRC" --review-receipt "$OUT/review.json" --approved-plan "$PIN" --approval-ref "$OWNER_REF"
```
Approved action repeats exact isolated transient systemd shadow using original live receipts RO; no auth POST, no public switch until exact old profile/source confirmed; one portal-only restart, Caddy unchanged, existing session secret/store unchanged. Actual shadow verifies both assets served by hash, native anonymous 401, guest endpoint still404. External browser login form and physical existing Android subsequent user-controlled login are separate. New trace marker `EXISTING_ANDROID_AUTH_TRACE LOGIN|WORKSPACE STAGE STATUS KIND`; operator can inspect only these lines; never log raw requests or credentials.
 
Rollback exact prior Android profile only:
```
python3 -I -B /mnt/wokker-db-secure/employee-guest-held-web-v1/employee_guest_held_overlay.py rollback --approved-rollback --approved-plan "$PIN"
```
If active profile/source changes due Core/Sales/Control, HOLD/rebase; no shared live operations. No APK, no Caddy restart, provider, business/role writes or live activation by development agent.
