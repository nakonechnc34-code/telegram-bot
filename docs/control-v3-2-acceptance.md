# WOKKER CONTROL 3.2 — acceptance contract

Separate desktop administration and mobile execution. Existing production data, template versions, roles, restaurant scopes and guest anonymity must survive. No changes to Attendance, Sales, Academy or production deployment without approval.

## Desktop
Overview, restaurant cards, template builder, schedules, HACCP configuration, analytics, assignments, reports, correction review, role settings. No audit execution controls. Russian UI. Graphite navigation, light surface, WOKKER red actions, semantic status colors. Use the approved 3.2 HTML prototype as visual reference before implementation is accepted.

## Mobile
Exactly four navigation destinations: Проверки, Назначить (only with assignment permission), Отчёты, Исправления. No template editing, settings, analytics, schedule editing, or administrative menus. Audit is a drill-down from Проверки, not a fifth navigation destination. Guest sees only own assignments and own completed reports; no assignment/administration access. Correction evidence submission only for assigned users. Correction review stays desktop.

Do not confuse viewport hiding with authorization. Future mobile-specific sessions must have server-side endpoint/action allowlists and current role checks; changing screen width or spoofing a user agent cannot grant permission. Desktop and mobile clients share canonical data, not duplicate databases.

## Stage 1
Read-only assignment catalog returns scoped restaurants and executable latest template summaries without editable definitions. Existing unsupported templates remain stored and are not offered for new assignment until their answer types are implemented. The catalog is not a replacement for the existing template editor. Existing clients remain compatible.

## Remaining acceptance gates
- Implement server-supported answer types, comment evidence, validation, version compatibility and scoring before exposing new types.
- Persist per-check drafts, restore on re-entry, handle conflicts and retries, complete exactly once; camera uploads and safe error messages.
- Completed report with immutable version, answers, scores, evidence and guest privacy.
- Assignment and correction flows with server permissions and explicit status; reject mobile admin actions.
- Installable mobile PWA, safe cache/offline strategy with no sensitive data in shared caches, physical iPhone/Android tests.
- Browser tests at desktop and mobile widths covering builder -> assign -> audit -> report -> correction -> review against isolated PostgreSQL, including guest and unauthorized accounts.
- Visual comparison with the approved 3.2 reference at matched viewports. No merge or deploy before user approval.
