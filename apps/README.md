# GitOps applications

LabOps has one CAPI workload environment: `labprod`. `labmgmt` remains the
Terraform-owned management cluster and does not host applications.

There are no alternate production or staging overlays. The `clusters/labprod`
directories are retained as explicit Kustomize boundaries for the sole
workload cluster.

Argo CD is bootstrapped from `apps/argocd/clusters/labprod` and the root
Application `apps/gitops/bootstrap/labprod.yaml`. The root reconciles
`apps/gitops/clusters/labprod`; platform components use negative sync waves
and workloads use wave zero. Every active Application, including Games and the
root, enables automatic synchronization, pruning and self-healing. A reviewed
LabOps merge selects desired state; application image publication precedes any
immutable version update. Dormant applications excluded from the root remain
outside this policy. Restore and maintenance procedures retain their explicit
write-freeze and reconciliation-suspension steps.
The `rom-labprod` migration target passed its restore and acceptance gates and
is now the production ROM stack, including its one-click catalogue of curated
homebrew and freely distributable games. The former `romm-labprod` Application,
namespace and local volumes were retired after the accepted migration; the R2
file archive and Barman backup remain the recovery sources.

Production names under `lab.bingo` are explicit. Cloudflare Tunnel publishes
`lab.bingo`, `auth.lab.bingo`, `convert.lab.bingo`, `notes.lab.bingo`, `portfolio.lab.bingo`, `rom-requests.lab.bingo`,
`rom.lab.bingo`, `slots.lab.bingo`, `games.lab.bingo`, `images.lab.bingo`
and `status.lab.bingo`; `bingops.com` and
`www.bingops.com` reach the portfolio. `www.corentinguyon.com` serves the same
portfolio over HTTPS; `corentinguyon.com` redirects permanently to that address.
See the [portfolio runbook](workloads/portfolio/README.md). `blog.bingops.com` reaches the
[static blog](workloads/blog/README.md) in namespace `bingops`. Argo CD and Grafana remain private
through exact-name Tailscale split-DNS routes. The native development VM and
its previews use the private `dev.lab.bingo` split route to `100.65.212.7`;
the LabOps Portal is
private at `portal.lab.bingo`. The apex `lab.bingo` serves the separate public
[service directory](workloads/hub/README.md), including when accessed privately.
The cluster-hosted private names resolve to `192.168.10.151`;
the private DNS zone `lab.bingo` forwards every other name (for example
`auth.lab.bingo`) to public resolvers. TLS uses the Bitwarden-delivered
cert-manager token and Cloudflare DNS-01.

Secrets are represented only by BitwardenSecret mappings. The sole Bitwarden
machine token is injected with `./hacks/bootstrap-bitwarden.sh labprod`.
PostgreSQL backups use the Terraform-owned `bingops-cnpg-labprod` R2 bucket.

The native VM owns the development portal, SSH, discovery and gallery outside
Kubernetes; see [its runbook](../terraform/dev-vm/README.md). The former
`coder-labprod` and `dev-labprod` Applications are excluded from the GitOps root.
Both old namespaces and their live volumes were deleted after verified data
and full-system restoration. Coder image builds and dependency updates are
disabled. Their old sources are retained for archive recovery, with shared R2
buckets, credentials and operators preserved.

Render before delivery:

```sh
kubectl kustomize --enable-helm apps/argocd/clusters/labprod >/dev/null
kubectl kustomize --enable-helm apps/gitops/clusters/labprod >/dev/null
```

Bootstrap after the cluster is ready:

```sh
kubectl --context labprod apply -k apps/argocd/clusters/labprod
kubectl --context labprod apply -f apps/gitops/bootstrap/labprod.yaml
```

Those commands are live operations and require explicit authorization. Normal
delivery is a reviewed merge to `master`; Argo CD then reconciles production.
See [the application runbook](../docs/gitops-applications.md).

AFFiNE Notes is managed by `affine-labprod` at `notes.lab.bingo`, behind the
owner-only Authentik proxy and OIDC. Its daily complete archive and CNPG
backups retain 14 days; see [the AFFiNE runbook](workloads/affine/README.md).

CKA: public simulations and SSO-owned Proxmox labs. Source/images are owned by
[bingops-com/kubequest](https://github.com/bingops-com/kubequest); see [the deployment runbook](workloads/kubequest/README.md).

Hermes Agent is prepared by `hermes-labprod` through Kustomize and the pinned
community Helm chart. One private Discord bot serves eight interactive daily
briefings between 07:30 and 07:58 Europe/Paris. Commissioning declares one
replica and daily encrypted R2 backups; first boot awaits owner OAuth approval. See the
[Hermes runbook](workloads/hermes/README.md) and its configuration procedure;
there is no public HTTP route or account credential in Git.

Images provides owner-authenticated uploads and expiring direct raster links.
It retains temporary files across Pod restarts but is not archival storage.
See [the Images runbook](workloads/images/README.md).
