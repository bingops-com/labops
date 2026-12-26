# Kubernetes VLAN 10 static address reservations

Proxmox owns the `192.168.10.0/24` gateway `192.168.10.1` on `vmbr0.10`.
The declared VLAN routing role does not provide DHCP. Do not reuse an address
based only on a failed ping; consult these reservations, VM/container NIC and
cloud-init configuration, CAPI and live neighbor discovery. The Livebox remains
the upstream router on a different subnet and needs no KubeQuest change.

| Address | Owner | Source / recovery |
| --- | --- | --- |
| `192.168.10.1` | Proxmox VLAN router | `ansible/roles/proxmox_vlan_router` |
| `192.168.10.11`, `.21`, `.22` | Retained kubeadm VMs 210, 211, 212 | Existing Proxmox cloud-init configuration; outside KubeQuest lifecycle |
| `192.168.10.150` | labmgmt, VM 150 | `terraform/proxmox` and retained state |
| `192.168.10.151` | labprod | `capi/clusters/labprod.yaml` |
| `192.168.10.160` | labprod DNS VIP | Owning Kubernetes network configuration |
| `192.168.10.170` | Native Dev VM 160 | `terraform/dev-vm`; offline restore copies must remain disconnected |
| `192.168.10.180` | KubeQuest gateway VM 700, MAC `02:ca:90:00:02:bc` | Private KubeQuest `controller/main.tf` and `controller/runner/provision.py` |

The KubeQuest reservation replaces its conflicting use of `.22`; it does not
move or delete the retained kubeadm VM 212. Before assignment on 2026-12-14,
the operator checked VM/container configured addresses and active labprod
addresses; a targeted ARP control saw a responder on occupied `.22` and none
on `.180`. No DHCP service listened on the host. This observation is dated,
not a substitute for rechecking inventory during reconstruction.

Git owns this reservation and the private source owns both guest networking and
the SSH target. No new credential, external router setting or generated DHCP
state is introduced. Existing Proxmox/controller credential and state recovery
remains in the [KubeQuest runbook](../../apps/workloads/kubequest/README.md).
Only the existing singleton controller creates/destroys its attributed disposable
VMs; do not adopt or mutate the legacy training nodes. Rebuilding the guest from
its retained controller state preserves the allocation. Reconcile inventory
before restoring state; never start an independent writer or empty state.

After creating the gateway, verify its address/MAC through the trusted guest
agent and require SSH to match that agent-enrolled key. Run the three-case
acceptance and confirm complete VM cleanup before claiming qualification.
