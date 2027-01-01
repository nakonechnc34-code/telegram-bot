# New independently reviewed source catalog baseline (OFF)

Fallback ONLY when the original protected #998/#991 raw inventory receipts
cannot be recovered. The prior explicit TEMP consent and actual completion
must be independently proved; do not call newly read pins old receipts.
The exact old deployed 65f2def migration source:
018_control_guest_identity_history.sql (blob c4fb4910a419c027b58e53a67871eb501615b79c),
022_control_session_revocation.sql (8584798805a2652dac997ec3c3d1a485f459f76c),
064_mobile_medbook_grants.sql (fde55ec73b7420758e1659d10e4b1f6db55f9417);
066_mobile_medbook_flagged_specialist.sql contains no replacement.
The reviewed #998 exact latest source routine aggregate is
18af773485986b42e5a8d09ef1a3e20a50a17b9453797537850ff9a84cb3b267.

Read-only exact protected PG target only. Require DB owner postgres and exact
minimal default DB ACL minus previously approved PUBLIC TEMP; absolutely no
extra database grants, no other LOGIN/elevated roles, no native stage, exact old
schema set, three user trigger semantic tuples with exact source functions and
no old session trigger. Any role/ACL/module schema drift or extra grant HOLD.
Requalification outputs *new* exact catalog pins, never prior receipt hash
or authority. Independently review protected output and keep original source
reference, current observed identity and prior TEMP approval as separate
operator evidence. Only then pass new reviewed pins to original #1005
read-only gate, never skip #1009/fresh approval. No DDL, login or apply.

`umask 077; runuser -u postgres -- psql -X -w -qAt -v ON_ERROR_STOP=1 -h /mnt/wokker-db-secure/socket -p 55432 -U postgres -d postgres -v target_data_dir=... -v target_db_oid=... -v target_system_id=... -f - < exact_sql > NEW_PRIVATE_DIR/requalified-catalog.txt`
Use verified local target identities. Never print raw output to chat; only
fixed review/HOLD marker. Synthetic target fixture checks actual PG17.12
source routine/trigger DDL and negative ACL/role/trigger changes.
