# File converter

`https://convert.lab.bingo` serves VERT, a general file converter for images,
audio, documents and browser-supported video formats. `converter-labprod`
reconciles `clusters/labprod` from LabOps `master` into namespace `converter`.
The directory at `lab.bingo` links to it and Gatus checks its public health URL.
The public Status page supplies its description and link from the tracked
Status values file; its availability history starts at the first Gatus check.

## Processing, access and state

Conversions run on the visitor's device using WebAssembly and browser codecs.
The web server serves static assets only: it has no upload/conversion API,
database, user accounts, operator UI or PVC. Files and conversion history are
intentionally disposable browser state. Download results before closing the
tab; the server cannot recover them. Memory, performance and supported video
codecs depend on the browser/device. Server-side video fallback is disabled;
unsupported conversions remain unavailable rather than uploading to a daemon.

Application SSO, privileged Authentik group, CNPG and data backups are not
applicable: the public server has no writable or privileged application route.
No document is sent to LabOps or a third-party conversion service. Build-time
external-request disabling removes analytics, donations and the official
video service; a same-origin CSP also blocks external connections. COOP/COEP
allow isolated WebAssembly workers. Browser settings are disposable; no account
or credential is needed. The Pod runs as UID 1000 with a read-only root, no
capabilities and no ServiceAccount token. Its bounded emptyDir volumes hold only
disposable runtime data.

## Ownership and reconstruction

Terraform owns the proxied CNAME through
`cloudflare_record.lab_tunnel_routes["convert.lab.bingo"]`. The existing tunnel
and credential are reused. Argo CD owns the converter Application, public
tunnel route to `converter.converter.svc.cluster.local:80`, Traefik Ingress
and cert-manager DNS-01 certificate. Reconcile cert-manager/certificates,
Traefik, Argo and the tunnel platform before the workload. The tunnel handles
public HTTPS; the Ingress handles trusted LAN access for the same hostname.

Git contains every new configuration input. The public GHCR image is pinned
by digest; its exact source, frozen dependencies, base images, build flags and
image-publication procedure are tracked under
[`docker/converter`](../../../docker/converter/README.md). Publish and verify
the image before promoting a new digest. No new external secret is required.
Existing GitHub publishing access and the upstream/public-registry artifact
availability are the build prerequisites. Existing Cloudflare operator inputs,
canonical Terraform state, Bitwarden tunnel credentials and cert-manager token
recover through [the Cloudflare runbook](../../../docs/infrastructure/cloudflare.md)
and [the stack ownership procedure](../../../terraform/cloudflare/README.md).
Do not initialize a separate Terraform state for this application.

The GHCR `converter` package must remain public so the cluster can pull it
without an external credential. The package administrator owns that setting:
after recreating a lost package, open its GitHub package settings and set
visibility to Public if necessary. Verify an anonymous registry manifest pull
before promoting it. If package administration access is lost, the organisation
owner restores it; no application or Kubernetes pull secret needs rotation.

For a new DNS record, use a fresh saved plan from current master, targeting
only `cloudflare_record.lab_tunnel_routes["convert.lab.bingo"]`. An isolated
source worktree must pass the canonical operator `-state` path and private
`-var-file` inputs explicitly and reuse initialized pinned providers through
`TF_DATA_DIR`. Keep plan files, JSON and logs private; review only action
counts and the exact resource address. Require one create (or no-op on retry),
zero deletes and no unrelated resource changes, then apply that exact plan to
the same state. Back up the canonical state privately first. Never apply a
full-stack or older saved plan merely to create this record.

Reconciliation and retrying an already-created record are idempotent. Runtime
data loss needs only Pod recreation. Roll back by reverting the workload image
pin in Git. Removing DNS, the namespace or other live resources requires exact
target approval; an image rollback does not require their removal.

## Verification

```sh
kubectl kustomize apps/workloads/converter/clusters/labprod >/dev/null
kubectl kustomize apps/gitops/clusters/labprod >/dev/null
python3 -m unittest discover -s apps/workloads/hub/tests -v
kubectl --context labprod -n argocd-system get application converter-labprod
kubectl --context labprod -n converter get deployment,pods,ingress,certificate
dig @1.1.1.1 convert.lab.bingo A
curl --fail --silent https://convert.lab.bingo/healthz
curl --fail --silent --head https://convert.lab.bingo/
```

Require Synced/Healthy, one ready replica, trusted HTTPS and health `ok`.
Confirm COOP `same-origin`, COEP `credentialless`, same-origin CSP and a
WebAssembly response with `application/wasm`. In a clean browser, convert a
synthetic PNG to JPEG, a Markdown document to another supported format and a
short audio sample; check downloaded content and assert that requests stay on
`convert.lab.bingo`. Unsupported device codecs must report failure without an
external fallback. Test with synthetic files only; checks need no Secrets,
session cookies, user documents or privileged identity.
