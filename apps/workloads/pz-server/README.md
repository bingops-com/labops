# Legacy Project Zomboid namespace bootstrap

The legacy Helm workload has been removed from the Application sources during
retirement of `pz-bingops`. This Application now owns only the namespace,
Bitwarden mappings and token synchronization used by the retained GaaS
acceptance environment. It must not recreate the legacy StatefulSet or data
PVC. Do not remove those namespace credentials while acceptance still uses them.

The original world volume and the Gaming world volume are explicitly retired
with the world backup repository. See the
[retirement procedure](../gaas/production/retirement-pz-bingops.md). Historical
runtime pins and restore proofs are retained as documentation, not desired
instances. The shared operator, release catalogue, protected Terraform backend,
acceptance worlds and other backup prefixes remain separate owners.
