# WOKKER independent Vendor collector

Separate Amvera application; does not launch inside WOKKER web or share its
database/Telegram credentials. Default mode disabled. Image contains only the
five collector modules and pinned Playwright Chromium, not the web system.
No provider credentials are committed, entered by the collector, exported or
copied from another browser profile.

Deployment package: copy this Dockerfile and amvera.yaml to the separate
project's repository root, keep the deployment Python files under
deploy/vendor-collector and the five utils files under utils. One replica.
Set COLLECTOR_MODE=preflight first; no public desktop is exposed in this mode.
Require sandbox_preflight_ok in actual hosting logs. Never remove the sandbox
or increase privileges to work around an unsupported hosting environment.
The application remains paused after a failed preflight rather than retrying.

For initial manual authorization only, create a temporary HTTPS domain for
this separate project. The operator sets a unique strong setup password as an
Amvera secret, COLLECTOR_SETUP_PASSWORD, with a matching username setup, sets
COLLECTOR_SETUP_ORIGIN to the exact HTTPS origin, COLLECTOR_SETUP_UNTIL to an
absolute UTC expiry no more than 20 minutes in the future, and mode setup.
The login browser is protected by HTTP basic auth and an exact WebSocket
Origin, with VNC and its bridge bound exclusively to localhost. Clipboard
sharing is not enabled. The owner signs into their own authorized Vendor
account manually and chooses the complete active restaurant scope.
Do not enable run before the owner confirms setup complete. Setup expires:
the desktop route is closed and the browser context is closed. Remove the
temporary public domain and setup secret before switching to run.

Mode run uses the private, non-root persistent profile created directly on
this service's storage, and the separately provisioned WOKKER observation
credential. It accepts a private JSON manifest of every verified active
restaurant address (not the delivery territory), explicit authorized-source
and operator flags, and a distinct dispatch flag 0 or 1. First use 0.
The normal source page is opened/reloaded once per five-minute cycle;
full coverage, filters, visible cards and current date are verified.
When enabled, /next and /dispatch send only current territory eligible
orders and the exact visible guest comment. No text is retained by worker.
Unknown layout, blocked/login wall, failure, unconfirmed Telegram delivery,
or unavailable transport stops and leaves the process paused. The provider
logs contain only predefined states/time/counts; inspect on the private
Amvera console. No automatic CAPTCHA solving, credential entry, proxy rotation,
stale snapshot replay or insecure transport fallback.
 
Requires WOKKER server version with territory and comment support. Existing
external TLS/proxy configuration remains authoritative and may reject changed
private ingress addresses. A permanent transport with provider-confirmed
trust or separately authenticated end-to-end TLS must be verified before an
unattended reliability claim. A failure-state Telegram notification is a
separate scoped integration; current worker only writes aggregate status.
