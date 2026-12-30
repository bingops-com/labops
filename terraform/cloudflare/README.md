# Cloudflare stack ownership

This stack owns the declared tunnels, application DNS, R2 resources and mail
settings. Credentials and canonical local Terraform state are private inputs,
not Git artifacts. Keep one canonical operator checkout and restore its ignored
`credentials.auto.tfvars`, `routes.auto.tfvars` and `terraform.tfstate` from the
retained-home backup before an operation on an existing environment. Do not
initialize a new empty state in a source worktree and apply duplicate resources.
The native development VM runbook owns retention/recovery of that operator home.

Cloudflare credentials must be recoverable through the existing secret-manager
process or retained private input backup. A lost token can be replaced by the
account owner with only the necessary account/zone permissions, stored privately,
then validated through a non-sensitive resource query. Never paste tokens,
state, plan JSON or private variable values into logs or Git.

## Lobby instance DNS

`cloudflare_record.lobby_instances` owns only the DNS-only CNAME
`*.play.lab.bingo` → `play.lab.bingo`, TTL60. GaaS separately owns the root A
record through its protected gateway state and removes that A during full release.
The wildcard stays present while the gateway is absent; it contains no IP and
does not allocate a VM. This stack must not also own that root A record.

For this rollout, the saved plan targets only `cloudflare_record.lobby_instances`
and explicitly uses the canonical local state and existing private variable files.
An isolated `TF_DATA_DIR` may hold pinned providers without changing state
ownership. Provider initialization uses the existing readonly dependency lock.
Inspect the saved plan privately, require exactly one expected create/no-op and
no deletion or unrelated mutation, then apply that exact plan with the same
canonical `-state` path. Preserve a private before-state copy and verify the
resource was written into the canonical state afterward. A targeted application
is not proof that the entire stack has no drift.

Safe verification checks record type/name/target/proxy flag, canonical resource
presence and a DNS CNAME query. It does not establish public game readiness.
If the record already exists outside canonical state, inspect ownership before
adoption; do not duplicate or overwrite another workload's record.

The [Lobby activation runbook](../../apps/workloads/gaas/production/lobby-activation.md)
owns image/CRD promotion, GitHub App permissions, network checks and enablement.

## KubeQuest database backup bucket

`cloudflare_r2_bucket.kubequest_backups["labprod"]` owns the private
`bingops-kubequest-labprod` bucket in WEUR. It has `prevent_destroy`; it must not
share the Games/Slots runtime R2 credential. The KubeQuest database runbook owns
its bucket-scoped Object Read & Write token, secret-manager recovery, CNPG
archive generation and restore verification. Creating this bucket alone does
not migrate data or enable backups.

Use the existing canonical private state and variable files with a saved plan
targeting only this resource. A private operator summary must show exactly the
expected create/no-op and no unrelated mutation before applying that exact
plan. Keep a private before-state copy and compare existing resource identities
afterward; no source bucket, DNS, tunnel or retained archive is removed. Provider
artifacts can reuse the already verified operator cache without a second state.
The resource is regenerated from Git; its contents and runtime access-key pair
are sensitive recovery inputs, never configuration values to print.
