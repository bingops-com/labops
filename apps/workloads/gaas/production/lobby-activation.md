# Lobby instance activation and recovery

The images/CRD and typed workflow are promoted. The broker and workflow profile
are enabled, and native application controls are active on the owner-private
Dev route after the backend create/stop/restart cycle succeeded. Full multi-user
production remains gated by the outstanding isolation/quota/recovery checks.
The [dated receipt](lobby-promotion-20261129.json) records exact validation and
remaining gates. Publishing the workflow alone does
not activate hosting. The retired `pz-bingops` world must never be recreated.
The independent Lobby application owns accounts, permissions, quotas and the
outbox. Git/Argo owns GameRoom intent. GaaS owns workloads, per-instance world
storage/keys, verified backups and the shared public gateway. `/admin` handles
accounts; all instance operations use the user workspace. Administrators bypass
the creation approval request, not platform capacity or instance ownership.

## Inputs and owners

- Declarative: typed workflow/helper, `lobby-profile.json`, system configuration,
  RBAC, immutable catalogue, and Cloudflare wildcard in Terraform. The profile
  and broker are enabled together after promotion, before the application gate.
- Generated retained state: application PostgreSQL, per-instance GameRooms and
  port reservations, PVCs, generated permanent world/game-key Secrets and their
  encrypted key archives. These are not disposable when a Pod is replaced.
- Sensitive external input: existing provider/R2/Restic inputs recovered through
  the Bitwarden mappings in `system/`. The controller alone receives the parent
  R2 key. Pods receive temporary prefix-scoped leases. Never print a Secret,
  key archive, token, Terraform state or credential file.
- The application source lives independently in the private repository
  `bingops-com/lobby`; this infrastructure repository owns the deployed intent.
- Manual prerequisite: the owner must create/install a dedicated GitHub App for
  Lobby on `bingops-com/labops` only. Minimum repository permissions: Actions
  read/write and Contents read. No webhook or organization permission is needed.
  The application repository owns `docs/github-app-setup.md` and its temporary
  owner-protected manifest-flow companion; it captures the key server-side and
  verifies the complete installation repository list. GitHub requires owner
  confirmation. The existing Bitwarden machine account is read-only, so an
  authorized vault writer must retain the generated key before production.
  Store its App ID, installation ID and private key in the existing Bitwarden
  project using a clearly named Lobby entry; reference its location in the
  application's private runtime configuration. Do not invent an existing vault
  item or reuse Codex/ARC identities. The workflow uses its own short-lived
  GITHUB_TOKEN with Contents write. Recovery: reinstall the same App and restore
  its key from the vault, or rotate its key, update the mounted file, restart
  Lobby and revoke the old key after verification. Non-sensitive verification:
  the installation can read the workflow and list runs on only this repository;
  a real dispatch belongs to the explicitly authorized acceptance below.
- Other application secrets: database credential, TLS CA and SSO encryption key
  belong to the standalone application deployment, not this controller. Its
  deployment runbook owns their backup and Authentik callback.

## Promotion order

1. Review and publish the matching PZ runtime/operator source. Build immutable
   runtime and operator/worker images. The runtime must contain the new
   `gaas-operation` initialization and `lobby-key-backup` scripts. Add a new
   catalogue key `pz-steam-26486687-lobby-r1` with these image digests and matching
   protocol and `healthProtocol: 1`. The matching runtime includes
   `game-readiness`; the operator emits room/generation/pod-bound health evidence.
   Keep the existing `pz-steam-26486687-r1` entry immutable. Mounting
   scripts during a private acceptance does not validate the published image.
2. Pin the matching CRD source and controller/worker digests together. Recover
   the protected gateway Terraform backend before enabling workers. Publish the
   reviewed workflow/helper and SYSTEM reader RBAC. `gaming-rooms` remains
   restricted to GameRoom kinds; do not broaden its AppProject to create Roles.
3. Apply the reviewed DNS wildcard through its owning Terraform stack after
   separate authorization: DNS-only `*.play.lab.bingo` CNAME to `play.lab.bingo`.
   GaaS exclusively owns the root A record, including ephemeral removal. No
   per-instance Terraform record or VM boot-input mutation is needed.
