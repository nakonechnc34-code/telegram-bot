# Local build fallback, OFF (distinct from portable #951 artifact)

No Github token or artifact download necessary. Uses exact public source checkout and only pinned nested fixture commits. Builds four local images using the original #951 build and image audit from public pinned base digests; requires operator-authorized outbound registry/PyPI/source access during build and local rootful Debian Docker26.1.5+dfsg1, Compose2.26.1-4, Docker BuildKit/buildx, Python with cryptography/PyYAML/pip-audit. Does not install or update Docker on the actual host. No real data, original DB, credentials, application ingress or provider calls. If dependencies unavailable, HOLD rather than weakening checks.

Source retrieval: fresh separate checkout of the exact accepted PR head, fetch only pinned fixture commits:
```sh
git fetch --no-tags --depth=1 origin "$SHA"
git checkout --detach "$SHA"
git fetch --no-tags --depth=1 origin $(PYTHONPATH=tests/portal_stack python3 -c 'from stage import kit,PINS; print(*kit.SOURCES.values(),*PINS.values())')
python3 -I tests/portable_local26/build_local.py --build-local "$SHA" "$NEW_PRIVATE_BUNDLE"
```
The build prints LOCAL_BUILD_RECEIPT revision SHA256. Record exact local receipt. This is **not the CI transport archive**, no `docker save`, no OCI manifest/descriptor fabrication, no claimed equality with #951 tar/digest. The local receipt pins build script revision, compose profile, actual Docker26 config IDs/labels/platform and full audit/package inventory; dependency resolution can differ, audit rerun required. Original #951 archive verifier remains unchanged.

After connected build, keep local image tags and private release directory. No external runtime dependencies. Use same generated private fixture profile, never mount restored data or existing auth/secret files. Actual closed run under local Engine, no port/network:
```sh
sudo unshare --net -- python3 -I "$NEW_PRIVATE_BUNDLE/local_run.py" --receipt-sha "$LOCAL_RECEIPT_SHA" "$NEW_STATE" install "$SHA"
sudo unshare --net -- python3 -I "$NEW_PRIVATE_BUNDLE/local_run.py" "$NEW_STATE" check
sudo unshare --net -- python3 -I "$NEW_PRIVATE_BUNDLE/local_run.py" "$NEW_STATE" restart-sales
# For another separately checked local build and compatible profile:
# ... local_run.py --receipt-sha "$NEXT_RECEIPT_SHA" "$NEW_STATE" switch-sales "$NEXT_LOCAL_BUNDLE" "$NEXT"
# ... local_run.py "$NEW_STATE" rollback-sales
# Cleanup only this synthetic project:
sudo unshare --net -- python3 -I "$NEW_PRIVATE_BUNDLE/local_run.py" "$NEW_STATE" destroy
```
Only receipt-pinned local IDs, no image loading/registry pull during runtime. Keeps #951 login/parity/health/isolated SQL+network checks and #960 effective init no-pull guard. First launch uses one-time generated synthetic credentials; no real central auth, iiko source or restored database. Fixture publication freshness 10 minutes; expired → HOLD and fresh synthetic state. Temporary Pillow exception not a remediation: check audit output/expiry before launch, after fix available build updated approved source. Release remains OFF, no main/Amvera.

CI exact target builds on Debian26/Compose2.26 in connected disposable nested engine, then shuts down that engine and restarts the same synthetic image store in fully disconnected private netns. Uses local receipt and same init/start/restart/replace/rollback/destroy path; same-release replacement mechanism tested, not arbitrary future release compatibility. No benchmark. Only public code/dependencies transferred over network; no portable archive needed and no business data.
