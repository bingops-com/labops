# GitOps application delivery

There is one workload environment, `labprod`. Every application has one
production overlay at `apps/workloads/<app>/clusters/labprod` and one Argo CD
Application at `apps/gitops/clusters/labprod/<app>.yaml`.

## Synchronization policy

All active Applications and the bootstrap root declare `automated.prune: true`
and `automated.selfHeal: true`. Argo applies reviewed desired-state changes from
`master`, corrects drift and prunes resources removed from the declared state.
Declare the same policy when adding an Application to the active root. Dormant
manifests excluded from its Kustomization are not activated by this policy.

The "last sync" timestamp records an applied operation, not the latest Git
comparison. It can remain old while an application is Synced and Healthy. A
failed sync or a comparison error still needs diagnosis; automatic mode does
not establish backup, SSO or isolation acceptance.

Merging an application repository alone does not advance pinned LabOps images
or chart commits. Publish first, then update the paired pins in a reviewed
LabOps PR. Restore/cutover procedures must suspend automatic synchronization
through a reviewed change to the affected Application declaration before
temporary changes, then restore the policy after recovered state is ready.
Disabling only a live child Application is insufficient: the root's self-healing
would restore the declaration from Git.

## Application acceptance gate

Every new application must classify its database, authentication and durable
data before it is considered complete. "Not applicable" is valid only with a
short rationale in the application's README; do not add a database, login or
backup to a stateless service merely to satisfy the checklist.

| Concern | Required implementation | Post-reconciliation evidence |
| --- | --- | --- |
| Relational database | Use a CloudNativePG `Cluster`; consume its generated application credential rather than an in-chart database. | The application connects successfully through the CNPG read/write Service and the `Cluster` reports ready. |
| Database backup | Declare a Barman Cloud `ObjectStore` and `ScheduledBackup` targeting a unique prefix in `s3://bingops-cnpg-labprod`. Reuse the namespace-local, Bitwarden-delivered bucket credential. | A completed `Backup` exists and the CNPG/Barman status reports successful WAL archival without displaying Secret data. |
| Interactive or privileged access | Declare the Authentik provider, application and a dedicated privileged group in the tracked blueprint. Public, read-only or non-HTTP services may document why SSO is not applicable. | OIDC discovery and login work through trusted HTTPS. |
| Administrator assignment | Map the application's administrator role only to its privileged Authentik group. The group must contain only `bingops` (`therealbingops@gmail.com`). Disable or account for local bootstrap administrators. | `bingops` receives the administrator role and a non-privileged test identity does not. The group membership contains exactly `bingops`. |
| Non-database durable data | Back up irreplaceable PVC/object data to a dedicated, least-privilege Cloudflare R2 prefix or bucket. If data is reproducible or intentionally disposable, document that classification and the consequence of loss. | The latest backup is successful and a disposable restore has been tested; for disposable data, verify the documented rebuild path. |

The current application decisions are:

