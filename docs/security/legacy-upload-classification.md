# Legacy upload classification — rollout gate

The inventory is read-only. It is not evidence that a referenced file belongs to
a material or can safely be published. Never approve from the filename or a
matching database link alone.

## Before deployment

1. Restore a secured backup into isolated staging and mount a matching copy of
   uploads. Apply startup migrations 029 and 030 there, not to Production.
2. Use a read-only DB credential with SELECT access to the required tables.
   Run from the repository root with DATABASE_URL set privately:
   `python scripts/inventory_protected_uploads.py --uploads-dir /path/to/copy/uploads --report /private/review/inventory.json`
3. Keep the report outside the repository and upload directory. It contains
   internal filenames and material identifiers; do not attach it to a PR.
   Compare database and filesystem snapshots taken at the same time.
4. An authorized HR/super administrator must verify the source, intended
   audience, actual content and material identity. Medical, personal and
   ambiguous documents must not receive general material grants. A matching
   URL, an existing grant, and a published status are not sufficient evidence.
5. Review missing, unsafe and unreferenced entries separately; never delete
   them automatically. Reconcile all legitimate legacy materials and verify
   representative role-based downloads in staging.
6. Do not merge until a controlled approval mechanism, its audit and revocation
   tests, and an approved migration plan exist. Reconcile changes since the
   staging snapshot before enabling the new access policy.

The report recognizes the same exact local references used by the download
policy. Absolute URLs, query-bearing URLs and embedded formats outside that
parser require separate review. A database snapshot does not freeze files on
disk. No classification or grant is applied by the inventory tool.
