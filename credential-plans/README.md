# Credential remediation proposals

`credgraph.json` is reserved for the fixed CredGraph automation branch's manual
review proposal. It is not a secret store, live inventory or authorization to
execute a rotation. Merging it alone has no lifecycle side effects.

Review findings and bindings against fresh workflow artifacts, then use an
existing supported issuer/distribution tool for an explicitly approved operation.
Never add secret values, ciphertext, private keys or full runtime snapshots here.
The owning procedure, authority, recovery and safe verification steps are in
[the CredGraph runbook](../docs/credgraph.md).
