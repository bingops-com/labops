# Offboard read-only pilot for LabOps

This optional, manually dispatched CI report checks the declared Arcade dependency
boundary for `games-labprod`, `slots-labprod` and `cka-labprod`. It is an advisory
inventory, not an authorization to retire a workload. The last identity now belongs
to KubeQuest: its current source is `apps/workloads/kubequest/labprod`, its Argo
manifest is `apps/gitops/clusters/labprod/kubequest.yaml`, and namespace `cka` is
retained. Do not recreate the former `apps/workloads/cka` layout.

## Ownership and reconstruction

The LabOps maintainer owns this CI integration, its allowlist and declared
relationships. Offboard is a build-time CLI dependency, not a deployed component.
There is no new namespace, operator, database, HTTP service, SSO provider, persistent
volume or runtime credential. Production bootstrap order and data recovery remain
owned by the existing [GitOps runbook](../../docs/gitops-applications.md) and
[backup lifecycle](../../docs/backup-lifecycle.md). This job is not a prerequisite
for reconstruction and does not gate deployment or reconciliation.

Everything needed to reproduce the pinned CLI is versioned here:

| File | Ownership / purpose |
| --- | --- |
| `source.json` | Offboard version, immutable source commit, archive checksum and per-file SHA-256 allowlist; authoritative tool pin |
| `source.tar.gz` | Minimal reviewed Go runtime source, module checksums and Apache-2.0 notices; no tests, fixtures, CI scripts, credentials or application inputs |
| `LICENSE`, `NOTICE` | License and provenance preserved for this source distribution |
| `actions.json` | Immutable GitHub Action commits used by the manual workflow |
| `inventory.yaml` | Explicit app/resource/external consumer declarations, using original LabOps paths |
| `scope.json` | Approved first-party source locations and the limitations included in every report |
| `requirements.txt` | Pinned PyYAML parser for the projection helper |

The snapshot is Offboard `0.1.0-alpha.1`, exported from immutable objects in the
maintainer's local personal project. It is not presented as a published upstream
release. The CLI builder verifies the archive, exact file allowlist and every file
checksum, rejects links/path escapes, and builds only that source. Go generation,
application scripts, Helm, Kustomize plugins and repository instructions are not
executed. Verify a replacement source commit, license and semantic changes before
updating the archive and all hashes atomically. Never replace the pin with a
floating branch or an unverified download URL.

Publishing this directory also publishes the included Offboard Go source. The
first push/PR to public LabOps therefore requires explicit publication approval,
in addition to LabOps's usual push/deployment authorization boundary.

## Approved input boundary

The helper reads only the allowlisted first-party YAML and local declarative
inventory. It creates a temporary projection containing resource identities,
selectors and supported reference structure. It excludes Secret/credential-named
files, environment files, state and client configurations. Secret objects under
ordinary filenames retain metadata only. ConfigMap/Secret data, annotations,
commands, arguments, images, Helm values and literal environment values are not
copied; a redacted marker preserves the need to review literal environment settings.
The original checkout is not modified. The temporary projection is deleted on exit
and is never uploaded as an artifact.

Reports cite original repository paths and document-start lines; declaration
citations point back to `inventory.yaml`. Terraform/DNS declarations attest only
that their declared source file exists: its contents, providers and state are not
read or evaluated. The `arcade-persistent-data` external node is a protection
boundary, not an invented list of generated PVC identities.

The wrapper executes only `offboard analyze` and `offboard plan`. It passes no
GitHub token, model token, kubeconfig or Terraform environment to the CLI. AI,
`propose`, draft-PR publication, sync, live queries and deletion are unavailable
through this workflow. The agent remains optional in the standalone product and
is deliberately outside this integration.

Because this is a partial projection, every removal candidate is strengthened to
`REVIEW`; existing `KEEP` and `BLOCKED` decisions remain protected. Each report
carries `mode: read-only`, `proposals_enabled: false`, `agent_enabled: false` and
explicit coverage limitations. Games/Slots multi-source Helm, Argo renderer
options, KubeQuest wrapper patches, generated Secrets/PVCs, historical backup
objects and runtime consumers require independent operator investigation. A
successful job means that the report ran and the declared protection checks
passed, not that any application can safely be retired.