4. Verify the Cloudflare credential can update records in lab.bingo and verify
   the externally managed Tailscale policy permits the gateway identity to the
   fixed target 192.168.10.151 UDP31000–31039. The ACL is an external prerequisite,
   not present as a declarative grant in this repository: record its owning
   tailnet policy and recover it through that owner's normal workflow. No
   expansion or global ACL change is implied. The fixed pool has 40 UDP rules
   plus base rules, below Hetzner's 50-entry/500-effective-rule limits; keep
   distinct-source expansion in the effective-rule count. Verify the actual
   rendered firewall as part of activation; see [Hetzner limits](https://docs.hetzner.com/cloud/firewalls/overview/).
5. Confirm real worker capacity, physical free space and storage/network
   isolation before opening hosting to untrusted users. Initial application
   maxima are 20 retained instances and 2 active reservations, but these are
   application limits, not a physical storage quota. local-path requests do not
   enforce disk limits. A prior Flannel deny-ingress probe still allowed TCP.
   Backup size/count policies are recorded but not yet an operator retention
   guarantee. These gaps must remain visible until implemented and tested.
6. Enable `lobby.enabled` in the reviewed system config and `enabled` in the
   profile only after images, protocol 2 and the new release are present.
   Confirm `lobby-provisioning-capabilities` reports ready with the exact DNS,
   release and port pool, with `healthProtocol: 1`. M0 reports
   `recoveryPointsPersisted: false`: no world-volume cleanup is enabled. The
   capability is published by the elected controller.
   Install the dedicated App credentials privately, then enable Lobby's
   `CONTROLS_ENABLED` and `PROVISIONING_ENABLED` as the final application step.
   Missing or mismatched capabilities must reject creation before reserving rows.

No step here authorizes push, Terraform apply, Argo sync or a live rollout.
Prepared source branches must be reviewed against their immutable image output
before an authorized deployment. Do not substitute the old image digest merely
because its Steam artifact is the same.

## Instance lifecycle and idempotency

The workflow records a typed UUID-scoped intent with Lobby-Request and
Lobby-Instance trailers. Its optimistic retry rebuilds against current master
before committing; a replay cannot overwrite another world or wake an already
suspended room. The application serializes quota/port reservations and conflicting
commands. An uncertain dispatch is held for reconciliation, not blindly retried.
Inspect the exact request/instance receipt and current Git/Argo observation before
any manual recovery. Never erase an uncertain command to make the button work.

The broker validates identity/repository/Secret ownership, generates permanent
world/game keys, archives and byte-compares their restoration before first start,
and rotates two-hour R2 leases. Binary access is read-only; immutable artifact
pruning must not overlap deployments using `restic --no-lock`. A New bootstrap
installs binaries then initializes a private staged world, checks RCON, stops it
cleanly and checks SQLite before publishing. A failed Restore never becomes New.

Each UUID retains one unique hostname and two UDP ports (public20000–20039 to
NodePorts31000–31039). The static pool keeps gateway boot inputs unchanged for
concurrent rooms. RCON is private. The application reader gets only named
one-field `lobby-connection-*` Secrets, not game-admin/RCON, world-key, lease
or provider Secrets. The helper adds those
names to the SYSTEM Role; it does not expose all Secrets.

Ready requires the current request's receipt, synchronized Git revision,
observed generation/version, bound resource UID and verified DNS route. UI
animations follow those observed phases, not time estimates. An instance may
be saved/stopped while a different instance keeps the shared gateway active.
Require gateway Released and verified cloud absence only after the last consumer.

## World and key recovery

Stop the instance and fence lifecycle jobs before recovery. Recover PostgreSQL
and its UUID/port allocations before admitting new creations. Recover the current
protected Terraform state separately; never install a historical retained-IP
state after that IP was released.

For lost instance keys, preserve the world repository and recover the correct
version of the existing Bitwarden parent RESTIC_PASSWORD. Derive the archive
password in protected memory using hex HMAC-SHA256 of
`lobby-key-recovery:<UUID>`, keyed by that password. Mint a read-only temporary
lease for exactly `lobby.keyRepositoryBase/<UUID>`, restore the selected archive
to a private temporary directory, verify UUID, expected fields and fingerprint,
and import only that instance's permanent world/game-key Secrets. Delete plaintext
staging and revoke any temporary operator material. The PZ source
`gaas/README.md` owns the protocol. Do not regenerate keys for an established
world. A missing archive/key requires explicit recovery, not a new empty world.

Preserve old master-password versions until every affected archive has been
rewrapped and restoration compared. R2 API key rotation is independent of this
archive password. Local-path volume loss requires verified Restic restoration,
not merely restoring a PVC manifest. World deletion/backup pruning is a separate
explicit action; suspension retains the world.

## Acceptance and rollback

Offline checks: helper unit tests, both Kustomize overlays, Terraform fmt,
operator/Docker tests, and Lobby backend/browser tests. The private disposable
operation recipe creates no public route and tests no GitHub/Argo propagation.
Its phase metrics and cleanup receipt belong to the application validation docs.

For end-to-end acceptance use a new approved test user, create an instance in the
user workspace, verify quotas/concurrent requests and no cross-user access, join
from a real Project Zomboid client, record a world marker, save/suspend, then
restart and verify the marker. With two consumers verify stopping one does not
interrupt the other. After the last stop verify DNS drain and cloud release.
Check restoration from the actual published images and verify encrypted key
recovery without printing keys. Record explicit failed/unperformed checks.

On rollout failure disable application creation/commands, preserve the outbox,
worlds, key archives and Terraform backend, then reconcile pending intents.
Do not roll back the CRD or runtime to versions that cannot read protocol 2 while
new instances exist. Source-only rollback is safe before activation; after
activation recovery must account for the established worlds and new schema.


## Published-image receipt, 2026-11-29

The disposable private cycle succeeded using the published runtime's packaged
operation/startup executables and game-readiness probe, with no script override:
new world, saved marker, verified backup/restore and restarted engine. Its exact
namespace, PVC/PV and payload snapshots were cleaned. The bounded receipt is in
Lobby's `validation/published-runtime-cycle-20261129.json`. This did not test a
public client, App dispatch or recovery onto a new PVC.

The owner corrected installation 187071353 to only `bingops-com/labops`. Lobby’s
verifier confirmed the entire selected repository list, exact permissions and
active workflow on 2026-11-29. Dedicated installation-token access also passed.
The native backend loads the verified private configuration; the temporary setup
companion is stopped. No personal/runner identity is used.
The private App key is retained locally on the backed-up home volume; an
independent vault copy still requires write-capable owner access, as documented
in Lobby's `docs/github-app-setup.md`. Broker/profile are enabled for private acceptance, with no world-volume release.
The application gate is a separate final step. No gateway was allocated by the
image/DNS promotion itself. The accepted test may allocate one through GaaS.

The first real instance is an explicitly named owner-owned validation instance.
An operator may invoke the same backend services for this delegated acceptance,
with the initiating operator context recorded separately in audit. This does not
claim an Authentik browser login or a real Steam client test. Preserve its UUID,
world and backups after the test and finish Suspended; do not recreate the retired
world or purge a retained world to make the test pass. Native user controls stayed
disabled during the initial backend acceptance, then were activated on private Dev. External ACL behavior is proved
by the bounded real route probe; no tailnet-policy expansion is authorized.


The first live UUID instance exposed a CronJob naming limit before game startup.
The corrected operator from PZ source 6629fcf bounds backup names to 52 characters
and uses that identity consistently for observe/suspend/resume. CI run
46272343333 passed published-image health/lifecycle and provider-mirror checks.
Only the operator/worker digest changes; the existing runtime catalogue stays
immutable. The partial instance keeps its existing PVC, Service and StatefulSet
identities. Kubernetes server-side validation of the corrected CronJob passed.


The subsequent operator source d3253a4 (CI 46273371030) corrects direct-port
health: Steam A2S probes the game port, and a nonce-bound RakNet offline ping
probes the direct port. Both actual public paths responded from Dev; the prior
A2S-only direct-port check was invalid. The new published operator passed 82
GaaS tests including real loopback protocol checks. Runtime catalogue and CRD
schema are unchanged. The [upstream RakNet implementation](https://github.com/facebookarchive/RakNet/blob/master/Source/RakPeer.cpp#L4496-L4530)
documents the offline reply; no game session is opened by this check.


## Live private cycle and reconstruction status

The dedicated App dispatched typed intents, Argo applied them automatically,
and GaaS confirmed game/world/release and public Steam/RakNet routes. The first
protected stop saved and restored-verified the world. A separate read-only Restic
Job read the marker from that exact remote snapshot without a work-volume mount.
After cloud release, a new runtime pod reached Ready with the same world marker,
GameRoom identity, retained volume and hostname. The owner validation instance
is retained; no historical world is recreated. Lobby's
`validation/live-instance-cycle-20261129.json` records the final native-worker
completion, exact workflow receipts, independent cloud checks and limits.

Native Dev activation is the two non-secret flags in private `.runtime/app.env`,
loaded after verified App inputs by the declared service. Other private inputs
are preserved. A new rebuild defaults to disabled; restore the retained inputs
and revalidate before explicit activation. Status polling in the acceptance CLI
becomes read-only after native activation. The temporary setup companion is off.

Reproducibility answers:

- Rebuild from Git is documented with input recovery and dependency order in
  this runbook and `docs/rebuild.md`; no chat history is required.
- Inputs outside Git are PostgreSQL, world/gateway state, world keys and App/SSO
  keys. Their owning recovery procedures are linked above. The independent
  App-key vault copy is still unconfirmed and remains a precise production gap;
  the local protected key is retained on the backed-up home volume.
- Replayed UUID/request-bound intents and gateway operations are idempotent after
  partial failure or already-absent cloud resources. Unknown dispatches stay
  locked; operators preserve their receipts and retained volumes.
- Ownership remains application accounts/outbox, Git/Argo intent, GaaS world and
  workload, and Terraform gateway/DNS. Dependency order is explicit above.
- Verification uses bounded receipts, capabilities, exact reader permissions,
  game protocol responses and independent cloud counts without secret output.

A real Steam client and two-instance coexistence still need validation. Existing work volumes remain retained. The [staged recovery rollout](lobby-independent-recovery.md)
adds tested source for external manifests and disposable volumes, with activation
gates still disabled. Real PVC/new-node reassembly, enforced storage retention/quotas
and tenant isolation remain open items;
private Dev activation does not mark those complete.


The final native-worker stop exposed a short early-completion window while the
gateway still reported its preceding Ready state. Its historical receipt remains
unchanged. Lobby now requires Released or positive fresh healthy-peer proof,
including its active reservation and Running intent; missing/starting/degraded
peers do not count. The 44-test backend suite reproduces that window and the
shared-consumer case. A third complete live cycle after this app-only correction
was not run; the actual final cloud absence was independently verified and the
corrected native application reports the protected instance sleeping. No command
history was rewritten. See the [live receipt](lobby-acceptance-20261129.json).
