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
