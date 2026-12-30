# Windows age1.4 passphrase → Debian13 PostgreSQL17.12 target rehearsal

**Synthetic CI only.** No actual source data, source password, VPS installation,
role creation, network service exposure, restore or cutover. The dedicated workflow
exports a synthetic Windows ciphertext and aggregate reference manifests, retained
for one day. The owner-local #907 scripts are unchanged.

## Tested boundary

- Windows: exact EDB 17.12 portable clients, verified age1.4 archive and publisher
  proof; native no-echo phrase and password prompts, ciphertext header before
  pg_dump starts, raw byte pipe. The source fixture is the reviewed #880 synthetic
  nine-schema shape at commit e3e69181f2d83150debf58b59e640e60f2a39fb9.
- Linux: exact public Linux amd64 age1.4.0 archive and proof, independently verified
  with the publisher Sigsum keys, native Linux terminal passphrase prompt inside
  Debian13/PG17.12. Decrypted custom dump bytes only cross the shell pipe.
- Independent reference fixture from the same immutable #880 SQL is generated in
  a separate network-none reference cluster. Compare aggregate source manifests,
  including ICU-sensitive ordering, normalized ACL/roles and catalog structure.
  Artifact SQL is **never executed**. The target ACL manifest is independently
  regenerated from the reviewed local reference fixture.
- Genuine custom archive TOC must pass the exact #880 synthetic object allowlist
  before restore. The fixture policy is intentionally **not** a generic
  production TOC validator. Wrong phrase, truncation and restore collision
  must fail. Any failed disposable destination is discarded regardless of how
  far PostgreSQL progressed.
- Target is a fresh ICU en-US template0 DB, with seven feature roles and separate
  app owner, no Supabase cloud roles, no managed auth/storage/vault objects.
  Restore owner/ACL/RLS/sequence/data manifests are compared before any
  promotion. Both disposable clusters are removed.

## Actual VPS prerequisites — checklist, not executed

1. Confirm real target architecture amd64, Debian13, exact native PostgreSQL
   17.12 server/client, target disk/free space, trusted OS packages. The current
   source 17.11 is the same major; compare actual source/target ICU en-US
   provider, collation versions and extension versions. A new index build can
   expose changed collation or uniqueness semantics; resolve any mismatch
   before accepting the target.
2. Verify the encrypted baseline size/SHA256 after the approved transfer; use
   a private directory (0700) and regular ciphertext file (0600), no
   overwrite or unreviewed download. Do not copy the password or an
   unencrypted archive. Source remains running; baseline excludes /data and
   is not an authoritative cutover snapshot.
3. Linux age1.4.0 amd64 official archive SHA256
   63d2f666efd5456eff86c956449ecb322f2b6eb6c5a5af4714ebb318650867cd;
   publisher proof SHA256
   ceca6514c1e74e3e17de97e17736b0b1cfc59deab9a11bb9ac12ef4b2477f865.
   Only execute a binary extracted from the verified exact archive.
   Official publisher: https://github.com/FiloSottile/age/releases/expanded_assets/v1.4.0
   and https://github.com/FiloSottile/age/blob/v1.4.0/SIGSUM.md .
   Actual VPS installation requires separate authorization. Verification of
   matching archive hash binds the same independently tested publisher proof.
4. Native terminal only, no command tracing, transcript, clipboard history or
   terminal recording during passphrase entry. Owner retains the strong
   passphrase offline and enters it only in native age prompt; no passphrase
   in environment, arguments, script, file or chat. Decrypted bytes/password
   necessarily exist in memory. Confirm there is no active plaintext swap
   (or independently verified encrypted swap), and core/crash collection
   cannot persist memory from the restore processes. LimitCore/ulimit alone
   is insufficient to promise no dump with all core handlers. On a
   systemd-coredump host, the administrator should verify the effective
   Storage=none and ProcessSizeMax=0 policy if disabling collection is the
   approved solution, and check the PostgreSQL service's own core policy.
   Do not change global OS settings blindly. See
   https://www.freedesktop.org/software/systemd/man/257/coredump.conf.html .
   The restored PostgreSQL database itself necessarily writes database pages
   and WAL; encryption at rest of the VPS volume is a separate property,
   not established by age or the stream. This rehearsal does not assert it.
5. Pre-create only a separate disposable target DB, no production service
   connects, no worker or notification activation. Review the real source
   app scope and exact TOC, source role/ACL/owner map, extension/dependency
   closure, RLS and SECURITY DEFINER search path/execute grants. Source's
   powerful postgres ownership maps to a separately approved target owner;
   do not grant broad owner membership to app runtime. No source role
   passwords. Do not blindly strip owner and ACL or restore cloud roles.
   The fixture allowlist is not a real production object list.
6. In an approved local-only target shell with binary-safe pipes and
   pipefail, authenticate the entire encrypted stream when producing TOC.
   A list consumer may finish before EOF; drain the remainder rather than
   accepting early-close as encryption proof. Use a reviewed TOC list
   and a newly empty target, not --clean on an existing live DB. Restore
   through age's stdout directly to pg_restore with --exit-on-error and
   --single-transaction. Require **both** exit codes zero; no plaintext
   dump file. Even if PostgreSQL commits before a late age authentication
   error, discard the new DB. Official PostgreSQL:
   https://www.postgresql.org/docs/17/app-pgrestore.html .
7. Apply only the reviewed normalized ACL/owner/RLS manifest. Verify
   actual app object/row aggregate parity, sequence values, extension and
   collation-sensitive unique/index validity, role/column/default grants,
   no managed schemas/cloud grants, independent runtime login/health with
   notification workers OFF. No final writes, pointer switch or old source
   shutdown until final quiesced backup, /data transfer and owner approval.

This uses the existing VPS and local encrypted copy, without paid object
storage. Actual data restoration, target installation, transfer, storage
protection and cutover are separate from synthetic evidence.
