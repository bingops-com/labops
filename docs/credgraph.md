# Credential observability: private audit, aggregate reporting

LabOps owns [`credgraph.yaml`](../credgraph.yaml), the pinned
[`Credential observability` workflow](../.github/workflows/credgraph.yml) and its
constrained helper. GitHub Actions owns this CI path; existing issuers/secret
management tools own credential lifecycle. It is not a Kubernetes workload or
cluster bootstrap prerequisite.

## Report-only defaults on every event

Pull requests, pushes to `master`, schedules and ordinary manual runs are all
**report-only**. Merely configuring a token/webhook, running on `master`, finding
an issue or failing the audit does not authorize PR publication or Discord.

A manual `workflow_dispatch` on `master` has two independent boolean inputs:

| Input | Default | Explicitly enables |
| --- | --- | --- |
| `publish_pr` | `false` | A draft PR containing aggregate counts only |
| `notify_discord` | `false` | A Discord message containing aggregate counts and links only |

Both workflow job conditions and the helper enforce these inputs. Opt-ins are
accepted only for a trusted manual default-branch event in `bingops-com/labops`;
setting environment flags on a push, schedule, PR or another branch is refused.
Choosing one input does not enable the other. The audit job has Contents: read.
Only the skipped-by-default publication job requests Contents: write and Pull
requests: write. No job merges PRs or executes credential lifecycle operations.

The audit runs daily at 06:17 UTC and on relevant workflow/config/helper changes.
CredGraph source is pinned to commit `19d36fa30319efec48027a9dca3db2d8fad4fec4` in
`0xBingo/credgraph`; action dependencies are pinned by commit too. Rebuilding needs
those sources, the declared Go toolchain and pinned Go modules. Checkouts never
persist Git authentication; PR runs never receive the optional metadata reader.

## Private details and public counts

Real credential inventory, permission grants, identities, secret names,
source/evidence locations, targets and detailed findings must **never** be
uploaded to this public repository, its PRs, logs, summaries or Actions artifacts.
The rule applies even after an explicit publication/Discord opt-in.

The CI reader writes only to `$RUNNER_TEMP/credgraph-private` with `umask 077`,
owned directory mode 0700 and file mode 0600. The helper requires those permissions
and derives an exact aggregate-only schema into a disjoint public directory.
An `always()` cleanup deletes the detailed files, including after audit failure.
The runner's detailed reports are ephemeral; no private retention backend is
configured or implied.

Only `$RUNNER_TEMP/credgraph-public/aggregate.json` may be uploaded (seven-day
retention). There is no wildcard artifact path or fallback upload of raw files.
The public file contains fixed status counts, confirmed/review totals, aggregate
coverage and a fingerprint derived solely from those counts. The public reader
rejects extra keys, inconsistent totals, malformed counts or an altered schema
before any external call. PR bodies, diffs, summaries and Discord use that same
validated aggregate schema. Raw diagnostics and provider/transport errors are
never echoed.

For detailed investigation, an authorized operator runs the reader locally and
keeps the JSON in an operator-owned, Git-ignored private directory such as
`.runtime/credgraph-private/` (0700/0600), or a separately approved private storage
system. This directory is not a publication source. Do not copy its contents into
public comments/artifacts or substitute a public artifact service for private
retention. No real secret values are requested by discovery in either mode.

## UNKNOWN coverage is not a confirmed issue

| Classification | Statuses | Interpretation |
| --- | --- | --- |
| Confirmed findings | MISSING, INSUFFICIENT, EXPIRING, EXPIRED | Established by the evidence accepted by the audit engine; totals count findings, not unique credentials |
| Review candidates | OVERPRIVILEGED, UNUSED_CANDIDATE | Heuristic candidates requiring review of dynamic/external consumers; no automatic reduction or removal |
| UNKNOWN coverage | UNKNOWN and/or incomplete inventory | Missing evidence; neither a confirmed credential failure nor an all-clear |
| Covered dependency | OK | Resolved dependency covered by available metadata; not proof of complete runtime health |

UNKNOWN-only reports never trigger a publication PR, even with `publish_pr=true`.
An explicitly opted-in Discord report can communicate UNKNOWN coverage, with its
own count and an explicit missing-evidence explanation. Audit failures report
that no diagnostic could be established. They never become confirmed issues.

## Existing capabilities and coverage limits

