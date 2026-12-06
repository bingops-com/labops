# File converter and DOCX to PDF

`https://convert.lab.bingo` runs ConvertX v0.20.0 with LibreOffice, including
Word DOCX → PDF. Select **pdf** and **libreoffice**, convert, then download.
Files are uploaded to LabOps for conversion. The former VERT browser converter
did not support PDF output and is no longer the production runtime.

`converter-labprod` reconciles `clusters/labprod` from LabOps `master` into the
existing namespace. Argo CD owns the workload, SSO declaration, Service,
Ingress, tunnel route and TLS certificate. Terraform retains the existing
`cloudflare_record.lab_tunnel_routes["convert.lab.bingo"]` CNAME. This
replacement needs no DNS, namespace, certificate or secret replacement.

## Access and processing

The existing Service exposes only Caddy on 8080. Both Cloudflare Tunnel and
Traefik use that Service. Caddy sends Authentik protocol paths to the embedded
outpost and gates all other requests through forward auth before proxying to
ConvertX on 3000 in the same Pod. `/healthz` alone bypasses SSO to check the
origin's `/healthcheck`; Gatus and Status keep their existing monitor.

The shared tracked blueprint owns provider `ConvertX proxy` in `forward_single`
mode, application `convertx` and group `convertx-admins`, containing only
`bingops`. Access also requires the active owner's exact username and email.
It retains the existing Dev, Notes and ROM request outpost registrations.
There is no public Service port for the ConvertX origin. The current Flannel
installation has no network-policy controller; internal cluster networking
remains trusted, as for the Notes proxy. This does not claim tenant isolation.

ConvertX has no native OIDC integration. Anonymous job sessions are enabled
only behind the mandatory gateway, with registration and cross-session sharing
disabled. No native administrator/bootstrap account is created. The JWT key is
generated in memory on startup; restarting the process invalidates job sessions.
No new stored application credential or local password setup is required.
The gateway fails closed while the provider is unavailable or not reconciled.

## State and limits

SQLite holds disposable job metadata in `/app/data`. Uploads and outputs are
temporary and excluded from backups. An hourly sweep removes jobs older than
one hour, so a file can remain for almost two hours. Pod replacement loses
everything immediately; keep originals elsewhere and download results promptly.
Container restarts can retain temporary files while invalidating sessions.
There is no irreplaceable data, external database, PVC or R2 backup requirement.

One nonroot Pod runs digest-pinned ConvertX/Caddy with read-only root filesystems,
dropped capabilities and no ServiceAccount token. The application allows two
conversion processes and 2 GiB RAM. Bounded volumes provide 8 GiB for data,
2 GiB for scratch, 512 MiB for the converter home and 128 MiB for the Caddy
binary without its privileged-port capability. Storage pressure can evict the
Pod. Cloudflare plan upload/timeout limits apply. LibreOffice can substitute
fonts; verify complex layouts and page breaks in the downloaded PDF.

## Reconstruction and rollback

Git contains every new non-secret input. Reconcile the existing Authentik
owner, shared outpost/blueprint, cert-manager, ingress and tunnel first, then
`converter-labprod`. It creates temporary SQLite state automatically. There is
no data import, account setup or secret bootstrap. Reconciliation is idempotent
after partial failure. All lifecycle ownership and ordering are declarative.

Public upstream GHCR ConvertX and Docker Hub Caddy images are pinned by digest
in `deployment.yaml`; no VERT build or package visibility setting is needed.
The old `docker/converter` VERT build is historical source, not the production
artifact. Existing Authentik, Cloudflare state/operator, tunnel and cert-manager
credential recovery belongs to [Authentik](../../../docs/authentik.md),
[Cloudflare](../../../docs/infrastructure/cloudflare.md) and the
[rebuild runbook](../../../docs/rebuild.md). No new non-Git input is introduced.

If DNS is absent during an empty rebuild, follow the Cloudflare runbook using
canonical protected state and existing inputs. Review a fresh saved plan for
only this CNAME, requiring one create/no-op and no unrelated mutation. This
application update performs no Terraform apply.

Rollback through a reviewed Git revert, retaining namespace, DNS and TLS.
Returning to VERT also restores public static access and removes DOCX-to-PDF
capability. Temporary files can be lost; no data restore is needed. DNS or
namespace retirement is a separate action.

## Validation and safe acceptance

Offline:

```sh
kubectl kustomize apps/workloads/converter/clusters/labprod >/dev/null
kubectl kustomize apps/platform/authentik >/dev/null
python3 -m unittest discover -s apps/workloads/hub/tests -v
python3 -m py_compile apps/workloads/converter/tests/smoke_docx_pdf.py
```

Read-only production checks (contact live systems, never read Secrets):

```sh
kubectl --context labprod -n argocd-system get application converter-labprod authentik-config-labprod
kubectl --context labprod -n converter get deployment,pods,service,ingress,certificate
curl --fail --silent https://convert.lab.bingo/healthz
curl --silent --output /dev/null --write-out '%{http_code}\n' https://convert.lab.bingo/
```

Require Synced/Healthy, ready Pods/TLS, health 200 and anonymous root, upload and
download requests redirected to Authentik. Spoofed identity headers must not
bypass SSO. Read-only Authentik model checks must confirm the exact owner group,
allow the active owner and reject an unprivileged/inactive identity. Do not
fabricate an owner browser session or collect a user password.

Temporarily port-forward the origin in one terminal and run the synthetic
smoke check in another:

```sh
kubectl --context labprod -n converter port-forward deployment/converter 18300:3000
python3 apps/workloads/converter/tests/smoke_docx_pdf.py --origin http://127.0.0.1:18300 --output /tmp/labops-synthetic.pdf
```

The check builds a tiny DOCX, uploads through the application, converts with
LibreOffice, downloads/validates the PDF and deletes only its synthetic job.
It accepts loopback origins only and never prints cookies or job URLs. Stop
the local forward afterward. For page/text verification, feed this synthetic
PDF to the image's `pdfinfo`/`pdftotext` over `kubectl exec -i`, without writing
credentials or using real documents. This validates conversion independently
of SSO; owner browser sign-in remains a separate interactive check. The
directory labels the converter SSO and Status describes Word/PDF processing.
