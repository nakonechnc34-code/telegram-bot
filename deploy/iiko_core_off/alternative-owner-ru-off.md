# OFF alternate application: native one-field Russian consent

This operator wraps the exact #997 alternative vault source; all original
prechecks, archive/binding/HMAC verification, storage permissions, atomic
write and receipt format remain unchanged. The only change is the native
owner input and rejection of the already stored API Key, app identifiers,
and prior secret. No provider, database, grant or application startup.

If a secret has previously appeared in a visible consent prompt, do not
reuse it. The owner must replace it through the official provider portal,
then submit the new secret only in the following trusted private console.
No screenshots, clipboard history or chat transmission of credentials.

Pin this source and the original #997 source independently. Set the same
verified original #993 source, encrypted mount, LUKS UUID, correct archival
index pin and fresh verified portal receipt/pin as for #997. Invoke:

```sh
unshare --net -- env -i PATH=/usr/bin:/bin LC_ALL=C python3 -I -B "$ru" --check "$alt" "$original" "$mount" "$luks" "$archive_pin" "$portal" "$portal_pin"
```

Only after exact precheck and explicit owner approval, change `--check`
to `--provision`. Transfer control to the owner; do not observe the
console or capture the screen during entry. The full Russian disclosure
appears after native terminal echo is disabled. The owner types only the
new Client Secret and presses Enter (explicit storage consent). Ctrl+C
cancels without any write. Empty input, known app IDs, existing API key,
old Client Secret, stale/tampered proof, non-native terminal, or occupied
vault fail closed. No visible confirmation field. No fallback to stdin.
The same #997 success marker and unchanged receipt are compatible with
subsequent #997 review and #999 authority amendment. These are separately
approved operations; this operator does not run them.

CI uses a disposable actual LUKS2/ext4 filesystem, network namespace,
native PTY, and entirely invented credentials. No actual provider calls.
