# Full infrastructure rebuild

## Ownership

- Terraform owns Proxmox networking, Cloudflare, Tailscale DNS and `labmgmt`.
- CAPI on `labmgmt` owns the sole workload cluster `labprod`.
- Argo CD owns all platform services and workloads on `labprod`.
- Bitwarden owns plaintext application credentials; Git owns their mappings.

## Standalone development VM migration

The standalone development environment is VM 160, owned by
[`terraform/dev-vm`](../terraform/dev-vm/README.md), with native services in
`ansible/roles/dev_vm` and pinned tools in `environments/dev-vm`. SSH and the
portal use `dev.lab.bingo` (`100.65.212.7`) through Tailscale. CAPI and
`terraform/proxmox` do not own this VM or its dedicated disk.

The owning runbook records migration acceptance, recovery evidence and the
completed retirement of `coder` and `coder-workspaces`, including their old
live volumes. Do not recreate either namespace during a production rebuild.
Coder image builds and dependency updates are disabled. Restore existing
Terraform states and credentials before planning an existing component. The VM
is the sole operator Terraform runner; the GaaS gateway remains owned by its
protected Kubernetes backend, never the retired local gateway state.

Rebuild order: Proxmox/VLAN 10 → Debian VM → guest-agent Tailscale enrollment →
Ansible/native services → private DNS/SSO → encrypted data and full-system
restoration → acceptance. Bitwarden owns the independent Restic password,
Cloudflare DNS-01 and bucket-scoped R2 credentials. Git contains their recovery
identifiers and the recovery helper, never their values.