This control reconciles workflow references with authorized metadata and models
workflow/job → API action → target → inferred permission. Do not rebuild a vault,
generator or synchronization engine here. [SecretZero](https://secret0.com/use-cases/github-actions/)
already handles declarative GitHub provisioning and supported lifecycle work;
[ESO PushSecret](https://external-secrets.io/latest/provider/github/) distributes
to GitHub; [GitGuardian NHI Governance](https://docs.gitguardian.com/nhi-governance/discover-your-nhis)
covers inventory, validity and permissions. None is automatically installed or
invoked by this integration.

GitHub secret metadata cannot establish its stored PAT identity or expiration.
A present secret may contain an expired credential. Issuer metadata plus an
explicitly registered binding is required. No personal PAT binding is inferred
from a secret name. `GITHUB_TOKEN` has a declared built-in binding. Organization
secret availability, dynamic scripts/references, runtime token grants and live
GHCR package Actions access remain unverified where the adapter cannot read them.
An invalid dispatch identity and missing package Actions access are separate
boundaries. Do not treat either as permission to rotate or broaden a token.

## Optional credentials and external prerequisites

Baseline reporting requires only GitHub's ephemeral Contents: read token. It
usually cannot list repository secrets or organization PAT metadata, so partial
coverage is expected. An authorization failure stays UNKNOWN.

Optional `CREDGRAPH_READER_TOKEN`:

- Purpose/consumer: metadata GETs in the trusted default-branch audit step only;
  never PR publication or notifications.
- Owner/minimum access: LabOps owner; Secrets: read for the audited repository.
  Organization fine-grained PAT metadata additionally requires an authorized
  GitHub App with Personal access tokens: read. Do not grant secret writes,
  administrator access, package writes or Actions execution for an audit.
- Storage/recovery: existing owner-controlled credential issuer/password manager;
  deliver the reader token through the Actions secret. Recover or reissue at that
  issuer and replace it securely; never store the value in Git/chat.
- Creation/rotation: use the issuer's supported process. Personal PAT creation is
  human-assisted. Prefer short-lived App credentials when existing automation can
  refresh them; this integration does not pretend a once-stored installation
  token remains valid forever or mint credentials during audit.
- Verification: aggregate coverage/collection status only. Keep detailed token
  metadata private; never print a token or perform a write probe.

Optional `CREDGRAPH_DISCORD_WEBHOOK`:

- Purpose/consumer: deliver aggregate counts/links only, exclusively after the
  separate `notify_discord=true` manual opt-in.
- Owner/minimum access: LabOps owner chooses the destination channel and creates
  an incoming webhook using Manage Webhooks in that channel. Delivery needs only
  that webhook URL. This does not restore any retired Discord bot/application.
- Storage/recovery: owner password manager, then the named Actions secret through
  a secure UI/existing secret tool. Suggested record name: `LabOps / CredGraph
  Discord notification` (a record to create, not a claimed existing secret).
- Creation/rotation: replace at Discord, update secure storage and the Actions
  secret, explicitly opt into one verification message, then retire the old
  endpoint after success and owner approval. The workflow never deletes it.
- Verification: only counts and review links in the chosen channel. Webhook URLs,
  secret names and identity/grant details are never sent. Mentions and redirects
  are disabled; only `https://discord.com/api/webhooks/...` is accepted.

For opted-in publication, the owner must permit GitHub Actions to create PRs in
repository/org settings. The helper cannot enable its own authority. It is
restricted to `automation/credgraph-report` and `credential-reports/credgraph.json`;
that JSON is aggregate counts, never a resolution plan or approval. Unrelated
branch changes stop publication. Identical counts are no-ops; changed private
identities/grants with unchanged counts deliberately do not change the public
fingerprint. Review private reports for actual diagnosis.

PRs remain draft, are never automatically merged, and authorize no credential
operation. Bot-token PR events may not trigger subsequent checks automatically;
the owner arranges required checks before considering a merge. Restoring the
owner-managed PR setting is the recovery procedure, not replacing the bot token
with a broader administrator PAT.

## Validation and reconstruction

```sh
python3 -m unittest discover -s .github/scripts/tests -p test_credgraph_ci.py -v
yamllint -d '{extends: .yamllint, rules: {line-length: disable}}' credgraph.yaml .github/workflows/credgraph.yml
```

Tests exercise both actual workflow job guards and helper guards for all event
classes/defaults, independent opt-ins, UNKNOWN-only behavior, private file modes,
aggregate-only publication, cleanup after failure, canary exclusion, fixed write
paths, idempotence and redirect/error-body boundaries. The scoped yamllint override
avoids the repository's existing maximum-length-zero setting warning on every line.

A new operator can reconstruct from Git and the pinned dependency revisions. The
optional credentials and Actions PR setting are the only non-Git prerequisites;
ownership, minimum authority and recovery are documented above. CI is independent
of `labprod`/`labmgmt` and introduces no cluster lifecycle dependency. Reads and
aggregate derivation are repeatable; partial publication retries with fresh state,
never a force push. Numeric reports provide safe verification without details.

Detailed read-only validation remains private; only aggregate counts for the blog,
portfolio and KubeQuest checks may be shared. Missing bindings, unavailable issuer
metadata or unsupported workflow patterns must remain UNKNOWN rather than inferred
health/failure. Do not execute builds/dispatches or use any discovered credential
to validate a consumer.

The recorded [aggregate validation results](credgraph-validation.md) distinguish
confirmed findings, review candidates and incomplete UNKNOWN coverage.

**Unattended real rotation is blocked.** The separate [private staging pilot](credgraph-lifecycle-pilot.md)
allows an explicitly approved local operator to stage a new secret reference in an isolated
private repository; it is not invoked by this workflow. No issue, revoke, scope change, merge-to-rotate,
workflow dispatch or generic shell remediation exists here. Future lifecycle
execution requires a separately reviewed typed adapter, exact-plan approval,
allowlists, secure distribution and all-consumer verification before revocation.
Disable/revert this workflow to stop reporting; retiring optional reader/webhook
credentials remains an owner-controlled issuer operation.
