> Retirement requested 2026-11-28: `pz-bingops` is no longer a desired
> GameRoom. New UUID instances are owned by Lobby. Follow
> [the explicit retirement procedure](retirement-pz-bingops.md) before deleting
> the retained world volumes or its backups. The acceptance receipts below are
> historical and do not authorize recreating this world. New instances belong
> to Lobby and require its per-user provisioning contract.

# Production Gaming as a Service

The [staged independent-recovery rollout](lobby-independent-recovery.md) owns
the new deletion/reassembly gates and exact disposable rehearsal. Both gates
remain disabled; existing release descriptors and retained worlds are preserved.

This component owns the GameRoom controller in `gaming`, the protected
Kubernetes Terraform backend in `gaming-state` (suffix `edge-gateway`), and future
GitOps intents in `rooms/`. The historical world is retired; the overlay now contains the owner’s UUID
validation instance. The [Lobby promotion receipt](lobby-promotion-20261129.json)
records the initial image/DNS rollout. For current activation gates and acceptance
results use the [Lobby activation and recovery runbook](lobby-activation.md). The following
legacy acceptance details describe the retired world, not a current endpoint.
Initial ownership adoption preserved IPv4 `188.245.252.46`
(primary IP `154062800`) and gateway `labops-edge-01`; those are historical
adoption identities when the ephemeral address policy is enabled. Its initial
VM ID is `169230729`; later suspend/resume cycles intentionally change that ID.
The dated [production acceptance receipt](acceptance-20261123.json) records
observed results and remaining limits; it is not a source of credentials or
Terraform state.

The system Application owns the CRD, controller, public catalogue, mappings,
RBAC and retained preload PVC. The rooms Application owns GameRoom intent only.
The controller owns generated runtime objects; Terraform exclusively owns the
cloud gateway. Automatic pruning is disabled for both Applications. Namespaces
and the world PVC also carry `Prune=false`. Never remove world storage as
implicit server cleanup. Address release is controlled explicitly by the
selected gateway resource policy.

## External inputs and reconstruction

Provider, R2 and game credentials use the existing LabOps Bitwarden project
and UUID mappings in `system/`. The namespace-specific token synchronizer copies
only `argocd-system/bw-auth-token`; no value is in Git or logs. Run its CronJob
once after bootstrap instead of waiting for the first five-minute schedule.
The public SSH key in `system/operator-key.yaml` is the existing gateway key,
recovered from the original Terraform state; replacing it changes boot inputs.
The original adoption module is retained by Git tag `gaas-gateway-module-v1`.
The ephemeral module is pinned to full source SHA
`2db698e654a317b92694339e90f0bd4ae8ec07db` in the main Git history.

The catalogue promotes the verified Steam build `26486687` artifact in the
separate encrypted `gaas-releases-20261122` repository. Its full snapshot and
runtime-image digest are in `system/config.yaml`. Recover the R2 key/password
through Bitwarden before restoring worlds or state. A new Steam version needs
a separately verified immutable artifact and a new catalogue key. Never mutate
a catalogue key already used by a room. Runtime tags alone do not select Steam.

Restore the Terraform backend before enabling cloud workers after a rebuild.
`gaas-state-backup` regularly backs up its one state Secret into the separate
encrypted `gaas-production-state-backups` repository, restores the bundle to
memory and compares it. It refuses a locked/changing backend. Its receipt proves
a file restoration, not live state installation. To recover: stop the controller
and Terraform Jobs, restore the selected verified bundle into protected memory,
validate namespace/suffix/lineage and the selected resource policy/current
cloud identities against the actual inventory, then restore that Secret to `gaming-state` before resuming.
Discard plaintext temporary recovery files. Do not apply an empty backend over
retained cloud resources. Terraform's Lease serializes backend writers.

## Récupération d'un verrou de sauvegarde

Le helper `apps/workloads/gaas/recover_state_backup.py` cible exclusivement le
dépôt `gaas-production-state-backups` déclaré dans `system/state-backup.yaml`.
Son mode par défaut inspecte les verrous sans écrire. Avec `--unlock`, après
une autorisation opérateur explicite, il refuse tout verrou de moins de trente
minutes, Job gaming actif ou Pod actif déclarant ce dépôt, puis appelle uniquement
`restic unlock`. Aucun `--remove-all`, prune, restauration de backend ou suppression
de snapshot n'est proposé. L'absence de verrou est un succès idempotent.

