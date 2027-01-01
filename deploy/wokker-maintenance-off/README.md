# Temporary WOKKER Users holding page (OFF, preparation only)

A standalone static page for the existing WOKKER Users hostname while the
central authentication and modules are not available. The approved brand
mark is byte-for-byte copied from `frontend/icon-192.svg` at main
`65f2deff806eac5ce31913ce66597437baf08af8` (blob dd58edb9b57e6356b34b6d0ebfe3acca089667fa).
No active login, links to modules, credentials, personal data, forms,
JavaScript, tracking, CDN or provider calls. No claim that login is working.

## Closed host rehearsal

1. Obtain the exact reviewed four files from this PR commit: site/index.html,
   site/maintenance.css, site/wokker-mark.svg, nginx-loopback.conf. Verify
   the commit and each file digest; do not download another checkout's code.
   Install as a new independent root-owned read-only directory, e.g.
   /srv/wokker-maintenance/current; **never overwrite a running site**.
2. On the preparation VPS, ensure port 18088 is unused, install no packages
   without prior approval, do not stop/reconfigure an existing ingress.
   Copy the dedicated config to a new private runtime prefix. Start its
   local nginx using that prefix and config only after operator approval.
   Example with the existing installed binary:
   `nginx -t -p /absolute/private/runtime/ -c /absolute/nginx-loopback.conf`,
   then the same command without `-t`; validate that it binds 127.0.0.1:18088 only.
   Stop only this dedicated instance with its own prefix/config and PID
   file when done; leave existing nginx/service unaffected.
3. `curl -i http://127.0.0.1:18088/` must show HTTP 503 with the branded page.
   GET /maintenance.css and /wokker-mark.svg are 200. Other paths (including
   /login, /api/*) return 404; POST returns 405 and no form exists.
   503 is deliberate and discourages indexing; never send a fake 200 login.
   CSP blocks scripts, forms, frames, external connections and resources.
   The server has no request access logs or application/session cookies.
4. Only after separate owner authorization and verified DNS, certificate,
   hostname, existing port and service inventory: point the existing
   authenticated HTTPS ingress hostname wokkerusers.ru at this *loopback*
   service, keeping TLS on ingress and forwarding response status/body.
   Permit only paths `/`, `/maintenance.css`, `/wokker-mark.svg`; do not
   proxy old API/auth endpoints. Disable proxy error interception for this
   temporary upstream so 503 retains the page; no auth redirection, old
   session integration or fallback to Amvera. Do not make HTTP-only public
   entry or expose 18088 on any external interface. No DNS, TLS issuance,
   firewall, public routing or actual service changes in this PR.
5. The gateway must not be switched to actual login until central native
   authentication is verified. Undo only the isolated temporary route
   after the real entry is ready; never replace the real site files.

CI executes nginx on disposable runner loopback; validates status, CSP,
no active input/form/script, exact existing icon equality, and captures
phone and desktop screenshots with the runner's installed browser.
