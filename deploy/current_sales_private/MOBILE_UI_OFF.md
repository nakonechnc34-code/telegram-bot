# OFF · original mobile Sales route, scoped current-only view

This is **not the original full Sales dashboard with replacement data**.
The independently qualified current-only #1003 projection is the
only possible metrics source in this private profile. The existing
/sales/mobile route, original shell, brand, navigation style, CSS,
and native central session issuer remain unchanged. No separate login,
public port, provider, worker, live source, or new public page.

Normal application: no CurrentOnlyMobile AppKey; byte-for-byte original
sales-mobile.html, sales-mobile.js, sales-mobile.css and native route
inventory stay unchanged. Neither query parameters, browser headers,
environment variables nor localStorage can select the private profile.
Only the explicitly armed private gateway (already independently
qualified native owner/authority and #1003 source/reader binding) can
register it, before native Sales registration:

    from deploy.current_sales_private.contract import load_portal
    from deploy.current_sales_private import mobile
    from routes.portal_sales import register_sales

    binding = load_portal(private_portal_binding_path, externally_approved_sha)
    mobile.mount(app, binding)       # after native central session registration
    register_sales(app, frontend)   # or the existing central gateway's call
    mobile.verify_private_routes(app)  # after all route registration, before start

No default app registration is added. In the private profile, the
native register_sales branch exposes only existing /sales/mobile and
its existing static asset URLs (private gate + binding expiry on every
asset). The separately mounted #1003 current endpoint is the only
report endpoint. The original HTML shell is served with an exact
server-owned marker, disabled unsupported controls, and the same
asset paths selecting a narrowly scoped script/styles. No client
selector or extra module entry route. The native page itself requires
actual current central staff/Sales/owner and active non-office scope;
the report checks the same before AND after UID/HMAC IPC.

If the gateway already registered mobile, or registers any legacy
Sales/Android/dashboard/plans/rating routes, verification HOLD rather
than serve a mixture. The current-only isolated gateway is NOT the
public full portal app; do not attach it to the running full app or
bypass existing native authority.

## What the UI means

- One current owner-approved directory key only; today / yesterday
  Moscow. Toggle between the two already returned days without an
  additional report request. Code label is the exact stable key,
  not a fabricated restaurant name.
- Actual independently qualified source + fresh: exact decimal
  turnover, checks, discounts, bounded channel totals and optional
  completed-hour turnover. An unknown metric is a dash; explicit
  confirmed zero remains zero.
- Actual source stale/refreshing: explicitly "Последний подтверждённый
  товарооборот", timestamp and "Не текущие данные"; never promote
  last-good or show completed-hour/live metrics. Browser can demote
  a fresh state on elapsed time only, never promote stale.
- Synthetic receipt: unmistakable "Тестовый контур"; **NO monetary
  amounts, no checks or turnover in the DOM**. Even fresh fixture data
  remains rehearsal. Synthetic stale is labelled non-current.
- Unavailable/expired/malformed/401/403/503: clear all previously
  displayed values, show unavailable/access closed, return through
  the portal. Manual retry only reads the same private projection. No
  fallback to legacy API and no fabricated zero. Visibility return
  rechecks the native session/current binding; hidden page discards
  numbers. No automatic provider collection or background polling.
- 7/30/custom range, restaurant picker, plan, rating and other legacy
  tabs remain visibly disabled in this narrow profile. Full dashboard
  and genuine history/plan/rating data are a separate future contract.

## Acceptance and actual launch gate

Use the exact #1003 source-only reader preparation/start/rollback and
independently reviewed real qualification, raw source/authority/company
bindings, separate verified current projection, publication approval,
Unix role ACL and gateway source image. This PR changes only the
private portal mobile assets/hook; it neither changes the reader
image/provenance format nor restarts a running pilot. Build a separately
pinned gateway image of the approved current-only profile, no live
switch without the actual root operator's permission. Do not copy
synthetic auth or source receipts into real operation.

Target browser is actual Chromium, 390/360 mobile viewport inside
network-none disposable PG17/portal/reader rehearsal. Browser native
same-origin mobile login endpoint issues the actual cookie, then opens
the original /sales/mobile route; no route fulfillment/fake cookie.
The full original login-form/workspace/launch browser flow was proved
separately by #975. This test proves the narrow original mobile route,
not the complete original portal workspace. Verify rehearsal hides all
money, unsupported tabs disabled/no request, exact original page path,
reader DOWN 503 clears state, reader UP same portal/session recovers,
rehearsal stale labelled, logout revoked and unauthorized page no
content. No extra provider requests, receipt/snapshot unchanged, no
published network port. Pure UI tests exercise generated actual-shape
fresh/last-good/invalid contracts without marking any fixture as actual
source; actual current publisher/owner receipt not available, so no
real-data browser claim. Before customer launch repeat actual owner
mobile read with independently verified source numbers, then the
original full UI/role/other modules only after their own acceptance.

Rollback: disable the current-only gateway registration or restore
the exact previously approved private gateway image, not main/Amvera.
Stop only the scoped Sales reader if needed; original portal authority,
kernel, DB and previous sessions untouched. No public switch, no
worker/Telegram, no actual VPS operations in this draft.
