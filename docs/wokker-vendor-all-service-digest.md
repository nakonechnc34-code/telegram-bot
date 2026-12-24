# Vendor all-services aggregate V2 (OFF, separate candidate)

Latest owner scope: Vendor "Все сервисы" = Яндекс Еда and Деливери,
one union count. Maps reviews/ratings remain independent. Existing legacy
Eda-only counts cannot be re-labelled or summed into a union. New private
`daily_snapshot_all` and `daily_counts_all` tables preserve V1 untouched.
Exact server validation uses `service=vendor_all`, scope version integer 2,
visible literal filter "Все сервисы" and exact options ["Еда","Деливери"].
No raw review IDs, no duplicate per-service totals, no source hidden URL
codes. Both owner admin import and scoped collector #577 use mode gate;
V2 only when `WOKKER_VENDOR_ALL_SERVICE_DIGEST=1`, V1 only otherwise.
Scheduler read uses exact selected scope and never falls back to V1 rows
when union is enabled. Rendering title states actual source.

Verified one real ordinary owner UI observation: selecting all 15,
single day 23–23 December, all ratings/comments/statuses gave total
62 for union vs 48 for Eda-only; normal browser refresh retained filters
and total 62. These are visible UI totals, not verified historical guest
publication dates. The visible group "Сегодня" despite selected 23rd/current
24th indicates date semantics need independent reconciliation. Do NOT
write this actual observation into production or label it a proven complete
source publication day. No per-point/date completion or recurring polling
proved. Official docs describe latest 200 comments, not all ratings:
do not assert the complete all-ratings aggregate until UI semantics and
provider permission specifically confirm it.

V2 local normalization: exact single restaurant visible filter, complete
selected past publication date and actual date-group reconciliation,
all comments/statuses, exact union filter and service options, record
independent initial all-ratings total; cumulative visible rating
selections 5, 4+5, 3+4+5, 2+3+4+5, 1+2+3+4+5, then reset all and verify
same independently counted total. Validate monotonic counts, integer,
no cap >=200, complete point/day coverage, Moscow dates and freshness.
The V2 server independently rejects any point/day total at or above 200,
even if bypassing the local adapter with otherwise consistent count evidence.
The same read-side guard suppresses previously stored capped rows. The total
across distinct points/days may exceed 200 within the existing request bound.
Differences produce per-rating counts; do not sum overlapping filtered
totals. If source data changes between passes, mismatch fails closed;
matching totals alone do not prove stable individual data. Actual
permission, semantics and full coverage still required. No network
client or browser automation is implemented. No storage of guest details.
No individual Vendor alerts: order number alone is not feedback ID.
At all-services UI no textual per-row service label observed; don't
interpret icon or order number. A future alert identity must use
genuine review ID and exact confirmed separately labelled/filter-bound
service namespace. Current #577 evidence gate remains OFF.

## Manual isolated setup only

Apply `docs/sql/wokker-vendor-all-service-digest.sql` on isolated private
Yandex database with same least-privilege storage owner/role/RLS.
Existing dedicated connection exact allowlist from parallel candidate
must explicitly add these two relations with narrow rights before
integration. No grants, no auto migrations and no shared DB fallback.
Keep V2 flag OFF until exact CI, verified provider rights and complete
date coverage, owner-approved private storage and actual comparison.
Reissue scoped digest credential after mode change; no automatic role
expansion. Retain V1 data, rollback flag restores previous V1 semantics
without migration or re-labeling. No deployment, actual source collection
or sends performed by this candidate.

Official source: https://yandex.com/support/eda-vendor-ru/ru/rating/rating-up
