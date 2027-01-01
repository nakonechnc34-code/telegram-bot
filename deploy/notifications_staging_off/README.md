# Full notifications source overlay — OFF build only

Uses the physically attested #1017 exact portal image (app #1009, 42 reviewed #1020 wheels) with exactly eight actual #940 runtime source files. The unchanged vendor intake and all its application dependencies already exist inside the parent image. No old Bleach-based #940 security module is copied. The separate browser/source reader (#751/#875), OS-managed browser dependencies, application-specific authority/transport permissions, and stoplist live worker remain **HOLD**. This image includes full application source and is not an approval to use the app route, run workers, access databases or send/replay anything. Never override guard, network, or flags.

Use the reviewed exact checkout or a private folder preserving this package's paths and files. Verify code commit identity independently before running. The receipt belongs to the existing portal build and is only read locally; never send it elsewhere. Pass the previously recorded independent receipt SHA256, not a new untrusted hash.

```sh
python3 -I -B deploy/notifications_staging_off/stage.py --check-overlay
python3 -I -B deploy/notifications_staging_off/stage.py --build-only /absolute/private/portal/build-receipt.json RECEIPT_SHA256 /absolute/private/new-notifications-build
```

This operator verifies the exact #1017 local config ID and image labels from the receipt, eight Git blobs, unchanged container inventory, final guard/flags/user and parent ID. Classic Docker build --network none --pull=false; no project container start, no pip or package download in build, no DB/provider access. A new tag only; existing tag refuses; retain failed evidence. No compose up, docker run, remote services, provider traffic, credential read, SQL apply or production changes. No app entrypoint launch.

CI exercises the exact overlay expanded into disposable #1009 source with #1020 exact wheel catalog and blocked networking. No provider/DB interactions. Prior #940 synthetic PG17 proof remains distinct, so a dedicated actual mixed-build PostgreSQL role/epoch/receipt/freshness proof is still required. This is build-only staging, not operational readiness. The pre-existing Pillow audit risk is not fixed or waived by this package.

Future resource ceilings only, not current host changes: alerts 0.15 CPU/192MiB, ratings 0.25/256, stoplists 0.2/256, intake 0.25/256; independent browser reader 0.6/768. Separate future containers, private no published ports, default OFF, no old replay. Current VPS capacity must be measured and scheduled sequentially; do not activate all ceilings together.