For every selected consumer, the shared `games/arcade-postgresql` Cluster,
`arcade-postgresql` Barman ObjectStore and `arcade-postgresql-daily` ScheduledBackup
must be `KEEP`. Missing or changed identities fail the job instead of silently
accepting stale inventory. This checks declarative relationships, not live
readiness, WAL freshness or restore usability; the owning
[Arcade runbook](../../apps/workloads/arcade/README.md) governs those operations.

## Run locally

Use Python 3.12+ with PyYAML 6.0.3 and a working Go 1.26+ toolchain. The hosted
workflow declares Go 1.27.5. The native VM's tool pins are not changed by this
integration. The CLI build defaults to offline module/cache use:

```sh
python3 .github/scripts/offboard-report.py --app all
```

If the pinned public Go modules are not already cached, an operator may explicitly
permit their download from `proxy.golang.org`; checksums remain enforced:

```sh
python3 .github/scripts/offboard-report.py --app all --allow-module-downloads
```

The analysis phase itself stays offline. The temporary CLI environment is stripped
of inherited credentials and agent options. Raw subprocess diagnostics are
suppressed so errors cannot echo sensitive configuration. Controlled boundary
errors identify unsupported input/checksum/toolchain conditions without values.

Default reports are regenerated under the already-ignored `.runtime/offboard/`.
Retries overwrite only these derived reports atomically; they never alter desired
state, credentials, data or backups. Use a fresh output subdirectory for a
single-consumer run to keep it separate from an earlier all-consumer report:

```sh
python3 .github/scripts/offboard-report.py --app cka-labprod --output .runtime/offboard/kubequest
```

Run the boundary suite without a model, cluster or cloud account:

```sh
python3 -m unittest discover -s .github/scripts/tests -p test_offboard_report.py -v
```

## Hosted workflow and recovery of inputs

After an explicitly authorized publication, use **Actions → Offboard read-only
inventory → Run workflow** and select `all` or one of the three declared consumers.
The job checks out its selected revision without persistent credentials, runs the
boundary tests, builds the checked source and uploads only six JSON reports plus
the summary for an all-consumer run. Artifacts expire after seven days. The report
folder is fresh on each hosted run. No push or pull-request trigger is declared.

| Input outside the checkout | Classification and recovery |
| --- | --- |
| Go/Python toolchains and PyYAML/public Go modules | Public, pinned build dependencies. CI provisions the declared versions; local operators use their managed toolchain/cache. Restore by rerunning the declared setup; no private credential is required. |
| GitHub checkout token | Ephemeral platform-generated access, restricted to `contents: read`. GitHub owns creation/expiry; it is not persisted or passed to Offboard. No manually stored token or rotation process is introduced. |
| Reports / temporary build | Disposable generated output. Regenerate from the same Git commit; these are not recovery sources or retirement approvals. |

No new private input is needed. Runtime database credentials, Terraform state and
backup recovery stay with their existing owners and are never consumed here.
If a source path or dependency changes, update the inventory/allowlist through a
reviewed LabOps change and rerun. Missing inputs/checksum failures are safe to retry
once corrected. There is no action to resume in production after a failed job.

## Initial local verification

The pilot was exercised locally against the current `master` input set, including
the retained KubeQuest identities. The 16 boundary tests passed, and both native
commands produced reports for all three consumers. The shared Cluster, ObjectStore
and ScheduledBackup stayed `KEEP`; unsupported or unresolved relationships stayed
`REVIEW`/`BLOCKED`. YAML linting passed. No deployment manifest was changed.

The preconfigured local actionlint 1.7.7 executable is zero bytes, so it could not
provide a real local workflow-lint result. The repository's existing CI downloads
and verifies a working pinned actionlint after an authorized push. Hosted execution
of this new manual workflow has not yet been claimed or performed.