Retain the recovered Coder home, Git bundles, previous VM archives and old R2
file/database archives. Shared buckets, provider credentials and operators are
outside Coder retirement. GaaS is already suspended with its ephemeral gateway
VM/IP/DNS released; development recovery must not recreate that gateway.
After restoring project files, reconcile their working copies with the current
default branches using the [VM project-reconciliation procedure](../terraform/dev-vm/README.md#project-reconciliation-after-migration).
The named archive branches preserve old drafts; they must not be deployed as
the active Coder, CKA or GaaS configuration.

## Inputs outside Git

Required recoverable inputs are the Proxmox Terraform and CAPMOX API tokens,
the Tailscale OAuth client, the Cloudflare infrastructure and cert-manager
tokens, the generated tunnel credential, one R2 S3 key restricted to
`bingops-cnpg-labprod`, one R2 S3 key restricted to `bingops-pz-labprod`, the
Project Zomboid Restic repository password, and the `labprod` Bitwarden machine
token. The `bingops` Authentik password is also external to Git and belongs in
the operator's password manager; the Bitwarden-delivered Authentik bootstrap
credential is its recovery source after an empty-database rebuild. Keep all
these inputs in the owning password manager or ignored credential file and
rotate them at their provider if lost. Terraform state, kubeconfigs and Talos
configs are sensitive generated state, not documentation.

## Credential observability (GitHub CI)

CredGraph reporting is owned by GitHub Actions and independent of cluster
bootstrap. All events, including `master`, default to report-only. Restore the
Git-reviewed configuration and pinned source; optional reader/webhook credentials
and the owner-managed PR setting have their minimum access and recovery in the
[credential-observability runbook](credgraph.md). PR publication and Discord each
require a separate explicit manual opt-in. Only aggregate counts may be public;
real inventory, grants and detailed findings stay private and are never uploaded
as public artifacts. UNKNOWN is coverage, not a confirmed issue or an all-clear.
Nothing here authorizes merge or real credential rotation.

## Dependency order

Before reconciling Hermes Agent, restore local-path storage and the Argo
project/root. Recover its Discord token and rclone crypt password from the
`labprod` Bitwarden project, reuse the bucket credentials and recover its
`hermes-files/` encrypted snapshot before reactivating a populated instance.
Commissioning declares one replica and daily backups. For recovery of populated
state, declare zero replicas and suspend backups first; restore the volume before
reactivation. A fresh Pod may require an owner-approved device login. The
[Hermes runbook](../apps/workloads/hermes/README.md) and its SETUP procedure own
the Discord IDs, OAuth approval, read-only observer, activation order and restore
acceptance. The PVC alone is not an off-site backup.

For production Discord notifications, restore the dedicated Bitwarden
`hermes_alerts_relay_token` to both Hermes and monitoring before switching
Alertmanager's receivers. Verify the internal authenticated intake and bot first;
do not remove a working notification route during bootstrap. The operational
repair identity and namespace Roles are generated from `production.remediation`.
Hermes uses its Pod-bound observer identity to issue an unbound fifteen-minute
executor token, held only in memory, after an exact owner-click grant; there is no separate token value to recover or GitHub write
credential to configure for these operational repairs. The
[production notification runbook](../apps/workloads/hermes/PRODUCTION.md) owns
credential recovery/rotation, owner-click authorization, repair policy and cutover order.
Hermes notification checkpoints and receipt timestamps are generated SQLite state,
covered by its encrypted backup; no new external input is needed. Restore the
Hermes ServiceMonitor plus observability-config's operational rules/dashboard to
monitor the notification queue and backup freshness. See the
[observability runbook](infrastructure/observability.md#operational-coverage-and-freshness).
Production Discord now shares one `alertes` destination in the generated LabOps
category, while the existing `labops-status` key keeps its daily card under the
visible name `status`. The production worker waits for the briefing worker's
persisted category ID, preventing duplicate category creation on a fresh install.
Its generated channel/thread identities are restored from SQLite or recovered
by bot markers. Explicit legacy IDs only identify migration inputs: missing old
channels/categories on a clean server are not prerequisites. The old production/archive
category and its three historical channels are explicitly retired through
`production.archive.remove: true`. Retain those exact migration IDs when restoring
an old snapshot, so the obsolete archive is not recreated. Active Discord channel
and incident identities remain persisted; deleted legacy Discord history cannot
be recovered from the Hermes SQLite backup.
See PRODUCTION.md for replay, scope checks and owner-only critical mentions.
The Git-owned `discord.retired_channels` list intentionally removes the exact
former ai-news, devops-news and cka-training channels after verifying their managed
identity; fresh reconstruction omits them. Their old IDs are deletion tombstones,
not prerequisites for creating the replacement trends channel. Its channel/message
IDs are generated and recovered by the existing SQLite/Discord-marker mechanism.
The generated extension ConfigMap explicitly opts into Argo server-side apply;
its code exceeds the 256 KiB annotation limit of client-side last-applied state.
Do not remove that annotation or introduce a client-side apply recovery command
for this object. The render check verifies this contract before deployment.
Grafana's init-only dashboard loading is paired with a Git-owned dashboard digest
in its Pod annotations, validated by the observability check; dashboard changes
therefore trigger a declarative rollout without requiring a remembered restart.
For a stale GAAS state backup lock, use the operator-only recovery procedure in
[the GAAS runbook](../apps/workloads/gaas/production/README.md#récupération-dun-verrou-de-sauvegarde).
Its helper uses the existing Bitwarden-backed R2 inputs; never bypass active
clients, restore a backend implicitly or enable agent access to backup credentials.
For the owner-selected software update workflow, restore the dedicated GitHub
App key or Actions PAT through Bitwarden before enabling dispatch. This is separate
from Codex OAuth and incident repairs; see [the update runbook](../apps/workloads/hermes/UPDATES.md). The update selector
re-reads the immutable Git pins and verifies published same-major upstream releases,
independently of the model's daily news selection. Those public lookups require no
new credential. A same Git version, an older proposal, a major migration and an
upstream lookup failure have separate states; only the dedicated Actions connection
can dispatch the owner-selected workflow. Rebuilding the bot does not authorize or
replay a software upgrade.

The Trends radar reuses the main Store's `trend_observations` table. Restore it
before reconciling the native `labops-radar:sample` no-agent schedule, with the
Git-owned script mounted read-only under `scripts/labops-trends`. Its public
hourly counters need no new credential; expanded daily search uses the existing
Hermes web provider and fails explicitly when unavailable. No PostgreSQL or
Kubernetes CronJob is added. A fresh database rebuilds its measurement history;
it cannot claim acceleration before enough elapsed observations. See the
[Trends runbook](../apps/workloads/hermes/TRENDS.md) for limits and pause/recovery.

For optional Spotify authorization, restore the latest grant/rotation from the
encrypted Hermes PVC snapshot before starting one replica. The hosted callback
uses the existing `lab.bingo` DNS/tunnel and an exact-path LAN Ingress with its
cert-manager certificate. Restore its Hermes Service/listener before the tunnel
route; no new tunnel, DNS or bot Kubernetes Secret permission is needed. The
alternative local-consent mode also needs its Bitwarden seed and UUID mapping.
The Spotify owner must register the hosted redirect URI and approve consent;
expired or revoked grants require consent again. Follow
[the Spotify runbook](../apps/workloads/hermes/SPOTIFY.md). Missing Spotify
authorization does not block Discord notifications or the other briefings.

The daily music board uses the same grant and PVC, with its own
`integrations/spotify/music.sqlite3` state. Restore this database with the OAuth
cache and remount the Git-owned code read-only under `scripts/labops-music`
before enabling the native `no_agent` cron. Credentials rotate under a shared
process lock; lock files are disposable. No extra API secret or model access to
music metadata is required. See [the music runbook](../apps/workloads/hermes/MUSIC.md).

For the personal inbox, restore `inbox/state.sqlite3` together with the main
Hermes Store before enabling capture; it contains texts, completion state,
reminders and the delivery outbox. Remount Git-owned code under
`scripts/labops-inbox` before the native no-agent reminder tick. Missing one-shot
classification jobs can be retried from Discord without losing captured text.
No additional credential is required; see [the inbox runbook](../apps/workloads/hermes/INBOX.md).
The personal app-ideas briefing uses the existing main Store and public sources only;
its ownership and source limitations are in [IDEAS.md](../apps/workloads/hermes/IDEAS.md).


1. Restore operator credentials, Proxmox networking and Tailscale routing.
2. Recreate Terraform-owned `labmgmt`; verify Talos and Kubernetes APIs.
3. Initialize pinned CAPI providers and create `labprod`.
   Capacity targets and non-destructive resizing of existing VMs are documented
   in [the capacity runbook](cluster-capacity.md). `labmgmt` has 8 GiB and
   `labprod` has 64 GiB with a 500 GiB `local-lvm` disk. Preserve the workload
   control plane with its declared `OnDelete` upgrade strategy.
4. Install local clients, then bootstrap Argo CD and its production root.
5. Inject the `labprod` Bitwarden machine token into the bootstrap namespaces
   and wait for mappings. Workload token synchronizers, including Project
   Zomboid, then create their namespace-local copy automatically.
6. Apply reviewed Cloudflare DNS, tunnel and the production R2 buckets.
   For `www.corentinguyon.com` and the apex redirect, reconcile the portfolio's
   Caddy configuration and tunnel routes before publishing its two DNS records;
   follow the [portfolio runbook](../apps/workloads/portfolio/README.md).
7. Reconcile storage, CloudNativePG and Barman Cloud; verify backup and restore.
8. Reconcile Authentik, observability and workloads; verify Synced/Healthy.
   After an empty Authentik database initialization, use the bootstrap account
   to set or reset the password of the blueprint-owned `bingops` identity, then
   verify that `bingops` is the sole member of every relying-application
   privileged group. Store the password only in the operator's password
   manager; the reset is safe to repeat after a partial failure.
   RomM's OIDC client is public PKCE and adds no external credential. Its CNPG
   archive and the ROM stack file backup reuse the existing bucket-scoped R2
   key. Restore `rom-data` from `rom-files/current`, then restore the database
   from the documented Barman generation. See `apps/workloads/rom/README.md`.
   RomM and the restricted one-click catalogue are published. The catalogue
   route is `rom-requests.lab.bingo`, its Authentik proxy is open to every
   authenticated identity. It uses the ROM Hub code and generated plugin state
   from the pinned ROMarr image, while keeping source URLs server-side. ROMarr,
   Prowlarr and qBittorrent remain internal ClusterIP services. RomM's filesystem watcher
   imports completed downloads without a Client API Token or manual scan. A PostSync Job
   idempotently installs the curated homebrew/freeware ROM Hub plugins; their
   generated state is stored on the R2-backed `rom-data` PVC.
   RomM's enabled metadata providers are separate from that download catalogue.
   Before reconciling RomM, recover its ScreenScraper account username and
   password from the two Bitwarden secrets referenced by the `labprod` overlay.
   The namespace token bootstrap must precede their Bitwarden mapping. The
   [ROM runbook](../apps/workloads/rom/README.md#screenscraper-credentials)
   owns account creation, recovery, rotation and safe provider verification.
   Wait for the PostSync LaunchBox import into its disposable Valkey cache;
   repeat a full ROM application sync after an independent cache loss, as documented in
   `apps/workloads/rom/README.md`.
   The completed blue/green migration left `rom` as the automated production
   stack. The former `romm-labprod` Application, namespace and local volumes
   were retired after explicit confirmation; R2 and Barman remain the recovery
   sources documented in `apps/workloads/rom/README.md`.
   Slots depends on the public `bingops-com/slots` repository and its public
   GHCR image. Reconcile it only after the image tag pinned in
   `apps/workloads/slots/clusters/labprod/values.yaml` exists. Its PostgreSQL
   data now lives in the common Arcade database. Restore Arcade before Slots
   and Games, and verify common WAL archival and a completed backup before
   opening ranked play. `slots/` and `games/` are frozen historical archives. See `apps/workloads/slots/README.md`.
   Games follows the automatic synchronization policy of every active
   Application. Recover its bucket-scoped R2 key from Bitwarden and publish the
   pinned Games commit image before reconciling its production declaration.
   Reconcile Authentik's `games-admin` blueprint after the existing `bingops`
   identity, then verify its strict Games callback and dedicated `games-admins`
   group. The public PKCE client needs no additional secret. Review the declared
   Cloudflare TCP/443 egress peers before enabling administrator access.
   For a Games upgrade, merge Games and wait for image publication before
   finalizing its LabOps deployment PR. The `Published Games release` check
   verifies that chart/image pins match a merged commit with a public Linux/amd64
   image. Candidate pins in a draft PR are not a published release. The owning
   runbook documents the repeatable read-only check and schema-compatible rollback.
   Accounts use pseudonyms, passwords and offline single-use recovery codes;
   no SMTP, SMS, mail DNS or Postfix deployment is needed. Recovery-code hashes
   live in PostgreSQL and follow the same backup/restore lifecycle as accounts.
   Network isolation remains a separate acceptance requirement. The current
   Flannel installation has no policy controller; review its addition separately
   before relying on isolation. Automatic sync does not demonstrate enforcement.
   Verify recovery
   codes, backup and isolated restore before public use. Existing accounts
   create their own codes from “Mon compte” using their current password.
   Ownership and repeatable setup: `apps/workloads/games/README.md`.
   Common Games/Slots accounts use the GitOps-owned Arcade cluster.
   The migration keeps the original clusters while introducing
   `games/arcade-postgresql` and the `arcade` R2 prefix. The canonical account policy retains the earliest
   creation time, then smallest ID for duplicate usernames. CKA profiles and
   verified SSO mappings live in the same backup; all services use one directory.
   Reapply the idempotent canonical/profile contracts as the arcade owner after
   restoring the common backup; never repeat the historical source import. Ownership, maintenance write freeze, generated
   credential recovery and the recovery overlay are in
   `apps/workloads/arcade/README.md`. Never enable shared mode before the common
   database is restored/prepared, or retire source storage during a cutover.
   Legacy Games/Slots Clusters are now tracked by first-party retained manifests,
   hibernated with schedules suspended and chart CNPG disabled. Before an empty
   rebuild, exclude these retained Clusters until an explicit historical restore
   is approved; do not initialize empty sources over their existing archives.
   See [backup lifecycle](backup-lifecycle.md) for ownership and verification.
   Ghost is retired. Its `ghost-labprod` Application reconciles only retained
   hibernated PostgreSQL data, suspended backup schedule and credentials from
   LabOps; it does not
   fetch the private `bingops-com/ghost` repository or its image. Do not
   redeploy the game during a rebuild. Restore existing accounts from the
   `ghost-postgresql-g1` R2 archive before reconciling a replacement cluster;
   see `apps/workloads/ghost/README.md` for the restore gate and ownership.

   Restore the public static blog from its pinned GHCR artifact after the
   shared Cloudflare DNS/tunnel and credential are ready. `blog-labprod` owns
   `blog` in namespace `bingops`, matching the existing tunnel destination.
   It needs no database, PVC, application secret or SSO; reconcile Gatus and
   Status afterward. Artifact/source recovery limits and safe verification
   are documented in [the blog runbook](../apps/workloads/blog/README.md).
   If Actions cannot publish the existing GHCR package, that runbook also owns
   the operator fallback using the retained Caddy base and a clean frontend
   build; no additional cluster secret or hosting resource is needed.

9. Reconcile the private DNS zone `lab.bingo`, Gatus and the LabOps Portal;
   verify `https://portal.lab.bingo` through LAN or Tailscale without publishing it
   through the public Cloudflare Tunnel. The portal image is built from
   `docker/portal`, which clones the `master` branch of `bingops-com/portal`;
   that repository, its public GHCR image and the dispatch token are external
   prerequisites listed in `docker/portal/README.md`. The layout saved from
   the browser lives only on the `portal-data` PVC and is not restored: the
   portal starts from `apps/workloads/portal/base/portal.yaml`. Reconcile the
   stateless `hub-labprod` directory at the public `https://lab.bingo` apex:
   its entire content and fonts are ConfigMaps from Git, with no database,
   application secret or PVC. Terraform owns only its public apex CNAME;
   the Cloudflare Tunnel routes it to `hub.hub.svc.cluster.local:80`, never
   the private portal. See [the hub runbook](../apps/workloads/hub/README.md)
   for private DNS, TLS and cutover verification. The public
   status page `https://status.lab.bingo` follows Gatus, which it reads
   in-cluster: its image is built from `docker/status` with the external
   prerequisites listed in `docker/status/README.md`, its DNS record comes
   from `terraform/cloudflare` and its route from the Cloudflare Tunnel
   values. Its history lives only on the `status-data` PVC and is not
   restored: after a rebuild the page starts again without past days. If an
   existing unreadable history prevents startup, use the authorized quarantine
   procedure in `apps/workloads/status/README.md` before verifying availability.
   If the workload is healthy but its public name returns `NXDOMAIN`, use the
   Terraform DNS recovery procedure in `docs/infrastructure/cloudflare.md`;
   reconciling the tunnel Application does not create DNS records.
   Reconcile `converter-labprod` for `https://convert.lab.bingo` after the
   shared ingress/certificates, tunnel and Authentik identity/outpost. The tracked
   owner-only ConvertX forward-auth provider must reconcile before access works.
   ConvertX and LibreOffice perform DOCX-to-PDF conversion on LabOps; temporary
   uploads, results and job metadata need no database/PVC/backup restore.
   Recreate its one Terraform-owned CNAME using canonical state and protected
   operator inputs only if absent. See [the converter runbook](../apps/workloads/converter/README.md)
   for image pins, idempotent reconstruction and safe functional checks.
   The native development VM is reconstructed independently using the
   [VM runbook](../terraform/dev-vm/README.md). Restore operator projects,
   personal tool sessions and reconciled Terraform states from the encrypted
   data repository. Keep newer VM work intact when restoring older Coder
   archives; stage differing source work separately and import its Git refs
   under a recovery namespace. Never overwrite active Codex SQLite databases.
   Verify tailnet-only SSH, owner SSO, HTTP/WebSocket previews, gallery access,
   backup restoration and the full VM checkpoint before resuming operations.
   Historical Coder manifests remain only for isolated archive recovery through
   the [archived Coder runbook](../apps/workloads/coder/README.md); they are not
   part of the production rebuild order.
10. Create the bucket-scoped Project Zomboid R2 token in Bitwarden, reconcile
    its mappings and the workload, then verify a Restic snapshot and a
    disposable restore before retiring the Build 41 VM.

For total VM-disk loss, follow the Proxmox recovery procedure. Never replace
`labmgmt` while it owns `labprod` unless CAPI objects have first been moved.

## Retirement of the former test environment

Retire in this order: confirm the test database backup retention decision,
delete the `labtest` CAPI Cluster while `labmgmt` is available, verify VM 152
and CAPI objects are gone, empty `bingops-cnpg-labtest` with the explicitly
destructive procedure in the [Cloudflare runbook](infrastructure/cloudflare.md),
apply a new reviewed Cloudflare plan to remove the bucket, and apply the
reviewed Tailscale DNS plan to remove `test.lab.bingo`. Remove obsolete
Bitwarden and external R2 credentials only after all consumers are gone.

The operations are idempotent when an already-absent cluster, DNS route or
bucket is treated as absent. Safe verification is based on resource existence,
node readiness and Argo CD health; never print state, kubeconfigs or Secrets.

## AFFiNE Notes

Reconcile the `affine-labprod` Application after CNPG/Barman, Bitwarden and
Authentik. Restore the paired database and configuration/files before enabling
the server and its daily archive job; retain the old data until the isolated
restore check and OIDC acceptance pass. The [AFFiNE runbook](../apps/workloads/affine/README.md)
owns reconstruction order, generated inputs, 14-day retention and recovery.

## KubeQuest training

For the prepared account-services release, also follow the owning
[account-services runbook](https://github.com/bingops-com/kubequest/blob/main/docs/account-privacy.md).
Recover its reviewed 003/004 privacy/email schema, Resend sending-only key, verified sender
and the separate SSO key from the backed-up retained-home file using
`hacks/bootstrap-kubequest-account-services.py --apply` before activating durable SSO.
Use the owning migration helper with a completed canonical Backup and restored
logical-data rehearsal receipt; never run the progress reset as part of recovery.
004 requires existing KubeQuest accounts to verify an email; restore delivery
before activating that gate. The runbook owns the common-service recovery limits.
Reconcile the reviewed privacy configuration, activate maintenance only after a
safe preview, and reapply completed erasures when restoring old account backups.
The local preparation is not evidence that this release has been deployed;
the pinned LabOps image/snapshot remains the deployed source of truth.

The private KubeQuest source is bingops-com/kubequest. Existing image coordinates
are retained for compatibility. Argo reads the deployment-only snapshot under
apps/workloads/kubequest/labprod/upstream and its identity overlay from LabOps,
with image pins and source checksums documented by its README. No private Git
credential is required for reconciliation. Apply the Authentik KubeQuest
blueprint and DNS/tunnel declaration, bootstrap the private controller input
Secret, then adopt the retired Coder Terraform/SQLite state before enabling
the controller. The retained PVC is the sole production writer. Recovery,
credential rotation and current limitations are documented in the KubeQuest
[production runbook](https://github.com/bingops-com/kubequest/blob/main/docs/production.md).
Rebuild the public origin as `kubequest.lab.bingo`, with the old hostname redirected
only after new DNS, Authentik discovery, web health and authorization pass. Follow
the additive migration order in the owning runbook; preserve `cka-labprod`, its
namespace/PVC, existing database roles and the independently recovered session key.
No data deletion, second controller owner or stale identity restore is involved.

Recover the common Arcade identities and cka.progress schema before enabling
account login/progress, then reconcile the generated cka_app credential with
hacks/bootstrap-kubequest-study.py. cert-manager owns the dedicated controller TLS
CA and certificates; deploy web wave 0 before singleton controller wave 1.
Public simulations must stay usable without SSO; all real-lab APIs require SSO.

Live lab acceptance uses the source-owned qualification protocol linked by the
[KubeQuest runbook](../apps/workloads/kubequest/README.md#live-acceptance-of-the-first-three-labs).
Its operator-generated criteria receipts stay in the retained checkout's
private `.runtime` backup scope separately from normal controller snapshots;
existing pod mTLS is reused without an additional credential or state owner. The
gateway's exclusive static reservation is recorded in the
[VLAN address plan](infrastructure/kubernetes-vlan-addresses.md); retain the
legacy kubeadm addresses and verify inventory/ARP plus guest-agent SSH identity
before qualification. This uses the existing Proxmox VLAN router and adds no
external DHCP credential or router recovery dependency. Etcd recovery preparation
uses the official tool archive URL/SHA-256 from the private source dependency
lock, downloaded only inside the disposable guest over HTTPS. Restore source
and ordinary controller inputs first; version/hash failures stop before fault
injection and use the owning runbook's explicit receipt selection and cleanup.

## Gaming and Portal release ownership

The [production gaming runbook](../apps/workloads/gaas/production/README.md)
owns the `gaming` operator, GameRoom intent and protected `gaming-state` backend.
Recover its encrypted state before enabling cloud workers; an empty backend is
never an adoption shortcut. Bitwarden namespace synchronizers recover provider,
R2 and game credentials. Git retains the original gateway public key and
immutable game/runtime catalogue. World PVCs and the protected backend survive
server removal. Public IPv4 survives only in retained mode; ephemeral mode
withdraws DNS, drains its cache and removes all gateway cloud resources. A
subsequent start allocates a fresh address and updates the stable hostname.
Restore state matching the selected policy and actual cloud inventory; never
try to resurrect a released IP from a historical retained-state bundle. The legacy `pz-bingops` instance is retired. Do not restore or recreate its
world/PVCs from historical handoff files. Follow the
[retirement procedure](../apps/workloads/gaas/production/retirement-pz-bingops.md);
new per-user instances are owned by Lobby.

For Lobby deletion/independent recovery, follow the [staged protocol runbook](../apps/workloads/gaas/production/lobby-independent-recovery.md).
Keep both recovery/deletion gates disabled during bootstrap. Preserve prior immutable
release descriptors and retained worlds; r2 is a new opt-in protocol. Recover the
parent storage key/password version, instance key archives, external manifests and
gateway state before authorizing any workload removal. A Running or unknown previous
writer requires explicit exclusion; missing archives never authorize a new empty world.
The runbook defines idempotency, exact disposable acceptance and safe verification.

For Lobby, follow the [activation and recovery order](../apps/workloads/gaas/production/lobby-activation.md):
recover application PostgreSQL, permanent world/game keys or their verified
archives, and the existing gateway state before enabling creations. Promote
protocol-2 images/CRD and a new immutable release key, then the typed workflow
and SYSTEM reader Role. Verify DNS wildcard/zone permissions and the externally
owned Tailscale NodePort ACL. Only then enable the broker/profile and finally
the application flags after its dedicated GitHub App is privately restored.
No legacy shared world is seeded. The [Cloudflare stack runbook](../terraform/cloudflare/README.md)
retains canonical local-state ownership for the wildcard CNAME; GaaS alone owns
the root A record and its ephemeral release. Keys, the App private key and the correct
Bitwarden master-password version cannot be reconstructed from Git alone.
Native Lobby Dev loads its private activation override last from `.runtime/app.env`.
Restore that file only with its corresponding reviewed environment, or leave the
default-false flags until App/capabilities/world recovery are revalidated. The
[dated private-cycle receipt](../apps/workloads/gaas/production/lobby-acceptance-20261129.json)
records live evidence and the remaining App-key vault/isolation/quota/reassembly gaps.

Portal publication now pins a full source SHA in `docker/portal/source.txt`.
`portal-release.yml` uses its own repository token, smoke-tests the image and
promotes a digest in Git; the old cross-repository PAT/dispatch is retired.
The owner GitHub workflow is sufficient for game start/stop without a new secret.
A dedicated GitHub App key is optional for integrated Portal writes/version PRs;
recover it from Bitwarden if that mode has been configured. Preserve existing
OIDC settings and the Portal session/layout PVC when changing images.

The [dated gaming acceptance environment](../apps/workloads/gaas/acceptance/README.md)
is retired independently: its controller/cloud gate are disabled and its Argo
Application is manual on the main branch. Its disposable cloud resources may
be absent while test worlds, R2 artifacts and the protected empty test backend
remain retained. Do not bootstrap the obsolete feature-branch controller during
a production rebuild. Recover test state through its own runbook only.

## Temporary homelab stability setting

Reapply the reviewed [homelab CPU stability role](host-stability.md) on this
Ryzen 5950X host before starting guests. It is a reversible boost limitation
for the ongoing Machine Check investigation, not a confirmed hardware repair.

### Retraits et corrections Hermes du 30 décembre 2026

La reconstruction de Hermes suit [son README](../apps/workloads/hermes/README.md)
et [PRODUCTION.md](../apps/workloads/hermes/PRODUCTION.md). Daily briefing ne doit
recréer que trends et tech-discovery. Les tombstones des cinq salons retirés et
les workers désactivés sont dans briefings.yaml ; ne pas réactiver les anciens
crons à partir d'une sauvegarde. Les anciens Secrets/consentements Spotify ne
sont pas des prérequis du bot actif. La route de callback et son Service/Ingress
sont retirés. Les archives SQLite restent couvertes par le backup Hermes.

Les reprises des sauvegardes GameRoom utilisent les mêmes leases R2 du broker,
y compris AWS_SESSION_TOKEN ; aucune nouvelle clé parent n'est distribuée.
Les permissions sont générées depuis la politique Hermes et les actions restent
liées au clic propriétaire, aux UID et aux générations. Déployer l'image GaaS
corrigée puis le bot et vérifier les reçus de sauvegarde et l'état Alertmanager.

## Temporary image handoff

Reconcile `images-labprod` only after Authentik's owner/outpost, DNS/Tunnel and
cert-manager. Source and hashed runtime ConfigMaps live in Git. Its retained
local-path PVC contains disposable originals and a co-located SQLite lease
index, not an account database; there is no new credential or R2 archive.
A lost volume invalidates links and requires re-upload. Never restore only the
index. See [Images](../apps/workloads/images/README.md) for reconstruction order,
canonical DNS-state use, expiry, scoped rollback and credential-free acceptance.
