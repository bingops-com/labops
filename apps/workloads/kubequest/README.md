# KubeQuest on labprod

Private KubeQuest source: https://github.com/bingops-com/kubequest.
Argo reads the deployment-only snapshot under apps/workloads/kubequest/labprod/upstream in
LabOps and pins both GHCR images in apps/gitops/clusters/labprod/kubequest.yaml.
Public hostname kubequest.lab.bingo routes through Cloudflare to the retained cka/cka:80 Service.
The former cka.lab.bingo is retained only for an HTTPS 308 redirect.
Simulations are public; application OIDC protects /labs and all lab APIs.
Authentik owns public PKCE client kubequest and group kubequest-lab-users (initially bingops).

Two separate Recreate Deployments run web and the private controller.
The web talks to cka-controller:8443 using a dedicated cert-manager CA and
mutual TLS. Only the client CN cka-web is accepted. Certificates rotate
through mounted Secrets without a controller restart. Rollout wave 0 replaces
the old monolithic web Pod before wave 1 starts the retained singleton
controller; a global state lock also prevents simultaneous writers.
Only the controller mounts cka-controller-inputs and the retained controller PVC.
The external Secret is bootstrapped from backed-up retained-home credentials by
the KubeQuest helper; no plaintext secret is stored in either Git repository. This
external input has not yet been migrated into Bitwarden.

