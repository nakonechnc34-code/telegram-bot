# OFF owner API Key compare only
Use only after an authoritative current independent API Key exists in iikoWeb or a
trusted saved record. Re-entering remembered values does not prove provider acceptance.
Original #996 comparison source pinned unchanged; exact original HMAC, mounted
read-only credential/fingerprint/source, UID10011 and network-none environment
guards preserved. One native hidden field; no visible approval box.

Use the exact existing inspected collector image ID, network none, readonly rootfs,
no database, Docker socket or provider relay, UID/GID10011, caps drop ALL,
no new privileges, 1 CPU/512MiB/64 PID/core0, logs none. No scheduler.
Mount only the two verified public scripts and original LUKS2 vault credential file
and exact prior fingerprint file as individual read-only mounts, no credentials in
arguments/environment. Owner direct native TTY, no screen capture during entry.

```sh
docker run --rm -it --pull never --network none --read-only --cap-drop ALL \
 --security-opt no-new-privileges:true --user 10011:10011 --cpus 1 --memory 512m \
 --memory-swap 512m --pids-limit 64 --ulimit core=0:0 --log-driver none \
 --mount "type=bind,src=$verified_compare996,dst=/verified/owner_compare_iiko_identity.py,readonly" \
 --mount "type=bind,src=$verified_ru,dst=/verified/owner_compare_api_key_ru.py,readonly" \
 --mount "type=bind,src=$original_credentials,dst=/vault/credentials.json,readonly" \
 --mount "type=bind,src=$original_fingerprint,dst=/proof/fingerprint.json,readonly" \
 --entrypoint /usr/bin/env "$verified_collector_id" -i PATH=/usr/local/bin:/usr/bin:/bin LC_ALL=C \
 python -I -B /verified/owner_compare_api_key_ru.py --api-key "$original_fingerprint_sha"
```
Only boolean flags and MATCH/MISMATCH are printed. 32 printable ASCII and
legacy short <=8 flags reflect official key lifetime docs; not an entitlement
or provider acceptance. Case-only mismatch distinguishes case changes,
TRIM_CHANGED distinguishes exact legacy strip; no value/length/hash emitted.
No writes, no retry and no key rotation. Any mismatch requires separate
reviewed correction; match does not establish provider authorization.
