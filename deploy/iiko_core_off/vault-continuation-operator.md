# Existing-grant vault continuation operator — OFF

**No auto-scheduler, reset, grant creation, DDL, production switch, reporting,
or publication.** This is a separate candidate after optional #993 credential
storage, never a continuation of an unclassified/limited/uncertain attempt.
It refuses any initial state other than the exact earlier independently
pinned one completed AUTH, no TREE, one active unheld account, original grant,
all four method cooldowns elapsed. The prior immutable attempt and full
initial canonical ledger hashes are computed by read-only PostgreSQL queries,
checked against the old independent diagnostic and rechecked by #992 on
every gate transaction; previous attempt is never reused. Two fresh permit
IDs maximum. New AUTH token only, TREE only if returned token is valid.
No reports or financial data.

## Exact isolated sources, private inputs

Use the verified installed #980 Docker26.1.5 / Compose2.26.1-4 OFF stack.
Keep the original #984 refresh config, immutable old bridge source and
independently pinned actual previous #985 proof and #988 diagnosis. Do not
replace old proof or edit grants. The old manifest is historical identity,
not a new authorization. The mounted vault is the #993 UUID and original
storage consent receipt; no root reads the credential bundle.

Stage **only** the five exact hash-checked files in a new root-owned
0755/0555 directory (`SOURCE_PINS` enumerates hashes): original #993 vault
operator, #988 diagnostic, #990 phases, #992 continuation fixture module, new
`vault_continuation_client.py`. Root-owned files 0444/0644 only. Pin the
separate `vault_continuation_operator.py` from the exact candidate commit.
No other file in the import directory. No Github token on server.

Before actual owner confirmation, verify these non-secret inputs privately:
```sh
python3 -I -B "$operator" --check-host "$refresh" "$cfg" "$cfgsha" "$sources" \
  "$actual_previous_proof" "$actual_previous_arm_sha" "$actual_previous_fp_sha" \
  "$previous_diagnostic" "$previous_diagnostic_sha" "$luks_uuid_without_hyphens"
```
Expect `CONTINUATION_HOST_EXACT_OFF_VAULT_PRIOR_PROOF_MATCHED_NO_PROVIDER_NO_DATABASE`.
This mode does not start the ledger, read the vault bundle or call provider.

Separately obtain actual current owner confirmation of the single point, same
existing key/app scope and exactly two NEW metadata requests with unknown
remaining rate capacity, no retries or publication. Independently reverify
all known old callers fenced, in-flight bound and authorized fence expiry,
official iiko origin/docs/quota policy. Use actual timestamps and proof pins
from those reviews; no fabricated refresh. Only after explicit scope approval:
```sh
python3 -I -B "$operator" --execute "$refresh" "$cfg" "$cfgsha" "$sources" \
  "$actual_previous_proof" "$actual_previous_arm_sha" "$actual_previous_fp_sha" \
  "$previous_diagnostic" "$previous_diagnostic_sha" "$luks_uuid_without_hyphens" \
  "$fresh_cutover_utc" "$cutover_receipt_sha" "$fresh_official_docs_utc" "$docs_receipt_sha" \
  FRESH_INDEPENDENT_FENCE_AND_OFFICIAL_POLICY_REVIEWED
```
Owner must personally type **ALLOW TWO FRESH IIKO CALLS** in native trusted TTY;
no repeated credential input, no clipboard scraping/observations/screenshots.
This records actual fresh consent to use the previously and separately
provisioned credential file once. Actual local card/packaged CA/DNS and
dedicated private gate refreshed after consent. No external provider request
until all proofs and exact original account/cooldown are verified and the
private collector preflight has checked both HMACs using the exact read-only
UID10011 credential bind. Fresh evidence TTL is at most 5 minutes, with a
minimum 75s remaining before relay opens.

The collector has network none, 1 CPU/512MiB/64 PID/core0, read-only rootfs and
credential file, no Docker socket or protected business database. Only the
original ciphertext relay to the official pinned hostname/IP:443, max two
streams, after preflight. Original TLS/CA/SNI and parser unchanged. Safe fixed
phase labels (#990) only; failures hold and never retry. No raw UUID,
credential, binding, token, body or correlation ID printed. Staged one-point
identity remains protected tmpfs, NOT publication. After success an independent
root read-only PG query verifies exactly three attempts, identical prior hash,
two new complete rows, no active lease/hold, and exact final canonical snapshot
hash. Dedicated container stopped without touching encrypted volume or prior
proof. HOLD preserves every attempt and all evidence; no blind retry.

Target synthetic tests exercise actual PG17 and closed native TLS Unix relay,
both original HMACs, stored-use scope, immutable old and two new rows, final
root read-only hash, HTTP400/no TREE, mismatch/cooldown/replay holds. Synthetic
materializer exercises actual native #992 loader and read-only file bind.
This is not a physical actual AdminVPS run or provider acceptance proof.