Before initial activation, stop and fence the retired Coder controller, adopt
its existing SQLite/Terraform state and write the migration marker. Never run
two independent states against the common image/pool/storage. The production
PVC is the sole active state owner; preserve retired private snapshots.
The [owning runbook](https://github.com/bingops-com/kubequest/blob/main/docs/production.md)
defines inputs, safe bootstrap, recovery and limitations. Local-path persistence
needs private retained-home snapshots for off-site recovery; no automatic
controller-volume off-site backup exists yet.

Verification: public /healthz returns 200; unauthenticated/spoofed lab APIs
return 401; /labs returns an ordinary 404 to unauthorized visitors;
/admin initiates Authentik SSO and admits only Bingops; private /healthz responds over the
mutually authenticated TLS endpoint. Positive login uses the learner's browser. Do not inspect secret
values, tokens or raw Terraform output in verification.

Private snapshots can be created with hacks/backup-kubequest-controller.py when no
lifecycle job is running. Hash-checked snapshots enter the existing daily
retained-home backup scope. This helper is operator-triggered, not a scheduled
controller-volume backup, and does not back up disposable guest disks.

## Product/domain cutover and recovery

Git owns the canonical DNS hostname, tunnel routes, new Authentik blueprint,
identity overlay and bounded redirect workload. `labprod/upstream` retains the
seven immutable release manifests and their checksums; `identity.patch.yaml`
changes the public web origin above that release. The staged domain cutover used `identity.patch.yaml` with the legacy provider.
The compatible source release now activates `canonical-sso.patch.yaml`; the
legacy patch is retained only for rollback. The wrapper must
survive subsequent calls to `hacks/package-kubequest-release.py`.

The Argo Application remains `cka-labprod` and the namespace remains `cka`.
Its canonical manifest is `apps/gitops/clusters/labprod/kubequest.yaml` and its
source path is `apps/workloads/kubequest/labprod`. Keeping the existing resource
identities prevents old-Application finalizers/pruning from deleting the web,
the singleton controller, the PVC or Secrets. Database schema/roles, existing
VM/state identities and current image pins are compatibility identities;
renaming the product never authorizes destroying or recreating them.

Deployment order, after explicit publication/deployment approval:

1. Publish and pin the reviewed source release implementing
   `KUBEQUEST_SSO_IDENTITY_ISSUER`, then the new Authentik blueprint. Wait for
   `kubequest` discovery and exact callback/group configuration. The mapping
   includes both `kubequest_labs` and legacy `cka_labs` for the pinned web release;
   both grant only the existing exact operator, never all signed-in users.
   Verify the old provider uses `sub_mode: hashed_user_id` and keep that exact
   mode for the new provider. The new source must derive the same actor ID from
   the original issuer namespace and subject while verifying real tokens against
   the new issuer. Otherwise shared-account binding and private-lab ownership
   would change. Do not repair this with a new account or a username-only link.
   Only after that compatible web image is published and pinned, replace the
   active `identity.patch.yaml` reference with `canonical-sso.patch.yaml` in
   Kustomize. Keep the legacy patch for rollback. The old pinned image may use
   the canonical public domain with the legacy provider, but must never receive
   the new issuer before this source update.
2. Add only `cloudflare_record.lab_tunnel_routes["kubequest.lab.bingo"]` using a
   fresh saved/reviewed Terraform plan and the existing protected state and
   credential inputs. Keep the old record. The plan must not replace the tunnel,
   modify mail DNS, change other records or delete resources. The owning
   [Cloudflare runbook](../../../docs/infrastructure/cloudflare.md) defines
   credential recovery and state reuse; the new isolated checkout has no second
   Terraform state.
3. Reconcile the existing `cka-labprod` Application to its new path. Root Argo
   may preserve an ignored child source path; inspect it and explicitly adopt
   the reviewed child manifest during the authorized rollout when necessary.
   Verify the rendered old resource IDs remain present. Never create a second
   Application/controller owner. Confirm the new web origin and the redirect
   Deployment are Ready before switching the tunnel hostnames.
4. Reconcile the tunnel: `kubequest.lab.bingo` goes to the existing web Service;
   `cka.lab.bingo` goes to `kubequest-redirect.cka.svc.cluster.local:80`.
   Verify canonical `/healthz`, sign-in location/callback, anonymous lab API
   rejection and the old hostname's 308 preserving path and query. Verify a
   real positive login through the user's browser; never print credentials.

The redirect reuses the already pinned web image's Node runtime with a read-only
filesystem, no credentials/PVC, dropped capabilities and no service-account token.
It never forwards cookies or accepts an alternate redirect origin. Browser
host-only cookies do not cross hostnames, so a fresh sign-in is expected. Existing
account IDs, progress, passwords and session encryption keys remain unchanged.
The old provider is retained during rollback/active-flow compatibility; no live
OIDC object is deleted by this change. Retain the already verified mail sender
until a new mail domain has separately been verified.

Git contains no new private prerequisite. Reuse existing Cloudflare inputs/state,
retained controller data/Secrets, account backups and the recovered encryption
key from the established private backup locations below. Re-running the cutover
is additive/idempotent and must never rotate a differing key. Rollback restores
the previous web origin/client/group and tunnel routes while retaining both DNS
records, provider objects and all data. No restore from an older identity dump
is needed. No SQL, PVC, VM or Terraform-state migration is part of this cutover.

## Private source and release manifests

KubeQuest code, scenario preparation and worked solutions stay in the private KubeQuest
repository. GitHub organization policy disables deploy keys, so Argo reads only
non-secret deployment manifests from the existing LabOps GitOps source. No new
Git credential, broad user PAT, policy relaxation or application secret is
required. CI publishes the two runtime images from the private source.
The existing `cka-web` and `cka-controller` GHCR packages are public and are
pulled anonymously. Repository privacy does not restrict access to image
contents, including controller preparation code. This release keeps those
packages; confidential image distribution requires new private packages and
durable registry pull credentials before changing the pinned image names.

For each release, run python3 hacks/package-kubequest-release.py --source /path/to/kubequest
--revision FULL_COMMIT_SHA, then pin both images to that same source commit in
the KubeQuest Application. The helper reads seven fixed deploy/ files from that exact
local Git object, never uncommitted files, fault injection or solutions. Review
the snapshot and release.json checksums, render Kustomize, and publish the
LabOps release only after CI/image publication succeeds. Re-running the helper
at the same commit is deterministic; it performs no cluster operations.

When a release changes both the upstream templates and Application image overrides,
prevent the two Argo reconciliations from mixing old images with new configuration.
During the explicitly authorized rollout, first verify no controller lifecycle job
or Argo sync is running, then temporarily set
`argocd.argoproj.io/skip-reconcile: "true"` on `labops-labprod` and `cka-labprod`.
This pauses reconciliation, while the existing workloads keep serving. Merge the
reviewed release, apply the child Application as one object with the merged Git
commit temporarily pinned as targetRevision and the reviewed image overrides.
Verify those pins, then resume and hard-refresh the parent `labops-labprod`
first. Keep the child paused until the parent reports the merged revision as
Synced and the live child still has both reviewed image overrides. Resuming
both together can let the parent's cached old manifest queue a stale image sync.
Only then resume and hard-refresh `cka-labprod`. The immutable child revision
prevents a cached branch lookup from mixing versions. After the rollout is
Healthy, apply the declared Application again to restore master and verify the
same release. The root respects that temporary revision. If a stale operation
is already running with old image overrides, terminate that operation before
retrying the declared release; `status.operationState.phase: Terminating` is
the cancellation transition on the existing Application, not a workload deletion.
Confirm the next operation's `syncResult.source.kustomize.images` and the actual
Deployment images match the reviewed release before accepting Healthy status.
Never commit or leave pause annotations as the steady state. If
publication fails before merge, remove both pauses against the unchanged source;
if it already merged, finish the compatible child-spec adoption before resuming.
This uses Argo's [documented reconciliation pause](https://argo-cd.readthedocs.io/en/stable/user-guide/skip_reconcile/)
and changes no workload ownership or persistent data.

When adopting this source from the earlier KubeQuest-repository Application, apply
the reviewed apps/gitops/clusters/labprod/kubequest.yaml once during the authorized
rollout. The root Application deliberately respects ignored targetRevision
fields, so it can preserve the old KubeQuest commit after the repository URL changes;
that commit does not exist in LabOps. The adoption sets targetRevision to the
declared master branch. Refresh KubeQuest comparison afterward, verify the new image
revisions, then wait for the rollout. Do not confuse an old healthy Pod with a
completed deployment. This adoption needs no PVC or guest VM operation.

The snapshot is generated release state committed to Git. Rebuild requires
only LabOps, the pinned published images, existing Authentik inputs and the
existing controller Secret/PVC recovery described above. The private KubeQuest source
is needed to develop a new release, not to reconcile the deployed manifests.
GitOps owns runtime configuration; KubeQuest owns application code and upstream
manifest templates. Compare release.json hashes before the image rollout and
verify health, source/image revisions and anonymous SSO rejection afterward.

Study accounts use the canonical Arcade directory and shared profile contract.
Recover Arcade through its [owning runbook](../arcade/README.md) before web
account/profile/progress access. CNPG owns cka_app and its generated password;
hacks/bootstrap-kubequest-study.py reconciles the web-only URI and trusted database
CA. On a fresh initialization, apply db/001-study.sql from the pinned KubeQuest source
with an operator connection, then the canonical/profile contracts as the arcade
owner, before activating web account access. Existing common backups restore
these contracts together; never rerun the historical source import.

Verified SSO always resolves to the same canonical study account before an old
password cookie is considered. Callback/session/logout retire that old cookie;
provider or profile outages cannot silently select another account. The SSO browser session uses encrypted PostgreSQL state after the account-services
migrations and recovered session key are activated. The first transition from
legacy memory sessions requires a new sign-in. SSO authorization remains mandatory
for VM operations; source and controller data stay retained. Public client/offline artifacts exclude the historical operator guide;
only legacy progress IDs remain. The source CI verifies those artifacts and the
SSO UX on the standalone server. The private source README owns the full UX and
privacy review; publisher/contact and retention/erasure prerequisites must be
completed before claiming full regulatory compliance.

## Live acceptance of the first three labs

The storage-dynamic, kubelet and dns-recovery acceptance protocol is owned by
the private source [lab qualification runbook](https://github.com/bingops-com/kubequest/blob/main/docs/lab-qualification.md).
It uses the already running singleton controller and only the explicitly
approved disposable VMIDs 700,710,720,721. Unknown or foreign reservations block
execution; no second Terraform/state writer is started. Do not equate the
offline tests or image publication with successful live acceptance.

The operator tool runs from the retained checkout and delegates authenticated
requests through the web pod's existing mTLS channel. Private grading and its
credentials stay in the controller. Criteria/source-hash receipts are written
with mode 0600 under that checkout's ignored `.runtime/lab-qualifications`, in
the existing daily home backup scope. Controller snapshots do not replace this
operator receipt backup. Git retains
the protocol and source revision; the existing controller inputs and PVC/state
recovery remain authoritative. Interrupted runs keep their reservation and use
the runbook's scoped, idempotent cleanup. Publish only a non-sensitive summary
after every required phase and VM cleanup succeeds.

The gateway reserves `192.168.10.180/24` with its existing MAC, as recorded in
[the static VLAN address plan](../../../docs/infrastructure/kubernetes-vlan-addresses.md).
The earlier `.22` conflict belongs to retained kubeadm VM 212; that VM is not
part of KubeQuest's disposable scope. Proxmox owns this static routed segment,
with no DHCP declared by its VLAN role. Git owns the reservation and private
source owns both cloud-init networking and the SSH target; no external router
change or new credential is needed. Restore the existing controller inputs and
state, check inventory/ARP and guest-agent address/key identity, then perform
the source-owned three-case acceptance. Published images alone do not establish
qualification. The three-case acceptance completed on 2026-12-14 on source/image revision
`8ca1c8bad4e591d66ab713bb388f33400f15847a`, including initial failure, SSH PTY,
owner denial, insufficient-repair rejection, functional repair, final grading
and exact-scope cleanup for every case. See the
[source-owned receipt](https://github.com/bingops-com/kubequest/blob/main/docs/lab-qualification-2026-12-14.md)
for source/image/receipt hashes and limits. Accounts/progress, shared Terraform
resources, retained PVC and legacy VM 212 are preserved; no reservation or
active lifecycle job remains. Private post-cleanup snapshot and criteria
receipts are in the retained-home backup scope. Existing interrupted receipts
remain separate and retained; other labs and the multicluster exam are not
qualified by this run.

The `diagnostics` batch completed on 2026-12-14 on runtime source
`3bd4a7f75bae06ebf4f1b602dee3a7712bffe726`: CrashLoop, observation of metrics and
previous container logs, and NetworkPolicy with local/external namespace
controls. All seven checks passed, including final normal grading and scoped
cleanup. The [source-owned report](https://github.com/bingops-com/kubequest/blob/main/docs/lab-qualification-diagnostics-2026-12-14.md)
retains source/image/receipt hashes and preservation evidence. There is no
reservation, active job or ephemeral Terraform instance left; accounts,
progress, retained PVC, shared resource identities and VM 212 are preserved.
Private post-cleanup snapshot and criteria receipts remain in retained-home
backup scope. Other labs and the exam are not qualified by this run.

The source-owned operator selects this fixed batch with `--batch diagnostics`
for offline plan, execution and cleanup, retaining the batch in its receipt.
Scope stays 700/710/720, plus 721 for NetworkPolicy. Runtime hash verification
includes the profiles and curriculum inputs; no second controller/state,
Secret or credential is introduced. Last recorded verification dates in the
catalog remain independent of learner completion and retain their tested
revisions. Final catalog publication changes only receipt metadata/Markdown;
its runtime asset bytes match the source received on VMs.

Drain, etcd restoration and upgrade each completed all seven live checks on
2026-12-15, including insufficient-repair rejection, normal final grading and
exact-scope cleanup. Drain retains its tested native revision `36dcb8b622a0c559503c8c924f4ebb112b4e34ab`;
etcd and upgrade retain `ccd3706b6dd3751b779d92c3b220027adb65f2a7`. The
[source-owned lifecycle report](https://github.com/bingops-com/kubequest/blob/main/docs/lab-qualification-lifecycle-2026-12-15.md)
records each case's source/image/operator/receipt hashes and limits. It combines
individually complete cases from separate receipts; interrupted attempts stay
interrupted, archived and explicitly cleaned. Catalog publication changes
metadata/docs and the operator helper; qualified native asset bytes remain
identical to the tested ccd3706 release. Nine cases now have dated historical
proofs, distinct from learner completion. Kubeadm and the exam remain pending.

The `--batch lifecycle` protocol retains the same owner-scoped controller and
VMID boundary: 700/710/720, plus 721 for drain and upgrade. Long corrections use
the existing SSH PTY with the command in foreground and only its heartbeat in
background; a real controlling-terminal test covers sudo/apt suspension. Public
console limits, credentials and Terraform ownership are unchanged. Explicit
`--start-at CASE` starts a new receipt for remaining cases and never credits
skipped cases; use exactly the same selection/run/revision for cleanup. Keep
private criteria receipts in the retained checkout's backed-up `.runtime`.

Etcd preparation uses the official 3.7.0 tool archive pinned by URL/SHA-256 in
the private source dependency lock, downloaded only in disposable guests over
existing HTTPS egress. Server/tool versions are checked before fault injection.
No containerd image mount/export, new credential or installation on labprod is
needed. Unavailable or mismatched artifacts fail before the fault and retain
the reservation for ordinary scoped cleanup. Git owns preparation and grading;
existing controller inputs/PVC/state recovery and private receipt backup remain
authoritative. After the run, accounts/progress, shared resource identities,
retained volume and legacy VM 212 are preserved; no reservation, active job or
session Terraform instance remains. A private post-cleanup snapshot is verified.

## Account-services release

The account-services release adds verified-email sign-in and recovery, public
pseudonymous gaming profiles, data-rights requests, bounded retention and encrypted
persistent SSO. Public profile DTOs exclude personal free-text fields and private labs.
Its [account-services runbook](https://github.com/bingops-com/kubequest/blob/main/docs/account-privacy.md)
owns activation order, additive 003/004 migrations, Resend sender/domain checks,
secret recovery and rotation, public privacy settings, erasure/restore procedures
and verification. It supersedes the memory-only/no-new-migration assumptions
above only when that release is activated.

The new web template consumes `cka/cka-account-services` and `cka/cka-privacy`;
the private input is bootstrapped by `hacks/bootstrap-kubequest-account-services.py`.
Run it with `--apply` after restoring the named Resend vault entry and the private
`.runtime/cka-account-services/session-key` from the retained-home backup.
A first activation generates that key with mode 0600. The helper creates only an
absent Secret, compares repeat runs privately and refuses a differing existing
Secret; never rotate it to work around a failed restore. Both this recovery file
and private logical rehearsal dumps belong to the established home backup scope.
The `bws` CLI must be installed; this activation used official CLI 2.1.0 on
Linux amd64 (binary SHA-256 `e6982cfac1094d9bbcc981101a277739b116da14cba9afb0bf556d1c2bf4153c`).
Recover the CLI through [Bitwarden’s official distribution](https://bitwarden.com/help/secrets-manager-cli/),
verify its published artifact checksum, and use `--bws /trusted/path/bws` to
select the reviewed binary without exposing the machine token. The helper reads only the existing
`argocd-system/bw-auth-token` and the named sending-key entry. The referenced Resend sending key is in the existing Bitwarden
project; the dedicated SSO encryption key remains a recovery prerequisite.
The owner verified the `cka.lab.bingo` sender domain; a Resend simulator send
from `accounts@cka.lab.bingo` was accepted on 2026-11-09. The sending key and separate retained session key were bootstrapped for this
release; values are never placed in the deployment snapshot. Migrations 003/004 add confirmation and email recovery; 004
gates existing unverified KubeQuest accounts, so deploy working mail first.
The owning runbook also records the separate Games offline-code cutover gap. Do not grant the application a broader Resend management
key merely to list domains. Its privacy CronJob starts suspended pending review.
For SQL activation, create a completed CNPG plugin Backup of arcade-postgresql,
then run `hacks/migrate-kubequest-account-services.py --source /path/to/kubequest --revision SHA
--backup NAME --target rehearsal --apply`. It restores an actual private logical
snapshot with its actual ACLs into a disposable loopback PostgreSQL, restores
the observed ownership of the three legacy 002 objects, applies 002/003/004 twice
and checks account/progress preservation. The legacy policy table and its two
functions may belong to postgres from the historical reset activation. The
transaction adopts only those exact objects into arcade, rejects any unexpected
owner, and then executes the application migrations as arcade. It also verifies
that cka_app can no longer execute either offline recovery capability. A private receipt records this source and
backup. With the same parameters and `--target production --apply`, it checks
that backup is completed/recent and atomically applies the same immutable SQL
as arcade, with short lock/statement timeouts and preservation guards. It never
executes reset-progress.sql, deletes a shared account or starts a lab VM.
Rollback retains additive tables and must not use a stale identity restore.
The privacy CronJob stays suspended; new registration stays closed while the
real legal configuration is missing. Existing accounts can verify an email and
use mail recovery independently. No DNS or backup-retention change is involved. The retained historical account copies
also belong in the operator's erasure/restore inventory.

Reconstruction checks for this release: Git supplies code, immutable SQL and
bootstrap helpers; the Resend value comes from the named vault entry and the
session key from retained-home backup, independently of PostgreSQL. Repeated
bootstrap compares privately and never silently rotates; repeated migration is
transactional and preserves accounts/progress. KubeQuest owns application/SQL,
LabOps owns input recovery, canonical backup and GitOps rollout. Verification
uses completed-backup status, a restored-data rehearsal receipt, schema flags,
exact image/source revisions and public health/access rejection, without secrets.
