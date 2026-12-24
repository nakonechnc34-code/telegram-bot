# Vendor: separate queue for new order observations

In live read-only comparison on 24 December, the complete list changed from
75 to 77 unique order observations. All 75 prior rows still matched; the
two new rows were Moscow City, rating 5. This is not a provider feedback ID
or publication-time verification.

New isolated local SQLite queue is **not the existing review source**:
- first complete snapshot is a silent baseline, new today-group observations
  become pending; previous orders, edits, disappearances/reappearances and
  yesterday-group additions never flood the destination;
- queue is persistent on an owner-controlled durable local path; duplicate
  detection uses the existing HMAC of exact restaurant and visible order;
- pending entries invalidated if absent or changed, stale source stops delivery;
- mark attempted before transport; an uncertain result or crash never retries;
- render clearly as an observed order rating (not guaranteed unique feedback);
  includes confirmed order number and no guest identities or invented text.

No deployment, source login, production credentials or network calls are
implemented here. The next integration requires a trusted WOKKER server
adapter using the existing verified owner-bound topic, distinct source
authorization and an appropriate durable volume or restricted DB migration.
Only a caller revalidating the current permitted binding may supply
authorize/deliver callbacks. Until provider authorization and approved
release, production delivery remains OFF. The actual verified source path
for Yandex Maps is separate.

The existing reader now optionally prepares this durable queue using all
three explicit arguments `--outbox-dir`, `--display-names`, and
`--binding-revision`; it still never sends. On Windows place it in a directory
accessible only to the authorized operator. The HMAC key is created locally
and never exported. On Unix the directory and key must be owner-only.
