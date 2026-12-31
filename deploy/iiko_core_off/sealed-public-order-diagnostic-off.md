# OFF fresh sealed candidate: authentic public parameters before input

Previous consumed session is not reusable. Wrong transfer nonce in the
public Windows command can produce a valid RSA ciphertext/checksum but fail
the recipient payload prefix. No original secret is recoverable after the
one-use recipient key is erased. Keep consumed evidence, never reuse.

Use same exact #1010 prepare/stage arguments and offline root gates, but
pin `credential_transfer_diagnostic_off.py`. Prepare verifies all unchanged
prior three evidence and held/reserved state. Actual recipient OpenSSL
self-test: synthetic 32-character API key and 44-character Client Secret,
same OAEP and parser, before public output. No actual user secret present.
 
Additional public output `PUBLIC_ORDER_SHA` authenticates ALL public Windows
parameters together (recipient key ID/modulus, transfer nonce, prior
challenge nonce/proof, exact approved app ID, expiry) under fixed canonical
ASCII ordering. Windows pinned `owner-sealed-transfer-diagnostic-win.ps1`
requires same old parameters plus `-PublicOrderSha '<PUBLIC_ORDER_SHA>'`.
It verifies the whole order before ANY hidden credential prompt. Wrong
transcribed public nonce or other parameter gives fixed HOLD before user
input; correct it against the immutable original public order, not the
secret. Public parameters are non-secret but stay in the private chat.
 
No weakened checks; one valid packet consumes recipient before decrypt,
private key erased, no replay. Only fixed diagnostic phases print:
OAEP decrypt, public payload domain/nonce/key ID/app ID, format, previous
HMAC, corrected identity/fingerprints, atomic publish. No plaintext,
error body, secret field values or exception text. Old actual key and both
credential vaults, three attempt rows and cooldowns remain immutable.
Wrong recipient packet demonstrates precise fixed phase in synthetic test.
 
Target tests: actual Windows PowerShell 5.1 RSACng RSA4096 OAEP256 encryption
with 32+44 synthetic values; wrong public order pin prevents prompting;
Windows synthetic-only ciphertext is decrypted by actual Linux OpenSSL;
actual disposable LUKS2 new candidate and consumed wrong nonce negative.
Test-only cross-OS artifact contains only generated disposable synthetic
key/ciphertext/expected synthetic digest, no owner key or private data,
retention one day. No DB/provider, grant, account reset, activation or
production actions.