Prérequis de l'opérateur : kubectl sur labprod, Python/PyYAML et restic ; lecture
des Jobs/Pods gaming et du seul Secret `pz-r2-credentials`, accès R2 au dépôt et
suppression de ses verrous périmés. Les credentials/password existants sont
récupérés par les mappings Bitwarden ci-dessus et restent en mémoire/environnement
des sous-processus ; le cache temporaire est supprimé. Aucun nouvel input externe
n'est nécessaire. Le reçu affiche uniquement les comptes de verrous et des booléens.

```sh
python3 apps/workloads/gaas/recover_state_backup.py
# Après autorisation et vérification de l'absence d'autres clients du dépôt :
python3 apps/workloads/gaas/recover_state_backup.py --unlock
kubectl --context labprod -n gaming create job --from=cronjob/gaas-state-backup gaas-state-backup-recovery-YYYYMMDD
kubectl --context labprod -n gaming wait job/gaas-state-backup-recovery-YYYYMMDD --for=condition=complete --timeout=900s
```

Choisir un nom de reprise par intervention et réutiliser un Job déjà présent en
vérifiant son état plutôt que le recréer. Un Job Complete et son reçu
`GAAS_STATE_RECOVERY_JSON` doivent confirmer `resticIntegrity=passed`,
`restoredBundleMatches=true`, `terraformStateDecoded=true` et
`liveBackendModified=false`. Une restauration de fichier en mémoire ne constitue
pas une installation du backend. Le script émet désormais, en cas d'échec,
`GAAS_STATE_DIAGNOSTIC_JSON` avec une étape et un code fixes : aucun stderr brut,
state, credential ou message d'exception n'est publié. Le bot peut lire ces codes
filtrés ; il ne possède ni accès aux credentials R2 ni capacité d'unlock.

Validation du 2 décembre : un verrou exclusif resté depuis le 30 novembre a été
retiré ; `gaas-state-backup-recovery-20261202` a terminé avec intégrité et
restauration identique vérifiées, sans modifier le backend actif. Les anciennes
preuves d'échec et le résultat de la tentative Hermes restent distincts de ce
succès opérateur. La reprise planifiée suivante a également réussi. Après succès
vérifié, les trois enregistrements Failed de ce seul CronJob ont été retirés avec
propagation Orphan ; leurs Pods/logs sont conservés. Les sauvegardes de mondes
ont leurs propres dépôts et contrôles et leurs Jobs ne sont pas nettoyés ici.

## Staged ownership handoff

Preparation starts with the room Suspended and gateway execution disabled.
That stage does not stop the active legacy server. Before activation:

1. Read the original local state only in protected storage. Back it up encrypted
   to the production-state repository; restore and compare its bytes/lineage.
   Require a refreshed saved plan showing all seven managed resources no-op,
   with only the singleton VM/key address moves. Never print provider diagnostics,
   state, plans or cloud-init. Preserve original VM/IP IDs throughout adoption.
   The checked one-time helper runs `python3 terraform/edge-gateway/adopt-state.py
   plan`, then `backup`, then `migrate`. It keeps plaintext files only under the
   ignored `.runtime/gaas-adoption-20261122`, obtains credentials through existing
   Secret references, fails on resource changes and records bounded receipts.
   The fixed original checkout path/VM ID deliberately make it an adoption tool,
   not a generic disaster-recovery overwrite command.
2. Stop other Terraform writers. Migrate that checked state to `gaming-state`,
   preserving lineage/IDs, then apply only the reviewed no-op address-move plan.
   Retire the original local execution state into protected recovery storage;
   it must not remain a second writer. Task init refuses an unconfigured backend.
3. Preload the pinned binary artifact into the separate retained world PVC.
   The operation receipt binds its world ID, full snapshot, repository and Steam
   build. A later controller request reuses those exact verified binaries and
   emits a fresh receipt; other artifacts require restoration.
4. Verify zero connected players. Commit the legacy Helm overrides:
   `replicaCount: 0`, `backup.enabled: false`, `service.type: ClusterIP`, the
   catalogue runtime digest and `steam.expectedBuildId: "26486687"`.
   The original StatefulSet and data PVC remain a rollback source. Wait for the
   game Pod and any backup writer to terminate before the final offline backup.
   The dated `cutover/final-backup-20261123.yaml` Job mounts only the original
   PVC read-only, adds a snapshot without pruning history, checks the complete
   repository, verifies a disposable restore and checks every SQLite database.
   Create it only after confirming no game or backup writer remains. Its bounded
   receipt provides the full snapshot to select for the handoff; a failed Job
   cannot authorize starting the new game.
   Its additional `gaas-cutover-20261123` tag keeps this handoff snapshot in a
   separate retention group from ordinary daily backups.
