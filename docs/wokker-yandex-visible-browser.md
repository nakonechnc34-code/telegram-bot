# Runnable visible browser proof driver (not unattended integration)

This candidate is an executable operator-assisted Playwright package and
rendered HTML E2E test, independent of the combined Yandex release. No
provider login or data collection, deployments, SQL, Telegram or source
setting changes are performed by its CI. Tests intercept synthetic pages
and abort all unmatched network. Fixture-only DOM container semantics are
not presented as actual production selectors.

## Run locally (owner-controlled, only with permission)

In the approved local environment and checked-out candidate:

    python -m venv .venv-browser-proof
    # activate the environment using your OS's ordinary shell procedure
    python -m pip install playwright
    python -m playwright install chromium

For an explicit one-shot Vendor proof:

    python -m scripts.yandex_ui_preflight --source vendor --expected-points 15 --permit-rendered-read

For one explicit Maps proof on a verified card ID:

    python -m scripts.yandex_ui_preflight --source maps --card <verified_card_id> --permit-rendered-read

Optional `--reload-once` asks the operator separately before one ordinary
reload. No unattended loop. `AUTO_ENABLED=False`; target future cadence
is 5 minutes contingent on provider permission, exact source conditions,
scope, stable review IDs and limits. Do not schedule this script.

The driver opens a temporary independent **headed** Chromium profile.
Owner signs in manually to ordinary provider UI, never enters account
password into script. Do not point the driver at your existing personal
browser profile; no profile copying, CDP attachment, storageState export,
cookie extraction, password storage, stealth or challenge bypass. Browser
context closes and temporary profile is removed. Future approved recurring
source access would need owner-managed dedicated persistent normal browser
profile with OS-only ACL, non-exported session and explicit reauth; not
implemented or demonstrated by this temporary proof mode. CAPTCHA or
activity/account restriction: stop, do not bypass; don't silently enable
browser notifications. No automatic external submission or Telegram.

Vendor: actual observed UI labels only, after owner manually selects
"Отзывы → На рестораны", exact all restaurants count 15/15,
"Все сервисы", "Все оценки", "Все комментарии", "Все статусы",
period dropdown. Read exact visible free "Всего N отзывов на рестораны"
and selected count. No raw guest fields or order page opened. If exact
selection count is not simultaneously visible, stop incomplete rather
than infer a point set. No provider DOM accessibility evidence was
available from the previously authorized native Windows browser, so
production card container selectors, complete traversal, date group
interpretation and stable feedback identity are unverified. Actual
preflight returns only visible proof summary, not ingestion JSON.
Provider docs describe latest 200 comments; cap >=200 rejects.
Ordinary owner UI refresh in a prior native proof retained union count
62 twice; no genuine new review or stable review ID. **Do not assume
automation works or publication-day completeness** from this evidence.
For actual union counts, see separate V2 contract and SQL candidate.

Maps: owner manually opens ordinary Share popup of a naturally visible
review in exact verified public card. Driver reads only visible
"Telegram" link href, never clicks/navigates it; accepts exact observed
public individual-review link shape (or explicit t.me share wrapper),
uses existing #577 parser and HMAC in memory. HMAC key entered via hidden
local prompt, not account password/token. If source provider renders a
different accessible Share link/URL/card path, fail closed until verified.
One review proof is not full all-15 source coverage. No source raw
IDs/URLs or guest identity retained/output. Date and rating not claimed
by actual preflight; synthetic fixtures exercise exact date/rating and
independent per-card count only.

## Synthetic E2E / real prerequisites

`tests/test_yandex_ui_browser.py` opens local synthetic rendered HTML for
15 restaurant scopes and 15 Maps cards, validates visible exact scope,
count/pagination/cap, service-specific visible order association hash
(Eda+Deliv) without promoting it to feedback ID, duplicate/cross-card
rejection and Maps Share parser. The actual one-shot preflight functions
are also exercised through intercepted synthetic HTML at ordinary
provider page URLs; every non-fixture network request is aborted.
No live source credentials or provider requests are used. Synthetic
DOM selectors never automatically transfer to production.

Once owner authorizes real permitted recurring access, verify exact
production DOM roles/labels and all-card/point identities without inspecting
hidden data. Confirm actual stable review IDs, source date semantics,
page-end/coverage and cap behavior with two complete snapshots, without
producing fake guest review or releasing a genuine alert. Integrate with
existing #577 scoped ingestion, #579 durable health/re-arm and #581
all-service aggregate only after combined exact CI and verified DB
least privilege. No unsupported promise that 5-minute guest-to-message
delivery is possible. Vendor order number != review ID; separate service
filter passes only for proof, not review alerts. Error sends require
verified private Admin topic, owner opt-in and separate authorization;
no actual bot connection here.
