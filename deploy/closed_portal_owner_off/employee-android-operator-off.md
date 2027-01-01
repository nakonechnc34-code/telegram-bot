# Existing Android guarded overlay operator OFF

Exact installed #1116 UI operator SHA 9bf4f3c9… and #1123 tested source. No APK, no OTA, no FCM, no provider, no database role/schema/business writes. Same central employee auth and revocation. Any new Sales/Control overlay/profile, source receipt, roster or Caddy drift is HOLD; do not activate concurrently. This candidate only adds exact native routes and preserves browser paths. The old Caddy config must match ad0464b6…; candidate Caddy differs only two path allowlists and comment.

Stage exactly five source files, root-owned mode 0600, in new root-owned 0700 directory:
- public_employee_android_runtime.py
- android_existing_native_mount.py
- public_employee_android_guard.py
- Caddyfile.employee-android-pilot (from deploy/wokker-maintenance-off)
- wokker_native_token.py (unchanged exact old source in utils)
Operator itself separately root-only. Use an empty 0700 review directory. Review emits exact plan pin; no change to public service. 
```
python3 -I -B "$OP" review --source-dir "$SRC" --output-dir "$OUT" --shadow-only
python3 -I -B "$OP" activate --source-dir "$SRC" --review-receipt "$OUT/review.json" --approved-plan "$PIN" --approval-ref "$OWNER_REF" --shadow-only
```
Shadow has separate durable state and unique Unix socket/container, uses original active receipts read-only, no login/credential POST, tests root/mobile and native unauthenticated 401; native login POST denied, no public switch, transient exact systemd restrictions. Existing original container and peer identity rechecked after shadow. Does not publish. Actual switch requires separate fresh non-shadow review/approval (new output directory):
```
python3 -I -B "$OP" review --source-dir "$SRC" --output-dir "$REVIEW"
python3 -I -B "$OP" activate --source-dir "$SRC" --review-receipt "$REVIEW/review.json" --approved-plan "$PIN" --approval-ref "$OWNER_REF"
```
The approved actual operation repeats isolated shadow, stops exact existing portal, replaces reviewed Caddy allowlist, restarts exact Caddy (admin off; dynamic proxy UID may change), and starts new portal using fresh kernel peer UID/ACL. Expect a short interruption, not uninterrupted deployment. Same session secret/store, no reset. New runtime verifies old UI/auth/Sales receipts and own approved receipt. Public anonymous root/mobile, original assets, Sales/native 401 and unavailable paths verified. Physical old Android login test is separate; existing corporate login once, no new APK. If activation fails, restore exact old Caddy/drop, restart old portal with freshly derived peer UID and verify old #1116 profile; unrelated config/profile drift is HOLD rather than clobber. Explicit rollback:
```
python3 -I -B /mnt/wokker-db-secure/employee-android-overlay-v1/employee_android_overlay.py rollback --approved-rollback --approved-plan "$PIN"
```
No live execution performed by development agent. Synthetic operator tests prove exact Caddy diff, immutable mount profile, shadow separation, fresh proxy identity and rollback ordering. Actual #1123 CI covers Caddy routing and PG17.12 bearer-cookie scope. Physical target shadow and device tests remain pending.
