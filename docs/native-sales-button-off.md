# Native scoped Sales button — isolated OFF
Actual current superadmin direct /sales works. Original navigation POST rejects browser Origin when the existing no-referrer policy causes Origin:null. Keep exact POST CSRF checks. Candidate variant changes only Sales links to ordinary existing authorized GETs; all other launch destinations retain original form. The original shared JS remains unchanged. This source is only for the existing native isolated Sales profile, mounted RO over /app/frontend/portal-module-launch.js; do not merge it into legacy full portal assets indiscriminately.
 
Browser fixture uses full original portal HTML/JS and real isolated native Sales routes with synthetic current owner/session/directory, no external traffic/DB/provider. Checks old Chromium navigation POST rejection, new desktop/mobile GET, anonymous GET401 and other module POST preserved.
 
Independent actual shadow helper on current V3 uses unchanged live receipt files RO, network-none separate container/socket, anonymous-only native guard, exact candidate asset hash via direct kernel peer lookup and all six protected 401s; original public app remains unchanged. It neither changes Caddy nor role/HBA/ident/session state. Stage candidate root0444 in a new protected root0700 source dir, exact script root0600. Read-only review and separately approved shadow:
```
python3 -I -B "$button_shadow" review --asset "$candidate"
python3 -I -B "$button_shadow" shadow --asset "$candidate" --approved-shadow
```
Actual success: EMPLOYEE_SALES_BUTTON_SHADOW_OK_PUBLIC_UNCHANGED_NO_CADDY_DB_OR_SESSION_CHANGES. Public rollout requires separate exact source overlay and approval; no live changes or provider in this PR. User can meanwhile use current direct /sales.
