# WOKKER Control — unified checklist catalog (approved v3)

Approved reference: WOKKER-Control-единый-список-макет-v3.png (24 December 2026; confirmed 27 December). The existing self-start catalog keeps its data, order, permissions, button handler, and routes. Only its visual styling changes: one white panel, subtle dividers, fully wrapping names, centered action, full-row input target.

Visual checks (test fixtures, not production data): existing real UI route `/mobile/control`, with synthetic API responses. The comparison test temporarily renders the unmodified CSS prefix on the same live catalog before restoring the shipped stylesheet. The two captures use identical fixture/DOM. 320px with 24px root font (150%), 390px normal and 1440px desktop. Includes a deliberately long checklist title; verifies all row text fits, centered action, no horizontal overflow, exactly one existing self-start call when clicking the row title, and the rest of the original audit scenario including session return.

Run from `tests/browser`: `npx playwright test control-mobile-5.spec.js --browser=chromium` and repeat with `--browser=webkit`. Images: `control-visual-review/control-catalog-*-before.png`, `control-catalog-*-after.png` (CI visual review artifacts). No real audit, employee data, database mutation, or production request.