5. Take a verified, restorable final snapshot of the original world. Keep cloud
   execution disabled, select that full world snapshot in the GameRoom, and
   commit Running. The operator restores
   into the new PVC, requires a fresh backup before installation, verifies the
   exact build and waits for the gateway. Confirm that the current generation
   requires the gateway before enabling either cloud approval flag. The system
   and rooms Applications reconcile independently; enabling cloud execution
   while the room is still Suspended could remove the original idle gateway.
6. Enable production adoption only with the migrated backend present and that
   Running consumer observed. The worker must accept a no-op gateway plan;
   the game then starts on the original NodePorts/public endpoint.
   Verify public UDP, current Argo revision/generation, retained IP and the
   original gateway VM identity. Only then exercise production suspension or
   resume. Each last-consumer stop requires a fresh verified backup before VM
   removal; IPv4/DNS and both wanted world volumes remain retained.
   While the room is Running after the successful handoff, return
   `world.restoreSnapshot` to `latest`
   so a later storage recovery selects a current verified save instead of the
   historical handoff. The retained world marker prevents overwriting an
   already loaded world. Preserve the dated handoff snapshot for rollback.
   Change `tailscale_ephemeral` to true only while the gateway is absent and
   no cloud worker is active; future VM registrations then use ephemeral nodes.
   Never apply that boot-input change over the running original VM.

The retained legacy installation is a recovery source, not an automatic
rollback switch. For a reviewed return to legacy ownership, first disable
cloud execution in Git and wait for any gateway worker to finish. This retains
an existing running gateway while suspending the new room and verifying its
shutdown backup. If gameplay changed the new world, explicitly select and
restore its latest verified backup before reusing legacy storage; never discard
progress or downgrade a newer save silently.

Suspension retains the generated NodePort Service. Before restoring the legacy
NodePorts, explicitly retire the GameRoom through the reviewed Git/manual
decommissioning flow, wait for its preservation finalizer and generated Service
to disappear, and retain both PVCs. Merely removing its YAML does not delete it
because automatic pruning is disabled. Keep cloud execution disabled throughout
this ownership handoff. If the gateway is already absent, it also needs a
separately reviewed `enabled=true` saved plan against the migrated backend,
with all controller/cloud workers stopped; never use the retired local state.
Only then restore the legacy Service and replica overrides in Git. Never run
two game processes or backups against one world repository during handoff.
The legacy Application keeps its immutable runtime/build pins when changing
replicas back to one and Service type back to NodePort. Removing these pins
would let the legacy init container download a moving Steam branch on rollback.

## Owner UX

