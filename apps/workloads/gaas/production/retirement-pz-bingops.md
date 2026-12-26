# Retirement of pz-bingops — requested 2026-11-28

The owner explicitly requested removal of the historical application instance
and its world backups. This is a destructive retirement, not suspension. New
instances will be created through Savepoint with per-user ownership and stable
`<server-id>.play.lab.bingo` addresses. This document does not claim that the
new provisioning integration is already implemented.

## Exact scope

- `gaming/pz-bingops`, Kubernetes UID `46088baf-1790-4293-8c21-5adfd2b058dd`,
  with its generated workloads, services and backup CronJob.
- The retained Gaming world PVC `gaas-world-pz-bingops-34c51677`, bound to
  `pvc-3336dba7-f780-4adf-b7c9-46fa1155c586`.
- The legacy world PVC `pz-server/pz-server-pz-server-data`, bound to
  `pvc-95cc3039-af28-458c-9b9c-8f30cecd0cf5`. Its Helm workload is removed from
  the Application sources so that self-heal cannot recreate it. Namespace,
  Bitwarden mappings and synchronization stay owned by the bootstrap source.
- All snapshots and unreferenced world data in the exact Restic repository
  `bingops-pz-labprod/server`. The helper never targets the bucket root. Empty
  Restic config/key metadata may remain; no restorable world snapshot remains.
- Remove the fixed GameRoom workflow and Portal room entry. Keep the rooms
  overlay empty and the retired room's Portal reader role without permissions.

The shared operator, release artifacts, Terraform state, its recovery backups,
GaaS acceptance worlds/PVCs and other bucket prefixes are excluded. Their inputs
remain in Bitwarden. No namespace, bucket, gateway backend or whole node is
removed. Historical cutover receipts remain evidence, not desired state.

## Ordered application

1. Review and publish this narrowly scoped GitOps change to `master`. Removing
   the room/PVC only locally is insufficient. Let Argo CD compare the new
   `gaming-rooms` source and update `pz-server-labprod` without the Helm source.
   Normal pruning removes the legacy StatefulSet/services/config; retained PVCs
   and the room need the explicit steps below because pruning is protected.
2. Run the read-only inventory:
   `python3 hacks/retire-pz-bingops.py`.
3. For the explicitly approved destruction run:
   `python3 hacks/retire-pz-bingops.py --apply --confirm delete-pz-bingops-and-all-its-world-backups`.
   The helper checks the published Git sources, actual application sources,
   exact UID, stopped/released state, bound volumes and live pod references.
   The operator completes its final backup and finalizer first. The helper
   never strips the preservation finalizer. Then it removes the two world
   claims and forgets the exact repository snapshots before pruning data.
4. Verify the room, its generated workloads and the two PVCs are absent. Wait
   for the local-path provisioner to remove both PVs/data directories. Run
   the helper in audit mode again: no room and zero world snapshots. Confirm
   the acceptance volumes and state/release repositories remain present.

The helper is repeatable after partial completion; another UID, changed volume,
active writer, unavailable secret or Restic failure stops the purge. It never
prints credential values or provider diagnostics. Credentials are read only
into subprocess environment memory from `gaming/pz-r2-credentials`. The generic
operator/bootstrap credentials are retained for their remaining consumers.

After snapshots/data are purged, this world cannot be recovered from this
repository. Restoring an old Git manifest must not be treated as rollback.
Any external archive outside this exact repository needs its own inventory
and scoped authorization; this procedure makes no claim of erasing such copies.

## Applied result

The retirement was published as `491507a` and executed on 2026-11-28 after
explicit publication approval. The post-retirement audit finds no room and zero
world snapshots. Both target PVCs and PVs are absent; the two acceptance worlds
and volumes remain. See the [non-sensitive receipt](retirement-20261128.json).
No finalizer was stripped, namespace/bucket removed or other backup prefix
targeted. Only the consumed Argo refresh annotations were transient actions.
