# Portal full dependency wheelhouse OFF
This companion removes only the #1017 wheel-byte staging blocker. No application, provider, database, Docker container or live worker is started. Explicitly approve normal public software dependency retrieval before executing `--materialize`; it performs bounded HTTPS GET calls to the official package host only. No account, registry token, proxy credentials, provider credentials or .env.

42 exact name/version package pins come from #1009 exact Python CI installation. Seventeen existing exact official URL/SHA/size records come from #963 source manifest `f4696942071ce9f24d0c84f086fe066fb341f8c9:tests/central_entry_source26/wheels.json`, SHA256 `9e5b6cfc9d8cae6a72b945130f8b1ea64637f4221f8b128ed5911fe3d82f399f`. The remaining 25 exact release JSON documents on official https://pypi.org/pypi/<name>/<version>/json were independently reviewed at 2027-01-01 00:22 UTC. Selection supports CPython 3.11 x86_64 manylinux up to glibc 2.28 baseline or universal wheels; no source archive and no floating version. All 42 hash/size pins are exact. One pycparser URL is resolved against its official version metadata and the pre-reviewed exact filename/size/SHA256, not inferred or allowed to change. Actual CI verifies the bytes before installing only in a disposable network-none CP311 virtual environment; the owner host operator never installs.

Public catalog SHA256 `bb8a31b68576335d14e2b70000807a9db24e29e3d00d08f707bc40315f918f83`.
Deterministic #1017-compatible review SHA256 `506349b60b5308991bd68464bae0f05d969ad084239c9400817f287ae5e9bbd5`. The actual CI marker must match this independent pin. Total **35,375,693 bytes**; the 25 missing wheel bytes total **23,469,949 bytes** when exact prior seventeen files are present. Reuse matching root-owned local wheel files, never silently repair a wrong cached file or change its version. The extra old attrs wheel is not selected.

## Operator stage only (new private destination)
After exact reviewed code delivery, verify the fetch.py raw SHA and catalog SHA against the reviewed final PR head. Use a root700 parent and an absent destination; no real user data. If a previously verified #963 wheelhouse is present, pass its absolute path as the third parameter. A literal `-` means download all 42 only if no prior wheel cache is available and authorized. No retries, redirects, alternate hosts, or install; corrupted input HOLD (partial private directory is retained, no review receipt).
```sh
python3 -I -B /root/private-tools/fetch.py --materialize /root/private-tools/catalog.json bb8a31b68576335d14e2b70000807a9db24e29e3d00d08f707bc40315f918f83 "$prior_wheelhouse" /root/private-stage/portal-wheels
python3 -I -B /root/private-tools/fetch.py --check /root/private-tools/catalog.json bb8a31b68576335d14e2b70000807a9db24e29e3d00d08f707bc40315f918f83 /root/private-stage/portal-wheels
```
Expected `PORTAL_WHEELHOUSE_42_OFF_REVIEW_READY` and exact deterministic review SHA above, counts reused/downloaded. `--check` alone is offline and reads only this package staging directory.

Next use the unchanged exact #1017 detached recipe and deterministic source receipt with `--check-build-inputs`:
```sh
python3 -I -B deploy/portal_staging_off/stage.py --check-build-inputs "$recipe_rev" "$source_dir" "$source_receipt_sha" /root/private-stage/portal-wheels/wheelhouse /root/private-stage/portal-wheels/review.json 506349b60b5308991bd68464bae0f05d969ad084239c9400817f287ae5e9bbd5
```
Only the separately reviewed #1017 `--build-only` command can then construct the inert local image under exact Debian Docker/Compose guards, no container/portal start. A successful package staging/CI test is NOT a physical image install, native owner login, production dependency release, ingress, data migration, or full application activation. Keep all those OFF; exact image build receipt, dependency audit and authorization gates remain separate.
