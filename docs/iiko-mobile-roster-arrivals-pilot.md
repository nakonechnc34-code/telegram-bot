# WOKKER mobile team roster: iiko attendance pilot

This is an offline projection, not a connected source. It does not change any route,
mobile UI, salary, timesheet, roles, data or scheduled jobs. No endpoint is enabled.
The existing team roster displays only the latest published shifts. A later
authorized integration can overlay evidence for **today in Moscow time** and place a
mapped employee with a confirmed arrival and no published planned shift below
the normal shifts as **«Вне графика»**. Keep the published plan intact. A published
empty plan is distinct from an unavailable plan.

## Before the first production read

1. Confirm with the authorized tenant administrator a **dedicated read-only
   attendance grant**, one pilot restaurant, one approved employee and today's
   bounded Moscow date. Do not reuse the Sales credential or send secrets in chat.
2. Securely confirm the exact mappings for iiko organization UUID ↔ active WOKKER
   restaurant key and iiko employee UUID ↔ employee's WOKKER ID and restaurant.
   Confirm that employee is visible through the same active supervisor grant as
   roster, and that the configured iiko attendance type really means presence.
   Do not match by display names, infer across restaurants, or include break,
   absence, office, dismissed or Control guest records.
3. Compare a bounded, single-employee read with the approved record visible in
   iikoChain's attendance journal. Establish whether today's **open** attendance is
   visible in this tenant's Cloud list before building or enabling live display.
   The [official iiko attendance guide](https://api.iiko.help/docs/guides/employee-lifecycle/)
   documents the read-only POST `/api/employees/v1/attendance/list`: supply one
   `organizationId`, one UUID in `employeeIds`, approved `attendanceTypeIds`,
   offset-aware `startAt`/`endAt`, bounded pagination. Omit `isClosed` to allow
   both open and closed entries and omit `shouldIncludePaymentDetails`. Read only
   the stable IDs, presence type and interval; discard source names, comments,
   payout and every other field. Do not call write endpoints or terminal shift APIs.
4. Only after the pilot confirms authority, introduce a separate read-only
   transport and default-OFF flag. Fail soft: leave the published roster usable
   while the source is down, partial, older than five minutes or ambiguous.
   Independently recheck active session, role, restaurant grants and current
   employee eligibility before presenting scoped names, especially after remote
   reads. Never hold roster database locks over the network. Restrict retries,
   timeouts, pages and records, and avoid logging personnel identifiers or payloads.
   Do not launch a new worker or keep an attendance store without separate review.

## Presentation contract

Positive-only: «Пришёл в 08:42» from the documented official work-arrival record,
never from a terminal session, clock on the phone or missing rows. Nothing is marked
«не пришёл» by absence of evidence. No `endAt`-based checkout label: an interval end
can be administrative. Same-day-only starts; overnight attribution requires its own
policy. The fixture returns no arrivals for a day with no authoritative published
plan, and never calculates shift hours/pay. No BioSmart, fingerprints or other
biometric inputs.
