# Vendor: visible-page diagnostic robot

Actual read-only verification 24 December 2026: 14/15 authorized active points,
both services, rolling day, 73 visible cards after three ordinary pagination
clicks (14 Today, 59 Yesterday). The observed individual cards expose filled
and empty rendered stars as distinct DOM styles. All 73 matched one exact
restaurant address and five consecutive rendered star positions; distribution
1=5, 2=1, 3=3, 4=4, 5=60. No private guest data retained.

Prototype:
- authenticated ordinary headed browser, manually signed in, no stored password,
  no source token or hidden API, no bypass, no cookie/session export;
- local manifest of exact active addresses, verifies selection, all filters, date
  scope, free visible total below 200, pagination, card layout, rating;
- one bounded read by default; optional max 12 reads, at least 300 seconds apart,
  only with the operator's confirmed provider authorization;
- first read silent baseline, new order observations distinguished from edits
  and reappearances, no raw order numbers in output, no false zero;
- stop on access challenge, any source error, changed layout/scope/period, cap,
  incomplete list, time out. No overlapping job or auto-retry.

Install Playwright and its ordinary Chromium separately. Run only if permitted:
```
python -m scripts.vendor_visible_robot --manifest verified-local-mapping.json --permit-rendered-read
```
The manifest is a JSON object of restaurant keys to exact verified Vendor
addresses. A separately permitted bounded watch adds `--watch`.
No production SQL/flags, delivery or Telegram writes. Visible order number
is NOT a stable feedback identifier; Today/Yesterday is only the UI group,
not a verified review publication time. Individual alerts and durable live
delivery remain blocked by missing real feedback identity/entitlement proof.

## Ubuntu 24.04 VPS: protected supervised one-shot only

This package is deliberately **not** a collector daemon. Use one operator-supervised rendered-page check only after company authorization and confirmation that the provider permits this usage. No production transport, bot token, API, guest comment collection, screenshot, cookie export, CAPTCHA handling, retry, timer or automatic restart. A successful read does not prove a stable feedback ID or authorize autonomous polling.

1. On the existing VPS, keep ordinary installed Google Chrome and its demonstrated sandbox, the dedicated unprivileged user `wokker-browser`, and the protected local desktop accessible only through the existing SSH/VNC tunnel. Use a reviewed checkout of the exact approved commit, root-owned and non-writable by the browser user at `/opt/wokker-vendor`. Do not store credentials in the repository. Install the separate pinned Playwright dependency in the application virtual environment:

   ```sh
   python3 -m venv /opt/wokker-vendor/.venv
   /opt/wokker-vendor/.venv/bin/python -m pip install -r /opt/wokker-vendor/deploy/vendor-vps-requirements.txt
   ````

   The VPS's Chrome installation is reused, not replaced with a browser downloaded by a worker. Give the browser user no sudo permission. Do not start a browser as root or use `--no-sandbox`. If Chrome reports insufficient namespace/seccomp isolation, ordinary TLS fails, or the unit hardening makes the browser fail to start, stop and investigate with the VPS operator; never disable a protection to make this probe work.

2. Keep the existing manually authenticated Chrome profile local to this dedicated user. Close the prior browser fully before starting the probe; never copy its cookies or export session data. The profile, a separate local state folder, and the exact verified restaurant-address JSON manifest must be owned by `wokker-browser` with private mode (0700 directories, 0600 manifest). No state directory can be inside or contain the browser profile. Do not reuse the production outbox directory. Verify today's active restaurant list independently and include both Еда and Деливери via “Все сервисы”. If the verified manifest changes, preserve the old diagnostic directory and explicitly start a new private state directory; do not silently reset history.

3. Use your actual local display and Xauthority path from the existing verified desktop (do not copy credentials). The shell launcher requires a root operator with an interactive terminal; the actual one-shot process runs only as `wokker-browser` in a bounded transient systemd unit. Replace the illustrative paths/display with the existing verified local paths:

   ```sh
   sudo bash /opt/wokker-vendor/deploy/vendor-vps-supervised.sh \
     /home/wokker-browser/vendor-profile /var/lib/wokker-vendor/state \
     /var/lib/wokker-vendor/verified-mapping.json :1 /home/wokker-browser/.Xauthority
   ````

   This is manual startup, not installation of an enabled unit. No systemd timer or `Restart=always`. The process explicitly verifies Chrome's internal sandbox report before opening the normal Vendor page. It asks for the operator's authorization and confirmation of the visible filters. The current authorized session must already be valid; if it is lost, stop. A human must reauthenticate in the ordinary browser separately. No password from terminal. The operator checks “На рестораны”, “За день”, both services, all ratings/comments/statuses, then confirms one read. Failure or ambiguity stops with a nonzero exit; no papering over a 403, CAPTCHA, unavailable source, incomplete pagination, unknown DOM style or scope.

4. Read the one-shot aggregate result and `health.json` in the private state directory. A successful read stores only hashed observation identities, scoped metadata and aggregate counts in SQLite; no raw visible order numbers or guest text in the database/result. First read/new Moscow day is a silent baseline. Restart retains seen hashes to distinguish new visible orders from edits and reappearance. A stopped health record gives a fixed reason code and no count (missing is not zero). The last good comparison state is not overwritten by an invalid read. If another probe holds the lock, do not overlap. The local browser profile remains protected and may contain a normal authorized session; never expose or copy it. No data are sent to WOKKER or Telegram, and no server dispatch claim is created.

5. Only after separately confirmed provider authorization for unattended access, actual complete real reads on the VPS, receiver TLS verification and explicit operator approval should an autonomous worker and delivery integration be designed. They are intentionally absent from this package.

Optional supervised terminal mode: append `--rolling-url` to the same launcher command. It navigates only to the previously verified ordinary Vendor rolling URL, with yesterday/today in Moscow, `period=day`, `service=all`. Existing authorization prompt remains. It verifies all visible filters and exact authorized selected restaurant addresses, prints only aggregate dates/card count and selector mismatch counts, and requires a second explicit confirmation. No checkbox is changed: if selected scope differs, stop and correct the visible view manually with the verified register. Do not select/exclude an unknown address. This is not a headless browser or unattended poll. Browser still runs with protected local X display and verified sandbox; VNC is only unnecessary for the confirmation when all settings already match.
