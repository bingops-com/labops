# ConvertX file conversion

`https://convert.lab.bingo` runs upstream
[ConvertX v0.20.0](https://github.com/C4illin/ConvertX/releases/tag/v0.20.0),
pinned by immutable multi-platform image digest in `base/server.yaml`.
It converts documents, images, audio, video, ebooks and other supported formats.
`convertx-labprod` reconciles the sole `clusters/labprod` overlay from LabOps
`master`. Argo CD owns the workload, proxy configuration, TLS and tunnel route;
Terraform owns the public CNAME through `cloudflare_record.lab_tunnel_routes`.

## Access and application state

Both Cloudflare Tunnel and the LAN/Tailscale Traefik Ingress send
`convert.lab.bingo` to Authentik's embedded proxy. There is no direct application
Ingress, NodePort or LoadBalancer. The shared tracked blueprint owns provider
`ConvertX proxy`, application `convertx`, and the `convertx-admins` group, whose
only member is `bingops`. The policy also requires an active authenticated user,
username `bingops` and email `therealbingops@gmail.com`. Anonymous users and
other identities must fail the proxy gate. Existing Dev, Notes and ROM request
providers stay in the same embedded outpost list.

ConvertX has no native OIDC integration. `ALLOW_UNAUTHENTICATED=true` is enabled
only at the cluster-internal origin, behind that mandatory proxy; never publish
the origin directly. The browser receives a separate disposable ConvertX job
session after passing SSO. Native registration is disabled, no local owner or
bootstrap account is created, and anonymous-session sharing is disabled.
The upstream JWT key is generated in memory on startup and deliberately not
retained; application restarts invalidate job sessions. No application secret
or external relational database is needed. SQLite holds only temporary job
metadata in `/app/data`, not irreplaceable business data. Therefore CloudNativePG,
database backups, R2 and a persistent volume are not applicable.

Uploads, results, history and converter caches are intentionally disposable.
The hourly cleanup removes jobs older than one hour at each sweep: retention
can approach two hours, rather than a strict one-hour expiry. Pod replacement
loses everything immediately; keep original files elsewhere and download results
promptly. A container restart can retain the Pod's temporary files but invalidate
its sessions. These files are not included in backups.

One nonroot replica runs with a read-only root filesystem, dropped capabilities,
no ServiceAccount token, two simultaneous conversion processes, two CPU cores
and 2 GiB RAM maximum. Bounded temporary volumes allow 8 GiB for application
data, 2 GiB for `/tmp` and 512 MiB for the converter home. Kubernetes ephemeral
storage pressure can evict the Pod. Large or expensive conversions can fail at
the configured limits; Cloudflare's plan-specific upload/time limits also apply.
Flannel currently has no network-policy controller, so a NetworkPolicy would
not establish internal tenant isolation. As with the existing Notes proxy,
the cluster network is trusted; this deployment does not claim per-workload
network enforcement or publish its internal origin.

## Reconstruction and rollback

Git contains every new non-secret input. The public GHCR image is the only
new runtime artifact dependency. Existing Authentik identity/credentials,
Cloudflare operator credentials/state, tunnel identity and cert-manager token
are recovered through [Authentik](../../../docs/authentik.md),
[Cloudflare](../../../docs/infrastructure/cloudflare.md) and the
[rebuild runbook](../../../docs/rebuild.md); no new credential creation or
manual application setup is required.

Reconcile Authentik/cert-manager and the tracked blueprint/Ingress first, then
the ConvertX workload and tunnel route. Ensure the provider belongs to the
embedded outpost before publishing DNS. Use current `master` and the existing
protected Cloudflare state, not a new local state. With deployment authorization,
create and review a fresh saved Terraform plan targeting only
`cloudflare_record.lab_tunnel_routes["convert.lab.bingo"]`. It must create that
one CNAME without changing the existing tunnel or any other resource; apply
only that reviewed plan. Follow the Cloudflare runbook for shared credential
inputs, secure plan storage and the same explicit state path for plan/apply.

Argo CD reconciliation and the DNS record are idempotent after partial failure.
No data restore, schema import or account bootstrap is needed: the next Pod
creates its temporary SQLite database automatically. Rebuild without chat
history by reconciling Git and resubmitting originals. Roll back application
changes through a reviewed Git revert; temporary files can be lost. Disabling
the service or deleting its DNS/namespace requires the corresponding explicit
retirement authorization and is not part of ordinary deployment.

## Validation and acceptance

Offline checks:

```sh
kubectl kustomize apps/workloads/convertx/clusters/labprod >/dev/null
kubectl kustomize apps/platform/authentik >/dev/null
kubectl kustomize apps/gitops/clusters/labprod >/dev/null
python3 -m unittest discover -s apps/workloads/hub/tests -v
terraform -chdir=terraform/cloudflare fmt -check locals.tf
```

Read-only production checks (contact live systems, never read Secrets):

```sh
kubectl --context labprod -n argocd-system get application convertx-labprod authentik-config-labprod cloudflare-tunnel-labprod hub-labprod gatus-labprod
kubectl --context labprod -n convertx get deployment,pod,service
kubectl --context labprod -n authentik get certificate convertx-tls
dig @1.1.1.1 convert.lab.bingo A
curl --silent --output /dev/null --write-out '%{http_code}\n' https://convert.lab.bingo/
```

Require Synced/Healthy Applications, ready deployment and certificate, and a
public redirect to Authentik without a session. Check an upload, conversion and
download through an owner browser session and reject a nonprivileged identity.
An operator can independently test the internal origin using a temporary local
port-forward and synthetic files, never real user documents. Do not log cookies,
job URLs, credentials or uploaded filenames. Verify the owner policy and exact
single-member group through read-only Authentik model checks; this complements
but does not prove a real browser's login flow. Confirm Gatus reports the origin
healthy and the public directory marks ConvertX as SSO.
