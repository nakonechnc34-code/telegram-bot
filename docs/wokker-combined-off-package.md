# WOKKER combined OFF / diagnostics candidate

Base actual main: `ddf09fc111fb936df3faecad3a96de011e619736`. Exact approved-for-review inputs:
- #767 `7e23285a2fa2fec4d05112caa8d28248fef15e5e`: serial Sales admission, closed-day isolated proof, all new transport flags OFF.
- #768 `f20e6c1f1bd0930a3dfcd8c2ad65000fadf52df7`: bounded warmup stage diagnostics; existing enabled collector only, no additional source calls.
- #758 `39ca219e509eb82bbdf00768c50241bfff4a21af`: SIGTERM normal worker/HTTP/pool cleanup, proved on isolated PG17 old/new fixture. The shutdown lifecycle change takes effect on SIGTERM, not a feature flag; this does not establish zero-downtime production overlap.
- #771 (includes #765) `39d48ec9c6a7a8eb56e7f32ca3e0b8e7f50cbc66`: dedicated shared login/POST pools; installer is operator-only and not imported; cleanup registration closes only the new dedicated pools. Both shared quotas remain OFF.
- #772 (includes #769) `aa3c9ff1ebe54381eb3e7aec5da846d34a43477f`: distinct OPEN-only notification adapter, unwired, OFF. Existing legacy sender unchanged.

All five heads are retained as parents/ancestors. Exact source blobs are
preserved except app.py, which is the #758 shutdown file with only the exact
two #771 quota cleanup registration lines at the existing cleanup anchor.
No password activation implementation (#770), schema startup migration,
new flags/config, database grants, provider call or delivery is included.
Existing attendance source configuration and all existing authorized worker
schedules are unchanged. No new runtime startup diagnostic is enabled.
No Amvera configuration change; singleton remains on, zeroDowntime off.

The live #762 diagnostic identified privileged application pools
(BYPASSRLS, CREATE/ownership and other elevated attributes). Do not use
them as evidence of suitable dedicated runtime roles, and do not change
the global DB URL. No activation of shared quotas, serial admission,
notification OPEN/unified sender, password campaign or overlap. Draft
operator DDL is not authorization to execute it. Actual protected source
scope/inventory, independent role/ACL/owner/dependency review, verified
backup/restore, account-wide admission and provider remote completion,
physical devices, Amvera ingress/grace/cutover remain separate gates.
Existing legacy sender/FCM and iiko gates must not be changed merely to
diagnose new candidates. Only a separate exact confirmed OFF release may
be considered after combined CI review; never infer activation approval.
