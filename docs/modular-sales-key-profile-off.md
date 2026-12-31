# OFF · exact restaurant key profile for common kernel and Sales

The original #914 common kernel and #917 separate synthetic consumer,
together with their PG17 plan CHECK, accept only ASCII. That is not
sufficient to assume that an independently verified real directory key
can be used unchanged. This **fixture-only** profile retains the original
ASCII alphabet and adds precomposed Russian Cyrillic letters (including
Ё/ё) explicitly. One Python predicate is used by both calculation
boundaries. SQL uses the same explicit alphabet, 1..100 characters,
and binary "C" collation on every restaurant key in plan/snapshot/publication.

Never transliterate, normalize, case-fold, guess a key from a display
name/code, broaden a user's role, or match confusable characters. A
server-verified authoritative directory key and its exact mapping
digest are still mandatory. A Latin/Cyrillic/case lookalike is a different
key, never an alias. Unsupported letters, combining marks, whitespace,
controls, format characters, punctuation outside the existing separators,
and overlong keys remain HOLD. No real directory key is included here.
The profile is conservative, not a proof that every actual key fits it;
production needs independent directory preflight and approved exact mapping.

Fixture PG17 verifies exact current versus last-good and distinct
confusable keys, negative Python/SQL constraints, unauthorized selections
before DB, wrong mapping, restricted reader and no provider re-entry
during separate Sales processes. The existing #914/#917 ingestion and
reader still default OFF and are explicitly fixture only. No migration
or ALTER of any existing database, live publisher, route or provider
is part of this PR.

#980/#982 use externally pinned #914 input. They **do not** automatically
inherit this adaptation: a separate exact source-pin, schema and
publisher/reader integration review is required, including binary
collation on new provenance key columns. Create a fresh isolated
projection, not a migration on the restored or running database.
This change does not certify iiko, solve the current auth/identity,
rate/cutoff or mobile production-reader blockers, or authorize launch.
