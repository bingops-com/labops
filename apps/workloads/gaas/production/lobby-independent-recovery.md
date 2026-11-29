# Lobby independent recovery: staged rollout

Prepared 2026-11-29. Runtime/operator source `c9ef81f9329abf2cc3bacf07c824ca1a856cf3b8`
passed CI [46319468269](https://github.com/bingops-com/pz-server/actions/runs/46319468269),
including 108 operator tests and a networkless Restic world/catalogue roundtrip
using the actual published runtime. These are isolated executable/contract
checks, not a live game reassembly or provider deletion receipt.

The initial staged operator could not use in-cluster authentication because
`--request-timeout` changes kubectl's default-config detection. It was rolled
back declaratively to the previous operator while corrected source
`b3481fda64e2a437701504f30910331d18874a69` passed
[CI 46320319652](https://github.com/bingops-com/pz-server/actions/runs/46320319652).
The new 109-test operator suite includes real packaged kubectl against a local
TLS API and synthetic service-account tmpfs without external networking. The
subprocess deadline remains; the cluster override flag was removed. Promote the
corrected operator/worker only. The original r2 runtime descriptor and CRD pin
remain unchanged. Readiness must include successful reconciliation/capability
publication, not only a Ready container or Healthy Argo status.

The [staging receipt](lobby-staged-recovery-20261129.json) records the corrected
live API access, reconciliation and capability publication with both new gates
disabled. Argo is synced/healthy and both existing worlds remain retained.

## Declarative rollout boundary

The system overlay pins the new operator/worker and CRD. A **new** immutable
`pz-steam-26486687-lobby-r2` catalogue entry adds `recoveryProtocol: 1` and its
published runtime digest. Both previous catalogue descriptors remain unchanged.
`recoveryEnabled` and `deletionEnabled` are explicitly false. The creation
profile still selects only r1; existing rooms remain `Retain`/bootstrap protocol
0 and no volume is scheduled for deletion by this rollout.

The typed workflow now supports `delete`, `authorize` and `establish`. Delete
records a Suspended tombstone bound to owner and room UID. Child bootstrap
intents must retain the original Running creation request; they only write
UID authorization/establishment markers. Deletion removes the connection
Secret name from the application's allowlist; no names means no Secret rule,
never an unrestricted rule. Only the controller gains bounded namespace
deletion privileges and read-only node/PV observation. The app remains get-only.

After a separately accepted disposable physical/provider rehearsal, enable
permanent deletion. Then validate protected stop/new-PVC reassembly with a
fresh r2 instance before selecting r2 in the profile, adding its key to
`recoveryVersions`/`ephemeralVersions`, and updating Lobby's `GAME_RELEASE`.
The r2 capability release, profile and app default must agree. Do not enable
global recovery while creating new r1 worlds: the recovery broker deliberately
refuses missing archives without protocol-1 fresh-incarnation authorization.
Existing instances are never implicitly migrated by changing the default.

## Ownership, input recovery and order

PostgreSQL owns accounts, access, reservations, actions and durable child
deliveries. Git/Argo own room intent and bootstrap/delete tombstones. GaaS owns
workloads, recovery publication and deletion proofs. Terraform exclusively owns
the shared gateway. World deletion must never purge its state or shared binary
repository. Keep the application's archived action history and Git tombstone.

The encrypted world repository contains the profile, exact data snapshot and
versioned manifest. Independently encrypted key archives restore the permanent
world/game keys. Parent R2 credentials and the correct master-password version
remain sensitive external inputs recovered through the existing Bitwarden
mapping; Git cannot recreate them. Recover App/SSO keys and PostgreSQL using
their owning Lobby runbooks before resuming deliveries. Never copy the parent
credential into a game/restore/purge pod or give it to the app.

Restore gateway state first and keep workers disabled until its lineage and
current inventory agree. Recover keys, load and validate the external catalogue,
then require a confirmed suspended request and excluded previous writer before
cold rebinding. A formerly Running or ambiguous room is blocked for review.
Restore the exact saved game version/configuration into staging and publish
atomically. Missing/corrupt data, keys or binaries must never fall back to New.

Normal ephemeral stop first creates a restored-and-checked point, verifies its
independent dependencies, excludes writers, verifies exact PVC/PV/node identity
and Delete reclaim policy, removes the claim with a UID precondition and waits
for physical reclamation. Only then may local workload removal be called done.
Unexpected loss, changed binding, unhealthy previous node or failed proof
retains data and blocks reactivation; no force-delete is automated.

## Exact disposable provider rehearsal

The source helper `gaas/purge_acceptance.py` and its committed
`gaas/acceptance-purge-plan-20261129.json` prepare one fresh instance UUID
`eaf627ad-4691-44d4-a873-f3c187445e9e`, namespace `lobby-purge-eaf627ad`, one 1Gi
local-path PVC/PV, a fixture writer and instance-scoped purge jobs. Its remote
root is the existing bucket's **new**
`lobby-lifecycle-acceptance/eaf627ad-4691-44d4-a873-f3c187445e9e/` prefix.
Only synthetic fixture objects are created; a sibling sentinel verifies scope.
No gateway, DNS, public Service, existing world or shared binary changes.

The helper refuses an existing namespace or nonempty target prefixes. Its
default invocation validates the plan offline without contacting anything:

```sh
python3 -m gaas.purge_acceptance --plan gaas/acceptance-purge-plan-20261129.json
```

Execution requires explicit approval of these exact targets and their deletion.
After approval, use `--apply --confirm-instance` with that UUID and a fresh
`--receipt` path. It deletes only its synthetic world/key prefixes, verifies the
foreign sentinels survived the coordinator, then removes its sentinel and exact
UID-bound disposable namespace. It leaves failures retained for reviewed cleanup
and never adopts a partial earlier run. The parent Secret is read in protected
memory by the trusted driver; workers receive temporary scoped credentials only.
This rehearsal does not seed multipart uploads, exercise a previous game lease
expiry, start PZ, or prove new-PVC restoration; the receipt states those limits.

## Incomplete work and safe verification

Read only capability booleans, sanitized command receipts, ownership bindings
and provider object counts; never dump Secrets or raw logs. UI success requires
current UID/request/generation, both world/key prefixes empty, prior leases
expired, runtime and volume absent, reclaimed PV and dependencies absent. A purge
can wait up to two hours for old signed leases plus margin. It is provider and
application deletion, not hardware secure erasure or unrelated archive deletion.

Protected point pins currently accumulate. Physical storage quotas, coordinated
retention pruning, enforced tenant network isolation, partition fencing, real
Steam-client/coexistence acceptance and full cold rebuild remain open gates;
`backupLimitsEnforced` stays false. Failed one-shot jobs and uncertain child
deliveries require review; do not clear locks or invent successful receipts.
Reconstruction is documented without chat history, but independent App-key vault
recovery and real cross-node/empty-cluster rehearsal remain unverified inputs.
