# BingOps blog

The public, read-only static site is served by Caddy at
`https://blog.bingops.com`. Argo CD owns `blog-labprod`, rendering the local
`charts/blog` chart with `clusters/labprod/values.yaml`. The Deployment and
ClusterIP Service are both named `blog` in namespace `bingops`, preserving the
existing Cloudflare Tunnel destination `http://blog.bingops.svc.cluster.local:80`.
Terraform owns DNS and the tunnel infrastructure; Argo owns the tunnel routes.
Cloudflare terminates public TLS, so this service needs no Kubernetes Ingress
or additional certificate. See the [Cloudflare runbook](../../../docs/infrastructure/cloudflare.md)
for shared credential recovery and DNS ownership.

## Recovery and dependencies

- Database: none; Caddy serves files embedded in the image.
- Authentik: not applicable; public articles have no login or privileged UI.
- Durable data: none; no PVC, runtime edits or application credential. Pod
  replacement and repeated reconciliation are safe after partial failure.
- Declarative inputs: the chart, production values, immutable image digest,
  Application and existing tunnel route are tracked in Git. The production
  image is Linux/amd64; the node selector keeps it on compatible nodes.
- External artifact: the public GHCR package `bingops-com/blog`, owned by the
  GitHub organization maintainers. Preserve the pinned digest in GHCR. Pulling
  it needs no credential; publishing a replacement needs package-write access
  through the existing image workflow's GitHub token. The registry artifact
  is the recovery source for the deployed site.
