# Closed original Sales browser · OFF

This draft builds on #969 (which separately proves a single owner-authorized
archived file-group value, not a full Sales dataset) and reuses the already
pinned #948 actual router and reader on disposable PostgreSQL 17. It does NOT
read, mount, reclassify, export or extend that real archive or use an owner
account. There is no operator/armed mode in this test. Never run this on a
production host.

The gap in #948 was browser rendering and native form navigation, not HTTP
JSON parity. This one targeted CI test exercises the unchanged original
portal/mobile and desktop Sales HTML/JS in Chromium at 390×844 and 1440×900.
Fresh synthetic accounts use the original login form and original server
session, then the original module launch form, not a captured cookie or
synthetic user-header override. The one fixture-only boundary addition permits
the real unauthenticated guest-home status probe with no guest cookie; guest
sessions and other guest data remain forbidden. Browser transport is private
portal loopback only, same canonical HTTPS origin, independent CA/name
validation against the generated test certificate, browser pin of its exact
SPKI, and an opaque loopback relay; there are no public ports, external DNS or
intercepted/fulfilled application responses. Existing #948 mocks iiko only in
its own fixture. All containers run network none and test cleanup removes only
its generated Compose project. Build/network package retrieval is restricted
to preparing the hosted CI fixture before runtime.

Scope: mobile owner overview/history (yesterday), selection, plan and rating;
desktop TU historical overview; no-grant, forged Authorization, closed point,
foreign TU point and no-context rejection; repeated access following central
logout, including saved old cookie rejected. No separate Sales login, no live
business data, no actual device, no external TLS, no production deployment.
This is not a new speed benchmark; no repetition of #948 ABBA or #969 armed
runtime. A passing result means only browser + read surface on synthetic
full history, **not** that the isolated one-row #969 historical projection
has a full dashboard-compatible contract.

## Exact remaining HOLD

- #969's protected projection has one file-backed point/day/amount. The actual
  mobile/desktop dashboard uses full date-window coverage, previous periods,
  check/discount/channel/hour evidence, mapping, role/point scope, directory
  and revisions; do not generate or infer fields from one total, substitute
  live iiko, or attach a broad database reader. A separate verified projection
  and fresh authorization are required for an expanded real-data pilot.
- #948 routes only mobile overview/plans/rating/restaurants/home-preview
  to the split reader. Its desktop me/restaurants/dashboard are the original
  portal-side subset, not a split desktop processing proof. Desktop reports,
  plans/rating/settings, manual and other mutations, exports and live iiko
  are not admitted by this perimeter. Service worker/PWA is not tested.
- The current exact synthetic inherited scope is mobile TU network read (18),
  desktop TU three points. That difference is not a new permission decision;
  reconcile it in the agreed separate admin rights matrix before a general
  employee launch. Do not widen #969's actual owner-only pilot.
- The standalone owner-only pilot and local image/source receipts from
  #963/#969 remain independent and unchanged. Do not start real login, new
  ingress, production, DNS, Telegram, migration or Amvera from this draft.
