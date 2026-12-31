# OFF sealed candidate, no key rotation or activation

Requires existing exact #996/#997/#999/#1000 evidence, provider AUTH401 third
attempt, previously verified native Windows HMAC mismatch for owner-authoritative
current company API key, exact approved existing alternate App ID, and independently
reviewed owner scope/consent receipt SHA. No live DB or iiko call is made.

Use root pinned sources, encrypted volume already mounted, no swap, private
network namespace. The actual archive index digests must match independently
observed receipts, not derived solely from untrusted current files.

```sh
unshare --net -- env -i PATH=/usr/bin:/bin LC_ALL=C python3 -I -B "$transfer" --prepare \
 "$verified_997" "$verified_993" "$vault" "$luks" "$post400_index_sha" \
 "$authority_index_sha" "$request_index_sha" "$prior_nonce" "$prior_proof" \
 "$verified_existing_app_id" "$owner_scope_review_sha"
```

Prepare verifies all exact old vault HMAC/receipts and two prior AUTH complete and one third AUTH uncertain
attempt hashes/snapshot, no TREE, existing held and reserved state, same old account, and the original
key mismatch. It generates one RSA4096 private key mode0400 under root-only
tmpfs, expiry 30 minutes. Public output only session path, manifest hash,
recipient modulus/key ID/transfer nonce, expiry. On Windows PS5.1 use the pinned
`owner-sealed-transfer-win.ps1` source, no secret parameters. Supply public
parameters `-TransferNonce -KeyId -PublicModulus -PriorNonce -PriorProof
-AppId -ExpiresUtc`. The current API key is pasted in hidden native Windows
field and must reproduce the prior independent proof before the hidden
current Client Secret field. No App ID retyping; pass the exact independently
verified preexisting App ID. Printable ASCII legacy .strip, 32-character API
key and 1..256 Client Secret bounds. Standard RSACng RSA4096 OAEP-SHA256 with
MGF1-SHA256; no plaintext is transported. User explicitly approves transfer of
only the one-time sealed packet through their trusted private chat.

Windows prints only `SEALED_PACKET <sha256> <base64>`. Operator never sees
the user's plaintext or captures the credential input. The public key ID
pins the exact modulus and exponent; packet binds recipient, fresh nonce,
approved App ID, and previously challenge-proven company key.
 
```sh
unshare --net -- env -i PATH=/usr/bin:/bin LC_ALL=C python3 -I -B "$transfer" --stage "$session" "$manifest_sha"
```

Operator enters only the checksum and ciphertext, separated by one space
(without SEALED_PACKET), at hidden native prompt. Checksum detects transcription
failure before consuming session. Once checksum valid, session is consumed
before sole decrypt; private recipient removed in finally. No retry on
decrypt failure. On an expired/abandoned session, operator must remove the
root-only tmpfs recipient key, never extend expiry. Root can read mounted
encrypted volume and process memory; zero swap/core, native SecureString and
BSTR/byte clearing on Windows reduce residual risk but managed/OS memory
cannot be guaranteed erased. Never reuse a packet or challenge.

Stage rechecks every exact prior receipt/ledger digest and key proof, decrypts
into memory, verifies existing app identity, creates an atomic separate UID10011
0400 candidate credentials file on the same LUKS2 volume. Receipt records
old/new company and credential fingerprints, exact original and alternative
storage, all three attempt hashes including the uncertain third, existing held/reserved state, same existing logical account/revision and
authoritative current company key mismatch, old cooldowns, no grants or new
account, no DB/provider. Original credential files and immutable evidence are
not modified. A candidate is NOT a valid runtime credential source or grant.
Separate explicit audited same-account correction is necessary; no cooldown or
quota reset, no new account, no bypass of held provider failure.