- External source: maintainers own the public
  [`bingops-com/blog.bingops.com`](https://github.com/bingops-com/blog.bingops.com)
  repository. Recover source through that repository or an operator-maintained
  Git mirror. The [image build](../../../docker/blog/README.md) currently clones
  its moving `master` branch and installs dependencies at build time. If the
  pinned artifact is lost, rebuilding is not guaranteed to reproduce identical
  content: publish and review a replacement digest before reconciliation.
  No application secret needs creating or rotating.

Restore the shared DNS/tunnel and its Bitwarden-delivered credential first,
then reconcile `blog-labprod` once its public image exists. Restore Gatus and
Status afterward to expose the blog's availability. Neither a new database nor
data restoration is needed. Shared credentials remain owned by the LabOps
operator under the linked Cloudflare runbook.

## Package publication permissions

The existing `bingops-com/blog` image and `bingops-com/helm/blog` chart packages
must grant this repository Actions write access in their GitHub package settings
("Manage Actions access"). Organization/package administrators own that external
setting; restore it there if package access is lost. The existing workflows use
their short-lived `GITHUB_TOKEN` with `packages: write`, generated and rotated by
GitHub for each run; no additional personal token belongs in Git or Kubernetes.
On 2026-10-28, image building and chart packaging succeeded, but both publication
steps returned `403 permission_denied: write_package`. An administrator must
check/restore the packages' Actions access before a future release can publish.
Verify recovery by a successful authorized publication run, without printing its
token. Public image pulls and this Git-sourced Argo chart remain independent of
that publication permission, so the already-published pinned image can serve.
The 2026-12-14 image build confirmed the same `write_package` denial. Until
package Actions access is restored, use the operator publication path below.

## Publishing a frontend update

Build the source with `npm ci && npm run build`, then publish the reviewed
frontend changes to its `master` branch. Its `Trigger Docker Rebuild` workflow
requests a `blog` image build from this repository. Wait for the image build
and GHCR publication to succeed, inspect the published image digest, then
update both `image.tag` and `image.digest` in
`clusters/labprod/values.yaml`. Merge that change to this repository's `master`
branch and verify the Argo application, rollout and public pages below. Repeating
the same digest update is safe. Roll back by restoring the previous digest in
Git and waiting for reconciliation.

On 2026-12-14, the frontend dispatch failed with `Bad credentials` for the
`REPO_INFRA_TOKEN` Actions secret. This does not invalidate the operator's
existing GitHub login. An authenticated operator with repository dispatch
permission on `bingops-com/labops` can request the same image build without
changing any deployment or printing credentials:

```sh
gh api --method POST repos/bingops-com/labops/dispatches --input - <<'JSON'
{"event_type":"rebuild-image","client_payload":{"image":"blog","is_pr":"false"}}
JSON
gh run list --repo bingops-com/labops --workflow build-push.yml --limit 5
```

The frontend repository maintainers own renewal of `REPO_INFRA_TOKEN` in that
repository's Actions secrets. Use a fine-grained GitHub token restricted to
`bingops-com/labops` with Contents write permission (required by the repository
dispatch API); keep it only in the Actions secret and the operator's credential
vault. Rotate by generating a replacement, updating the secret and revoking the
old token. A lost token must be replaced, since Actions secrets are not readable
recovery copies. Verify renewal with a successful frontend dispatch followed
by the LabOps image build; never log the token.

### Operator publication without a Docker daemon

`apps/workloads/blog/publish-static.py` publishes an already built frontend by appending
its complete `dist/` tree to the previous pinned Caddy runtime. An OCI opaque
directory marker removes all old static assets and routes from the visible tree.
The helper preserves the existing Caddy command, user and Linux/amd64 runtime,
and records the frontend commit and base digest in image labels. It does not
change `latest`. The output gives the source-specific tag and digest to pin in
the production values. Repeating publication with identical build inputs is safe.

```sh
# In a clean checkout of bingops-com/blog.bingops.com at the intended commit:
npm ci && npm run build
# From this repository; replace the example path with that frontend checkout:
python3 apps/workloads/blog/publish-static.py --source /path/to/blog.bingops.com
python3 apps/workloads/blog/publish-static.py --source /path/to/blog.bingops.com --publish
```

The first command only reads public runtime metadata and reports the candidate
digest. `--publish` uses the existing `gh` login in memory to upload to GHCR;
no token is stored in this repository or Kubernetes. The operator owns that
GitHub login and its package-write access; recover it through `gh auth login`
using the organization's normal account recovery and access process. The
frontend lockfile, source commit, pinned base artifact and Python standard
library are the reconstruction inputs. Retain the base and deployed artifacts
in GHCR. This fallback requires neither changes to DNS/tunnels nor new cluster
credentials. Test the candidate image before changing the production pin.

The 2026-12-14 release uses frontend commit
`88a068037d2719d10ab17264a20998aef342709c`. Its exact deployed artifact is pinned
in `clusters/labprod/values.yaml`; recovery should pull that digest rather than
assume a frontend rebuild is byte-identical across toolchain versions.

## Validation and incident recovery

Offline checks do not contact the cluster or download chart dependencies:

```sh
helm lint charts/blog -f apps/workloads/blog/clusters/labprod/values.yaml
helm template blog charts/blog --namespace bingops -f apps/workloads/blog/clusters/labprod/values.yaml >/dev/null
kubectl kustomize apps/gitops/clusters/labprod >/dev/null
```

After an authorized deployment, verify status without reading Secrets:

```sh
kubectl --context labprod -n argocd-system get application blog-labprod
kubectl --context labprod -n bingops rollout status deployment/blog --timeout=120s
kubectl --context labprod -n bingops get deployment/blog service/blog
kubectl --context labprod -n bingops get endpointslice -l kubernetes.io/service-name=blog
curl --fail --silent --show-error --output /dev/null --write-out '%{http_code}\n' https://blog.bingops.com
```

Expected results are a Synced/Healthy Application, a ready Deployment, a
Service endpoint and HTTP 200. Gatus checks the public HTTPS URL every minute;
Status lists it as `Blog`.

A public HTTP 502 with a healthy tunnel can mean its origin is missing. On
2026-10-28, the existing tunnel still targeted `blog.bingops`, but neither its
Service nor Deployment existed and no blog Application was included in the
GitOps root. Reconcile the tracked Application to restore that origin; changing
DNS or restarting the tunnel does not recreate it. Normal delivery is a
reviewed merge to `master`; editing local manifests alone does not restore the
live site. Never remove the workload while leaving its public tunnel route.
