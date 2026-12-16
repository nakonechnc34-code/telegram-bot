# Native Android release hint server contract

Default OFF, no auto migration. The existing native session and protected
update flags/audience still apply. The extra
`WOKKER_NATIVE_ANDROID_UPDATE_PUSH_ENABLED=1` flag plus an explicit
`WOKKER_NATIVE_ANDROID_UPDATE_PUSH_LOGINS` pilot list are required. No fallback
to all staff. Public clients must not receive otherwise private APKs.
`POST /api/wokker/native/v1/updates/push` accepts only an opted-in client's
FCM token and currently installed integer version. `DELETE` opts out. Client
clears its local consent regardless of server status and revalidates the
manifest before displaying a hint or entering the updater. POST/DELETE use
only the existing authenticated native bearer, never browser credentials.
The provider token is stored in the dedicated registration table, never
returned or logged. The receipt contains only its SHA-256 digest and highest
claimed version. Logout, native session rotation and revocation delete the
dependent token through the foreign key. Expiry is tied to actual bearer
issuance; expired rows are ineligible even before pruning.

The SQL in `docs/sql/wokker-native-push-pilot.sql` needs review and explicit
approval before running; no live schema has changed. This draft intentionally
provides no scheduler, automated publisher or FCM network sender. The
synthetic sender uses only the configured protected APK pin and dedup claim;
the dispatch callback must reapply pilot login and currently active staff
eligibility externally. A real sender must recheck live consent immediately
before sending, use data-only hints with a short TTL, handle invalid tokens,
and send no URL, credential or employee details. Run `prune_expired` from a
reviewed housekeeping job when enabling real push. Keep provider tokens and
digests out of logs/exports and purge the pilot tables after a discontinued
trial. Use the existing separately owner-approved deployment/signing path.