The Portal widget tracks Git/Argo and observed GameRoom generations. Without a
GitHub App it links to the `game-room-state.yml` GitHub form; the owner chooses
Running or Suspended and the workflow writes only that typed state, without
AI, a cloud credential or Kubernetes access. The branch must permit its normal,
non-force commit. Workflow success records intent; room status proves completion.
Open `https://portal.lab.bingo/serveurs` from the LAN or tailnet, sign in with
the existing OIDC account and follow the GitHub action link. Select `pz-bingops`
and Running or Suspended, then run the workflow. The form is also available
[directly on GitHub](https://github.com/bingops-com/labops/actions/workflows/game-room-state.yml).
Without an App, the Portal caches anonymous Git reads for up to five minutes;
the controller's observed generation and Argo revision establish actual progress.
Suspension removes only the last consumer's VM after its verified backup.
In retained mode the reserved IPv4 remains billable. In ephemeral mode complete
gateway release removes the address after DNS draining; backup storage remains.

A dedicated App remains optional for integrated Portal command buttons and
version PRs. It needs Contents/PR write on LabOps only, explicit OIDC owner-group
access, and a Bitwarden private-key mapping. Do not reuse Codex/ARC credentials.
The Portal has get-only access to the configured room and Argo Application.
Adding another server still requires its reviewed GameRoom, route allocation
and immutable release; other game adapters and hot gateway-route changes are
not implemented. Existing route changes require the shared gateway suspended.
This first adapter restores an existing world repository; blank-world creation
and a generic server-creation form are not implemented.

The scheduled and restore Helm Jobs must forward the optional `AWS_SESSION_TOKEN`
from each world's broker-managed lease alongside its access-key pair. The
30 December 2026 correction is pz-server source `53ffa38dd2f75c43b3edfe5c2d1fe87efa6c4480`,
built and checked by Actions run `52800641322`; the controller image is pinned
in `system/controller.yaml`. The game/runtime and Terraform worker pins are
unchanged. Missing this token caused access denied on repository preflight even
while the scoped lease itself remained valid. Never distribute parent credentials
to work around the error. The broker owns lease rotation; static credentials
remain compatible when the optional token key is absent.

Existing generated CronJobs are deliberately create-only in the controller.
After this image upgrade, migrate each existing world's backup once with the
idempotent, UID-bound helper (default mode inspects only):

```sh
python3 apps/workloads/gaas/migrate_world_backup_session_token.py --cronjob EXACT_CRONJOB --gameroom-uid EXACT_ROOM_UID
# After authorizing this exact target:
python3 apps/workloads/gaas/migrate_world_backup_session_token.py --cronjob EXACT_CRONJOB --gameroom-uid EXACT_ROOM_UID --apply
```

It checks GameRoom ownership, repository and credential references, then atomically
adds only the optional session-token reference with UID/resourceVersion tests.
It reads no Secret values and starts no backup. Repeating it is a no-op; rebuilding
fresh worlds needs no migration because the corrected chart already declares it.

To verify the scheduled game backup script, identify the room's generated
CronJob and instantiate one manual Job while no players or offline operations
are active. Wait for the Job's successful completion and the game Pod to become
Ready again before requesting suspension. A manually instantiated Job is not
necessarily represented in the CronJob's active list. Record the script's
completion and snapshot identifier without dumping game/configuration contents.

The 2026-11-22 preload was interrupted by a host reboot. The dated retry Job
reuses only its exact temporary binary directory, requires the original world
PVC binding and no loaded/running world, uses the same immutable snapshot and
Restic full restore verification, then atomically publishes the installation.
It does not mount the legacy PVC. If that staging directory is absent it uses
the normal installer. Review the UID, path and artifact for a different run.


## Ephemeral public gateway policy

The deployed production configuration selects `resourcePolicy: ephemeral` with
`variables.retain_gateway_resources: false` and `public_dns_ttl: 60`. Keep the
original private NodePort targets and user-facing hostname; only public cloud
identities change. The release catalogue and world PVC are independent of the
address policy. The existing owner GitHub start/stop form remains the entry point.
The [ephemeral acceptance receipt](ephemeral-acceptance-20261125.json) records
two owner-form start/suspend cycles, public UDP queries, verified shutdown
backups and full VM/IPv4/DNS release after each stop. The automatic scheduled
game backup also completed successfully. The final room is Suspended with the
gateway Released and zero managed cloud resources. All four wanted world PVCs,
the protected backend and encrypted world/state backups remain retained.
Fresh reservations may receive the same numeric address from Hetzner; distinct
primary-IP IDs and verified absence between sessions establish actual release.

Promote the reviewed module and matching immutable operator/worker image first
in retained mode. Its moved blocks must preserve existing resource IDs. Require
an encrypted, restored/compared backend bundle before changing the policy. Then
select ephemeral mode with a 300-second drain for the old Auto-TTL endpoint.
After that legacy address has been fully released, future sessions may use a
60-second drain. Changing drain settings while fully released must allocate
nothing. Do not initialize a second or empty backend for this migration.

Running creates IPv4, firewall, cloud SSH key, marker, VM, a fresh Tailscale key
and DNS. The controller waits for its DNS resolver to see the allocated address
before starting the game. Other running rooms keep the same shared gateway.
The last stop requires the current generation's verified world backup; the
operator then withdraws DNS/removes compute, persists the cache deadline and
finally releases every cloud resource. A new start during draining cancels
release and may reuse the held IP. Later starts after full release allocate a
fresh address and update every declared DNS name.

`status.phase: Suspended` describes the saved/stopped game. Also require
`status.gatewayPhase: Released`, no active gateway worker, an empty managed
Terraform state and cloud/DNS absence before claiming zero retained IPv4/VM.
The drain floor and pending Job inputs survive controller restarts and failed
withdrawals. Same-direction failures require a reviewed config retry; a new
Running request can recover a cancelled shutdown. No resource replacement is
automatic while games use the gateway. World PVCs, encrypted backups, credentials
and the protected state backend remain retained during cloud release.

After rebuilding Kubernetes, restore the latest verified backend bundle for
this policy before enabling workers. An empty managed state is normal after
full ephemeral release, but a missing backend is still an error. Do not restore
an old retained-IP snapshot blindly or attempt to reclaim a released IP by ID.
Keep test and production backends distinct. Real game-client joining and a
second Steam-build upgrade remain separate validations from UDP A2S probes.
