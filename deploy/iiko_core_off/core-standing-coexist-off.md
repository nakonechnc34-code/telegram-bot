# Exact native portal coexistence, OFF
Use #1053 to prepare the fresh source scope **while Docker has no containers**. Then independently create (can be stopped) the exact separately approved native portal container on the same host, image by digest only. It must have no network (Unix socket entry only), no privileged/capabilities/devices, read-only rootfs and non-root UID, no provider env or Docker/credential/core/ledger/relay mounts. Existing app DB socket or exact portal-specific source may be reviewed separately. Do not mount the protected root, /root or broad host directory. The old no-container mode still works with no proof.
 
Root inspect only, no provider/DB:
```
python3 -I -B core_standing_coexist.py --snapshot VAULT WORK CONTAINER_ID IMAGE_SHA /CONTAINER_NAME
```
Check the actual approved native portal image/ID and exact mount sources/destinations/RW against the independent portal launch manifest; returned two pins are the stable full config and exact mount list digest, not a substitute for review. Then root-only:
```
python3 -I -B core_standing_coexist.py --materialize /dev/shm/PORTAL_PROOF.json FRESH_SCOPE_SHA OWNER_SHA CURRENT_UTC OWNER_EXPIRY_UTC VAULT WORK CONTAINER_ID IMAGE_SHA /CONTAINER_NAME INSPECT_SHA MOUNTS_SHA
```
Up to four exact independently reviewed portal containers may be pinned by repeating the final five arguments. Fresh checked_at within ten minutes; owner expiry equal to standing collector expiry. This record never carries env values. It cannot grant an unapproved portal image, external provider access, or later container replacement.

#1069 host command appends optional PORTAL_PROOF_FILE PORTAL_PROOF_SHA after CODE_DIR, now 11 pinned code files. --check and --execute retain same semantics. Every prior installed/ledger identity/PG/mount/versions check is preserved, replacing only global empty-set requirement with exact checked native-portal ID set. At prelaunch and throughout collector lifetime, root checks current Docker set and portal immutable config, mount digest, no-provider isolation every second plus Docker inspection latency. A previously unknown or changed container stops the collector/relay, preserves/reholds exact gate then stops the isolated ledger; never remove a portal or unexpected container. This cannot prove absence of remote/host actions between polls; old callers must remain fenced, and residual is explicitly accepted. A root or power crash retains durable intent; no automatic restart. This is not permission to start any other containers or broaden the portal permissions. To add or replace a portal container, end the standing run and independently review a new scope. No automatic external submissions/source publication.
