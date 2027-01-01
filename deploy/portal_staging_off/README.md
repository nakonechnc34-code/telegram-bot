# Central portal full-source staging, OFF only

This is a build-only companion, **not an authorization to run the application**. Exact #1009 application source includes the original complete app.py router, native owner split (#1004) and existing role logic; #1005/#1009 read-only/NOLOGIN operator SQL remains separate. #932 is a selected private HTTPS ingress rehearsal and #938 an actual-app fixture mount proof; neither is a full production ingress. No automatic mount of their fixture reader, no separate Sales login, no change to the original app.py or live permissions. The old independent module endpoints can still exist in the source registration inventory; this image cannot open any listener. Full legacy/native route authorization at an actual new ingress remains a separate release gate.

## Offline source installation
In a detached checkout of the exact reviewed recipe commit, acquire the five pinned source objects separately through the already authorized source-delivery workflow. **The following script never fetches Git, packages or images.** No real credentials or host mount parameters. Use a new root-owned 0700 destination and absent child directories. From the exact checkout:
```sh
rev=$(git rev-parse HEAD)
python3 -I -B deploy/portal_staging_off/stage.py --stage-source "$rev" /root/private-stage/portal-source
# Verify the externally captured receipt SHA from the preceding marker:
python3 -I -B deploy/portal_staging_off/stage.py --check-source "$rev" /root/private-stage/portal-source "$source_receipt_sha"
```
Only exact tracked application Python/static/font/public-CA files are copied; no .env, uploads, credentials, database migration SQL, tests or Git history in the image. Stage SQL remains in the pinned separate source checkout. Source receipt binds every file, application revision, recipe and prior exact source pins. Never label this as a running or verified full production app.

## Offline image build (HOLD if reviewed local wheelhouse unavailable)
Existing exact base tag `wokker-source-base/python:central-v1` is validated against #963 official immutable amd64 config ID before/after build. Never pull it here. The exact full-package *versions* are from the prior #1009 Python CI install; unlike the small #963 wheel subset, the full image requires all 42 wheels. The exact full wheel hashes have **not** been independently acquired by this draft. Do not generate a manifest from whatever files happen to exist or treat version pins as file digests. A separately reviewed, approved, root-owned private wheel manifest and exact wheelhouse are required, no network retrieval in this operator. Manifest shape:
```json
{"format":"reviewed-offline-cp311-linux-x86_64-wheels-v1","source_commit":"4aa7e94b119d3fe9bdafcd80822838a56b9d48f3","independent_wheel_review_sha256":"<independent review digest>","wheels":[{"name":"<normalized package name>","version":"<exact source version>","filename":"<exact wheel>","sha256":"<official independently verified digest>","size":1}]}
```
All exact entries in versions.json are required, including transitive dependencies; no extra wheels, symlinks, source distributions, old lock substitutions or unverified hashes. Fixture tests use non-wheel bytes only to prove rejection paths, not package functionality.
```sh
python3 -I -B deploy/portal_staging_off/stage.py --check-build-inputs "$rev" /root/private-stage/portal-source "$source_receipt_sha" "$wheelhouse" "$wheel_review" "$wheel_review_sha"
python3 -I -B deploy/portal_staging_off/stage.py --build-only "$rev" /root/private-stage/portal-source "$source_receipt_sha" "$wheelhouse" "$wheel_review" "$wheel_review_sha" /root/private-stage/build-portal
```
Exact Debian Docker 26.1.5+dfsg1 / Compose 2.26.1-4 guard, classic local build `--network none --pull=false`, no apt/npm/browser bootstrap, pip --no-index --require-hashes --no-deps + pip check, separate OFF image config ID and Compose config verification, no published port, no mounts, rootless read-only network-none profile, no restart. **Never invoke compose up or docker run on physical VPS for this phase.** The image default guard exits immediately; no app imports or startup. Build only public package install RUN steps. No existing image overwrite, no service changes, no DB/provider access. A failed stage retains its evidence, do not erase or blindly retry.

## What remains
Independently reviewed full wheelhouse/hash manifest (actual build-only image unverified until supplied), physical image build receipt, full actual ingress and mandatory app-scoped role checks, native owner exact protected PG authority/policy/role/HBA/UID/session mount after separate consent; production TLS and reverse-proxy Host/Origin/cookie limits; actual role matrix / non-owner access and all module read/write contracts; owner login only privately later; DNS, external user traffic, iiko/other providers and worker startup OFF. Browser/node optional workers are not installed/qualified by this portal-only build. No migrations or application startup allowed. Actual source route inventory check blocks sockets/DB/subprocess at import without running startup, and uses an explicitly synthetic configuration only. Two older mock tests use an actual empty aiohttp Application because a MagicMock app's .get falsely opts into the explicit native pilot. No production authorization change.

CI is source/staging/negative fixture only plus common test suite. No physical VPS or actual credentials/business data, no deploy, no main merge.
