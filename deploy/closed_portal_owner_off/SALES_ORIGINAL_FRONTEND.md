# Exact original Sales frontend native read-only integration (OFF)

The actual old Amvera main 65f2deff806eac5ce31913ce66597437baf08af8
already exists in the full portal source image: HTML, CSS, JS and mobile
manifest/icons are checked by Git blob hash directly from that revision.
No custom markup, chart or replacement table. Only desktop legacy native
meta injection (exact original portal_original.py behavior) plus a small
read-only convenience request guard loaded before exact legacy JS, and
tight CSP with exact three old inline event hashes.

Do not deploy this module alone. Native current-user and authorized point
scope must be enforced server-side for page and every data endpoint, with
existing peer/session/role authority. The guard blocks provider and mutation
requests before network but cannot replace server authorization. Existing
native auth and logout remain; no Sales password/token or extra entry.
Desktop canonical /sales, mobile /sales/mobile; preserve native device
redirect and direct link behavior. Existing portal module assets and favicon
are owned by their current registrar, not this one. Backend mount must add
STATIC_ASSETS paths with exact version query, and matching launcher/Caddy
gates, without registering old raw app routes or duplicate URLs.

Original desktop requests use X-Wokker-Portal:sales as a route hint, not
identity; old mobile uses same-origin native cookies. Body/read predicates:
desktop me/restaurants/dashboard/restaurant-turnover/order-type-report/
hourly-average/hourly-comparison/plans(get or absent)/rating/products/
records/order-type-settings(get); mobile restaurants GET, overview/plans/
rating/home-preview POST. Native logout only. No settings writes, uploads,
secrets, provider tests/sync/delivery, standalone login, or other actions.
Old desktop live_turnover and mobile_refresh requests must read qualified
local cache only. Plans editing/preview and provider flags MUST be false
until their separate authorization; unqualified historical/current values
must remain unknown or endpoint HOLD instead of success with fake zeros.
The original dashboard already renders many coverage/unknown states; any
legacy route which coerces unqualified values to zero remains HOLD.

Original external Inter stylesheet/font hosts are restricted to original
Google Fonts only; no referrer and no other external connections. Synthetic
browser test blocks external network equally on reference and restored page,
so font fallback does not affect comparison; local font vendoring can be
reviewed separately if needed.

Synthetic Chromium desktop and WebKit mobile compare original old documents
with native guarded documents under identical exact old-contract fixtures.
No production database/provider/auth, actual dependency or scope smoke is
claimed. Actual verified full read backend and current metric authority
must be integrated separately before release.
