# Portfolio domains

The existing immutable portfolio image serves `www.corentinguyon.com` through
Cloudflare Tunnel. The apex `corentinguyon.com` redirects with HTTP 301 directly
to `https://www.corentinguyon.com`, preserving the path and query string. HTTP
requests to `www` also redirect to HTTPS. Caddy uses the original visitor scheme
in Cloudflare's `X-Forwarded-Proto`; the tunnel-to-Service connection is HTTP.
Cloudflare provides the public TLS certificate. The existing `bingops.com` and
`portfolio.lab.bingo` aliases retain their routes.

Ownership and rebuild order:

1. Restore the existing operator Cloudflare input and Terraform state as described
   in [the Cloudflare runbook](../../../docs/infrastructure/cloudflare.md).
   The account must already own the active `corentinguyon.com` zone with its
   registrar delegating to Cloudflare. This external prerequisite belongs to the
   domain owner; registrar access is recovered through the owner's account.
2. Argo CD reconciles `apps/cloudflare/bingops` and this workload's
   `clusters/labprod` overlay. The tunnel routes both names to the existing
   `portfolio` Service. The generated Caddy ConfigMap is mounted by the Deployment;
   its content hash triggers a rollout whenever redirect rules change.
3. Apply a saved, reviewed Terraform plan from `terraform/cloudflare` using the
   existing state. `portfolio.tf` discovers the zone by name and owns two proxied
   CNAME records pointing to the existing tunnel. No new tunnel or credential is
   created. The provider token requires Zone Read and DNS Edit on this zone in
   addition to its existing permissions. Recovery and rotation stay with the
   operator's protected credential storage; never commit the token or state.
4. Wait for Cloudflare's public certificate and DNS propagation, then verify:

   ```sh
   dig @1.1.1.1 www.corentinguyon.com A
   curl -fsSI https://www.corentinguyon.com/
   curl -sSI 'https://corentinguyon.com/projects?from=check'
   curl -sSI 'http://www.corentinguyon.com/projects?from=check'
   ```

The last two checks must return 301 with
`Location: https://www.corentinguyon.com/projects?from=check`. Verify a valid public
certificate without `curl -k`, plus Argo CD Synced/Healthy and Deployment
availability. Reapplying the same Terraform and GitOps configuration is idempotent.
Only the existing operator inputs and state live outside Git. No data migration
or image rebuild is required. Public DNS creation does not require changing the
private Traefik Ingress or issuing an origin certificate for these new names.
