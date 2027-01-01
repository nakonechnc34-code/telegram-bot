# OFF private native owner credential proof client
After actual #1051 first private runtime (approved, exact native roles/HBA),
scope-approved user enters existing WOKKER owner password once in a
trusted hidden local TTY. No login retyping: client derives canonical
owner login from prior #969 protected receipt chain, compares with current
#1038 aggregate receipt; never prints owner/login or password. No public
HTTP/TLS endpoint used. Runtime must be exact Unix socket with private
0700 directory and 0600 socket, no proxy access. Client uses actual
registered native login/session/workspace/logout routes, canonical Host
and Origin, no forwarded identity headers. Cookie only in process memory,
checks Secure/HttpOnly/SameSite/path/no Domain, no retry. Logout/recheck
on every known successful login, uncertain session outcome HOLD and
read-only store verification before retry. A root-private receipt records
only owner-recovery hash, socket identity and fixed result.

Only after independent user approval for the actual private credential test:
`python3 -I -B private_owner_login_smoke.py --owner-recovery PRIVATE_1038 --historical-dir PRIVATE_969_DIR --receipt NEW_PRIVATE_DIR/private-smoke.json --approved-private-smoke`
Default workspace no module links. Optional --expect-reviewed-sales-tile
only if separate actual Sales mount approved. On success exit 78 deliberate;
public owner/employee rollout requires separate policy/rights/transport
decisions. User password is not cached, not logged or in argv/env/chat.
This PR only synthetic client tests; actual credential and host remain untested.
