# LabOps Images

`https://images.lab.bingo` is an owner-only image drop with temporary direct
read links. Upload through Authentik, copy the returned URL and paste it into
Codex or another conversation. The URL returns the original image bytes without
requiring the uploader's browser session. Anyone holding that URL can read the
image until expiry or revocation; it is a bearer capability, not a public gallery.

## Limits and behavior

- PNG, JPEG and static WebP; maximum 25 MiB and 32 megapixels per file.
- 1 hour, 24 hours (default), or 7 days per link. Expired reads fail immediately;
  expired files are removed on listing/upload or within five minutes.
- 1 GiB and 200 files across the service. No URL fetch/import, SVG, HTML or GIF.
- Original bytes are retained. The server validates raster signatures, framing
  and bounded dimensions without loading image decoders. This is not a full
  pixel decode or a malware scan. PNG chunk CRCs and the RIFF size are checked.
- The private list includes names, dimensions, sizes and expiry, never a stored
  readable token. A new link replaces the old token and revokes its access.
- Deletion requires a confirmation dialog and removes only the chosen file.
- No fabricated upload percentages. Clipboard failure falls back to selecting
  the URL. Keyboard focus, reduced motion and 320px layouts are tested.

## Authentication boundary

The shared Authentik blueprint owns `images`, its forward-single proxy and the
`images-admins` group. Only the active `bingops` owner with the expected email
and group may manage uploads. Existing outpost providers remain registered.
The bootstrap account receives no access.

Cloudflare Tunnel reaches the Caddy gateway, the only published Service port.
Caddy authenticates every management request with Authentik, removes incoming
identity headers and copies only the verified username. The Python origin
binds to Pod loopback; it is not exposed by a Service. Origin checks protect
mutations. Outpost callbacks are proxied normally. `/healthz` is read-only.

Only `/i/<43-character-token>.<extension>` bypasses login. SHA-256 token hashes
are stored in the temporary index, while 32-byte random tokens are returned
once. Invalid, revoked, mismatched and expired links return 404. Cookie and
Authorization headers are stripped from public reads. `no-store`, `private`,
`nosniff` and `no-referrer` prevent normal browser/edge caching and referrer
propagation. Application/access logging is disabled, including this Ingress's
access logs. A recipient can still save the file; expiry cannot revoke copies.
Never paste real bearer links into public issues or logs.

## Runtime, data and recovery classification

Argo CD owns `images-labprod` at `apps/workloads/images/clusters/labprod`.
The pinned public Python and Caddy images already used by LabOps are immutable;
there is no image build, pip install, npm runtime dependency or app credential.
Kustomize packages source and assets in hashed ConfigMaps. One nonroot,
read-only-root, capability-free Pod has no ServiceAccount token. Four request
threads and bounded request sizes constrain memory usage.

`images-data` is a 2 GiB local-path PVC; it survives Pod/application restarts.
Its files and SQLite **temporary lease index** are intentionally disposable,
with the same expiry lifecycle. SQLite stores no accounts or business records;
CNPG, database backups and an R2 image archive are not applicable. Originals
remain with their uploader. Loss of the node/PVC invalidates links and requires
re-upload; this service is not archival storage. The PVC is retained from
implicit Argo pruning/deletion. Explicit PVC retirement is a separate action.

Rebuild order: existing Authentik owner/outpost and cert-manager → canonical
Cloudflare DNS and tunnel → this Application/PVC → anonymous gate and direct-link
acceptance. The database initializes automatically. Reconciliation and cleanup
are idempotent after a partial failure. Source, hostname, application policy,
limits and runtime pins are all in Git; no new secret exists outside Git.
Existing shared credential/state recovery belongs to
[Cloudflare](../../../docs/infrastructure/cloudflare.md),
[Authentik](../../../docs/authentik.md) and [rebuild](../../../docs/rebuild.md).
Restoring a retained PVC restores unexpired token hashes and files together;
never copy a temporary index independently of its files.

Terraform owns the proxied `images.lab.bingo` CNAME through the hostname set in
`terraform/cloudflare/locals.tf`. Use only the protected canonical operator
state and private input files. Target exactly
`cloudflare_record.lab_tunnel_routes["images.lab.bingo"]` in a fresh saved plan,
require one create/no-op and no unrelated updates/deletions, then apply that
saved plan with the same explicit canonical `-state` path. Never initialize a
second state. The image route in `apps/cloudflare/bingops/values.yaml` rolls the
two existing tunnel replicas through the chart's config checksum.

Rollback source through a scoped Git revert; preserve the PVC and DNS. Removing
the entire application, its stored files or the shared route is separate from
rolling back code. Re-upload originals after unrecoverable temporary-data loss.

## Verification

Offline functional/security checks (Python standard library):

```sh
python3 -m unittest discover -s apps/workloads/images/tests -v
node --check apps/workloads/images/base/app.js
kubectl kustomize apps/workloads/images/clusters/labprod >/dev/null
kubectl kustomize apps/platform/authentik >/dev/null
terraform -chdir=terraform/cloudflare fmt -check
```

The browser suite uses existing Playwright and `/usr/bin/chromium`; no package
installation is part of this workload. Set `NODE_PATH` to an installed
`node_modules` directory containing Playwright, then run:

```sh
NODE_PATH=/path/to/existing/node_modules node apps/workloads/images/tests/browser.mjs
```

The suite starts a disposable loopback-only origin with synthetic trusted
identity headers; it tests the **application**, not an Authentik browser login.
Fixtures, tokens and screenshots remain under ignored `.runtime/images`.
It checks exact bytes, cookie-free reads, copy, renewal/revocation, escaped
filenames, explicit deletion/focus, errors and desktop/mobile widths.

After an authorized deployment, require:

```sh
kubectl --context labprod -n argocd-system get application images-labprod
kubectl --context labprod -n images get deployment,pods,service,ingress,certificate,pvc
curl --fail --silent https://images.lab.bingo/healthz
```

Require Synced/Healthy, ready Pod/TLS and HTTP 200. Anonymous root/list/upload/
delete requests, even with spoofed identity headers, must redirect to Authentik.
Check the actual group's sole owner, forward provider registration and enabled
policy binding through read-only model queries without printing credentials.
Test actual owner browser login interactively; never manufacture a production
SSO session or collect the owner's password.

For origin acceptance, temporarily port-forward the Pod's loopback origin,
upload a tiny synthetic raster with the expected Origin and synthetic trusted
username header, then retrieve its returned link over **public HTTPS without
cookies**. Compare bytes, issue a replacement link, require 404 on the old URL,
and delete only that synthetic image. This proves storage/public routing and
revocation independently of the SSO browser flow. Keep URLs only in private
mode-0600 test output, and stop the forward afterward.