| Application | Database | Authentik / privileged identity | Durable-data recovery |
| --- | --- | --- | --- |
| Authentik | `authentik-labprod-postgresql` (CloudNativePG). | It is the identity provider, not an OIDC relying application; its own bootstrap administration is documented separately. | Database to the `authentik` R2 prefix. |
| Argo CD | None; desired state is stored in Git and Kubernetes. | Required; `argocd-admins`, only `bingops`. | Rebuild from Git; no application backup. |
| Grafana | No operator database; dashboards and data sources are declarative. | Required; `grafana-admins`, only `bingops`. | Rebuild from Git; metrics and logs follow their platform retention. |
| Portal | None; its PVC contains an exportable layout, sessions and derived status. | Required for editing; `portal-editors`, only `bingops`. | Commit exported layouts; loss of the remaining state is accepted. |
| ROM stack (RomM, ROMarr, Prowlarr, qBittorrent) | `rom-postgresql` (CloudNativePG) for RomM; the other services do not require a relational database. | RomM OIDC required; `rom-admins`, only `bingops`. Every authenticated user may use the Authentik-protected request portal, which has no administrative routes. Native ROMarr, Prowlarr and qBittorrent interfaces remain internal. | Database to the `romm` R2 prefix; shared PVC to `rom-files` with 30-day changed-object retention. |
| Gatus | None; seven-day SQLite history is disposable. | Not applicable; no exposed UI. | Loss resets history and is accepted. |
| Status | None; a JSON file on its PVC holds 90 days of availability derived from Gatus. | Not applicable; public, read-only page with no login and no privileged function. | Loss resets the figures of the page and is accepted. |
| Slots | Shared `games/arcade-postgresql` (CloudNativePG). | Not applicable; pseudonymous player accounts have no privileged role and there is no operator UI. | Common WAL/daily backups to `arcade/`; old `slots/` archives and hibernated source retained. |
| Games | Shared `games/arcade-postgresql` (CloudNativePG). | Shared Arcade player accounts; the operator panel requires Authentik, exact `bingops` identity and `games-admins` membership. | Common WAL/daily backups to `arcade/`, including administrator history and CKA data; old `games/` archives and hibernated source retained. |
| Ghost (retired; retained data only) | `ghost-postgresql` (CloudNativePG), retained independently of the private application repository. | No running game, public route or player login. | Hibernated PVC and existing `ghost/` archives retained; daily schedule suspended, no new WAL. Final deletion needs exact-target approval. |
| Mail (dormant; excluded from the GitOps root) | No database; Postfix queue on `relay-spool` PVC. | Internal authenticated submission only; no public SMTP endpoint. | Bitwarden owns SMTP/DKIM credentials; cert-manager reissues TLS. Queue survives pod replacement but is disposable after disk loss. See `apps/platform/mail/labprod/README.md`. |
| Portfolio | None; stateless public site. | Not applicable; no privileged UI. | Rebuild from Git and the immutable image. |
| Blog | None; stateless public articles. | Not applicable; public, read-only site with no privileged UI. | Redeploy the pinned public GHCR image; no PVC. Source/artifact recovery limits are documented in `apps/workloads/blog/README.md`. |
| Service directory | None; static public links at `lab.bingo`. | Not applicable; no login, privileged UI or private API. Linked services enforce their own access policies. | Git contains the complete site and local fonts; pinned Caddy image, no PVC or external app credential. See [the runbook](../apps/workloads/hub/README.md). |
| File converter | Embedded SQLite holds disposable job metadata only; no external database or account store. | Required; Caddy forward auth, owner-only `convertx-admins`, only active `bingops`. | Temporary uploads/results are swept hourly and lost on Pod replacement; no PVC or backup. Recreate from pinned upstream images. See [the runbook](../apps/workloads/converter/README.md). |
| AFFiNE Notes | `affine-postgresql` (CNPG + pgvector) and retained `affine-data` PVC. | Authentik proxy + OIDC/PKCE, active `bingops` only. | Daily complete application archive and CNPG/WAL, both 14 days. See [the runbook](../apps/workloads/affine/README.md). |
| Hermes Agent (one replica) | Embedded SQLite owned by Hermes; no external relational database. | One Discord bot, exact owner/guild allowlist and native Codex OAuth; authenticated internal intake, owner-click scoped operational repairs, no HTTP admin UI. | PVC plus daily encrypted snapshots to `hermes-files/`, 30-day retention; actual R2 restore verified on a separate PVC. Incident grants/actions/history share this backup. See [the runbook](../apps/workloads/hermes/README.md). |
| Images | Disposable SQLite lease index; no account/business database. | Required for management; `images-admins`, only `bingops`. Expiring bearer links are read-only. | Temporary originals on retained PVC; no archive. Loss requires re-upload. See [Images](../apps/workloads/images/README.md). |
| Project Zomboid | None. | Not applicable; the game protocol does not use browser SSO. | Restic backup to the dedicated `bingops-pz-labprod` R2 bucket. |

Update this table in the same change whenever an application's classification
changes. Platform applications not listed here must document the same decisions
in their owning runbook.

Use immutable image tags or digests. Public hostnames must be added explicitly
to `terraform/cloudflare/locals.tf` and `apps/cloudflare/bingops/values.yaml`.
Private Argo CD and Grafana names and the LabOps Portal `portal.lab.bingo` stay
on Tailscale split DNS. Secret
values belong in the Bitwarden `labprod` project; Git contains only UUID
mappings.

Validate locally before merging:

```sh
kubectl kustomize "apps/workloads/${APP_NAME}/clusters/labprod" >/dev/null
kubectl kustomize --enable-helm apps/gitops/clusters/labprod >/dev/null
```

An application delivered by a chart under `charts/` (currently Blog and Status) keeps
only its `clusters/labprod/values.yaml` under `apps/workloads/<app>`; its
Argo CD Application renders the chart from `master` with that file. Validate
it with `helm lint` and `helm template` as shown in its README instead of the
first command.

`master` is the declared production revision. A reviewed merge is the normal
deployment authorization. For an exceptional branch deployment, first push the
branch, inspect `./hacks/deploy.sh diff prod --revision <branch>`, then run
`./hacks/deploy.sh deploy prod --revision <branch>`; the helper asks for an
additional confirmation. Return to `master` with
`./hacks/deploy.sh restore prod`.

Verify without reading Secrets:

```sh
./hacks/deploy.sh status prod
kubectl --context labprod get applications -n argocd-system
```

For an application with CNPG, SSO or durable data, extend its README with
resource-specific, non-sensitive checks for the acceptance gate above. A render
alone does not prove connectivity, login authorization or backup usability;
perform those runtime checks only after the change has been deployed through an
authorized merge or an explicitly authorized live operation.

Rollback by reverting the production commit or restoring `master`, then wait
for Argo CD to report Synced and Healthy.

KubeQuest retains the `cka-labprod` Application identity and pins the immutable
source release from bingops-com/kubequest and both existing GHCR images.
It owns namespace cka, a public web Service and a private single-writer lab
controller. See [the KubeQuest runbook](../apps/workloads/kubequest/README.md).

Native development now belongs to VM 160 at `dev.lab.bingo`, outside Argo CD.
The old Coder Applications, namespaces and live volumes were retired after
verified restoration; their image builds and dependency updates are disabled.
See the [VM runbook](../terraform/dev-vm/README.md) for migration acceptance,
independent encrypted backups and retained Coder archive recovery.
