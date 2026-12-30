# LabOps documentation

## Start here

- [Full infrastructure rebuild](rebuild.md): ownership, external prerequisites,
  dependency order and recovery gates.
- [Cloudflare infrastructure](infrastructure/cloudflare.md): DNS and tunnel
  configuration.
- [Talos on Proxmox](../terraform/proxmox/README.md): Terraform-owned management
  cluster.
- [Cluster API](../capi/README.md): the CAPI-owned `labprod` workload cluster.
- [GitOps applications](../apps/README.md): Argo CD, DNS and workloads.
- [Application delivery workflow](gitops-applications.md): create, deploy,
  roll back and remove workloads through the current GitOps model.
- [Offboard read-only inventory](../.github/offboard/README.md): manual CI reports
  for the declared Arcade consumers; no retirement or live access.
- [Operator helpers](../hacks/README.md): client configuration and lifecycle
  scripts.
- [Coder development environment](../apps/workloads/coder/README.md): private
  workspaces, iSH SSH, PostgreSQL and R2 recovery.

## Agent instructions

Repository-wide behavior belongs in [`AGENTS.md`](../AGENTS.md). Add a nested
`AGENTS.md` only when a subtree needs extra rules; it applies to files below that
directory. Use the prompt itself for a one-off requirement that should not
become repository policy.

Project-local skills in `.agents/skills/` provide focused workflows:

- `labops-structure` routes new components and application onboarding through
  the repository's ownership and acceptance boundaries;
- `labops-versioning` handles pinned application and infrastructure dependency
  updates;
- `labops-documentation` keeps owning runbooks and rebuild documentation
  aligned with configuration changes.

Do not use chat history as a runbook. When a prompt reveals a reconstruction
prerequisite, capture it in the owning README and update the rebuild runbook if
it changes dependency order or cross-system recovery.
