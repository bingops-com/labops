# Credential observability and resolution proposals

LabOps owns the declarative configuration in [`credgraph.yaml`](../credgraph.yaml)
and the [`Credential observability` workflow](../.github/workflows/credgraph.yml).
GitHub Actions runs it; neither Argo CD nor a Kubernetes workload owns this tool.
It does not change `labprod`, `labmgmt`, Terraform state or deployed applications.

## Scope and existing tools

Presence/reference reconciliation is a small part of secrets as code: compare
static workflow references with authorized GitHub secret metadata. A reference
without an available secret can be missing; a secret without a static consumer is
only an unused candidate. Repository, environment and organization scope must be
distinguished. This MVP does not resolve organization-secret availability.

Do not rebuild secret generation, a vault or a synchronization engine here.
[SecretZero](https://secret0.com/use-cases/github-actions/) already provides
declarative GitHub secret provisioning and supported lifecycle operations;
[ESO PushSecret](https://external-secrets.io/latest/provider/github/) distributes
secrets to GitHub. [GitGuardian NHI Governance](https://docs.gitguardian.com/nhi-governance/discover-your-nhis)
also covers inventory, permissions and validity. No automatic integration with
these products is claimed. Resolution plans hand supported lifecycle work to an
existing tool; choosing/installing such a tool is a separate change.

CredGraph's role here is the evidence chain from workflow/job to API action,
destination and inferred permission, compared with available provider metadata.
It distinguishes a dispatch identity failure from missing package Actions access.
It must not guess an identity from a secret name or inspect stored secret values.

## Execution and isolation

The audit runs daily at 06:17 UTC, manually, and when relevant workflows/config or
integration code changes on `master` or in a pull request. CredGraph source is
pinned to commit `19d36fa30319efec48027a9dca3db2d8fad4fec4` in `0xBingo/credgraph`;
update it only after reviewing upstream changes and running offline validation.
Actions are pinned by commit too. Rebuilding needs GitHub-hosted runners, that
public source revision, the declared Go toolchain and its pinned Go modules.

| Job | Credentials and authority | Result |
| --- | --- | --- |
| `audit` | `GITHUB_TOKEN` with Contents: read; optional dedicated metadata-reader token only on trusted `master` events | `discover`, `audit --dry-run`, manual `plan`; JSON artifacts and numeric summary |
| `propose` | Separate ephemeral `GITHUB_TOKEN` with Contents: write and Pull requests: write | One fixed review-plan file on one fixed branch and a resolution PR |
| `notify` | Contents: read for trusted helper checkout; Discord webhook only in the notification step | Counts and review links to the explicitly configured Discord destination |

Checkouts never persist Git credentials. Pull-request runs cannot access the
optional reader secret or enter the write/notification jobs. Only `push`,
`schedule` and `workflow_dispatch` on `refs/heads/master` may create proposals or
send notifications; the helper checks this independently of workflow conditions.

Successful collection is not a clean audit. Findings remain advisory: unsupported
references, scripts and metadata are UNKNOWN. Fatal collection/processing errors
fail the job; the Discord path can report that no diagnostic was established.

## Coverage and reader authorization

The default `GITHUB_TOKEN` is sufficient to check out this repository, but its
Contents: read permission does **not** grant Secrets: read or organization PAT
metadata access. Expect partial inventory and UNKNOWN with that token. An API
authorization failure must never become MISSING or an invalid-token claim.

The owner can optionally configure `CREDGRAPH_READER_TOKEN` in LabOps Actions
secrets using a separately provisioned, least-privilege reader credential:

- Purpose/consumer: GitHub metadata GETs in the trusted `audit` step only.
- Minimum access: Secrets: read for `bingops-com/labops`; environment metadata
  requires its corresponding repository authorization. The organization PAT
  inventory additionally needs an authorized GitHub App with Personal access
  tokens: read for `bingops-com`. Do not grant secret writes, administration,
  package writes or Actions execution to obtain an audit.
- Owner/storage: LabOps repository owner; recoverable source in the owner's
  password manager or existing credential issuer, with only the delivered reader
  token in the Actions secret. No value or private key belongs in Git/chat.
- Creation/rotation: provision through the issuer's supported process. Personal
  PAT creation remains human-assisted; PATs alone cannot read the organization
  PAT inventory. Prefer short-lived App credentials where existing authentication
  automation can supply/refresh them. This integration does not create that
  automation or pretend an installation token stored once stays valid indefinitely.
- Recovery: reissue with the same restricted identity from the recorded issuer
  if the value cannot be recovered; replace the Actions secret using the owner's
  normal secure channel. Keep the association and issuer ID in reviewed metadata,
  never infer them from the secret's name.
- Safe verification: inspect the numeric job summary and whether inventory is
  partial. Do not print the token or use a write probe.

`GITHUB_TOKEN` has a declared built-in binding. Other PAT/App/secret bindings must
be explicitly registered by the owner after confirming the identity. No personal
PAT association is pre-populated. Listing a secret only proves presence at that
location; its `created_at`/`updated_at` are not an expiration date. GitHub does not
return its value. Known expiry requires issuer metadata for an explicitly bound
credential. GHCR package Actions access remains a separate, manually verified
boundary in this MVP.

## Discord notification setup

`CREDGRAPH_DISCORD_WEBHOOK` is optional and is never passed to the reader or PR
publisher. This is a new, explicit CI notification destination, independent of
the retired Discord bot/application; no old bot, role, channel or webhook is
restored automatically.

The LabOps owner chooses the destination channel and creates an incoming webhook
through Discord's supported channel settings. Creating the webhook requires the
owner's Manage Webhooks permission in that channel; delivering a message uses
only the resulting URL. Store the recoverable URL in the owner's password manager
(suggested record name: `LabOps / CredGraph Discord notification`) and deliver it
as the repository Actions secret `CREDGRAPH_DISCORD_WEBHOOK` through a secure UI
or existing secret-management tool. The suggested record is a prerequisite to
create, not a claim that it already exists.

Only `https://discord.com/api/webhooks/...` destinations are accepted, with no
redirects. Messages contain status counts, the workflow URL and the resolution
PR URL when available; no values, secret names, credential IDs or scope lists.
Mentions are disabled. The webhook URL never appears in messages or logs.

Alerts are sent for new/changed findings, blocked PR creation, or unavailable
audits. An explicit manual run can resend existing findings for verification.
Identical successful scheduled scans neither create another commit nor send
another alert. An unavailable webhook produces a non-sensitive setup notice;
GitHub's summary and checks remain available.

To rotate/recover the notification credential, the owner creates a replacement
webhook in the chosen channel, updates the password-manager record and Actions
secret, manually runs the audit and confirms the counts/link message, then deletes
the old webhook after successful delivery. A failure before delivery leaves the
old endpoint available for owner-managed recovery; the workflow never deletes it.

## Resolution through PR

Only `automation/credgraph-remediation` and
`credential-plans/credgraph.json` are writable by the integration helper. An
existing branch with unrelated changes causes a closed failure, not a force push.
It opens or updates one PR to `master`; it never merges a PR. Stable metadata
fingerprints exclude timestamps and raw response/diagnostic text, preventing
daily duplicate commits and PRs. Changed statuses, sources or candidate grants
produce an updated proposal. A closed PR can be proposed again while unresolved;
clean collection does not automatically close an existing review.

The JSON is a declarative **manual review proposal**, not runtime inventory and
not an executable approval. It contains selected findings, source locations,
reported grants, inferred requirements and proposed manual steps. Raw inventory,
verification timestamps and full evidence stay in the seven-day run artifacts,
never in Git. Latest artifacts remain linked from the workflow page. Artifacts
can include metadata names/locations and are visible to users who can access the
repository's Actions artifacts; this repository is public.

For PR creation, the repository/org must permit GitHub Actions to create pull
requests. The repository owner manages this external setting in Actions settings.
Its purpose is this one proposal job; minimum token permissions are the two job
permissions above. Recovery is to restore that setting under the same org policy,
not to substitute a broader administrator PAT. The workflow cannot enable its
own authority. PRs created using `GITHUB_TOKEN` may not trigger subsequent PR
workflows automatically; an operator must arrange the normal required checks
before considering a merge.

Review the artifact evidence and explicit bindings. A MISSING finding proposes
confirming location/identity and supported creation/distribution. EXPIRING/EXPIRED
proposes replacement, secure distribution, verification of all consumers, and
revocation only after success and approval. UNKNOWN requests missing evidence.
OVERPRIVILEGED is a scope-review candidate, not an instruction to remove grants.

**Automatic real rotation is disabled.** Merging the review JSON does not issue,
rotate, revoke, broaden permissions, run consumers or change any secret. The
published CredGraph executor supports only synthetic rotation; real GitHub PAT
creation and unsupported GHCR changes stay manual. A future executor requires a
reviewed typed provider adapter, exact-plan approval, explicit target allowlists,
secure distribution, verification and a stop on partial failure. Do not replace
those conditions with a generic shell command or merge-to-rotate shortcut.

## Verification, recovery and reconstruction

Offline checks (no provider credentials or live audit):

```sh
yamllint credgraph.yaml .github/workflows/credgraph.yml
python3 -m unittest discover -s .github/scripts/tests -p test_credgraph_ci.py -v
```

After the integration is merged and execution authorized, run `Credential
observability` from GitHub Actions. Verify that only metadata GETs occur in audit,
UNKNOWN coverage is visible, the PR changes only the fixed plan path, and Discord
contains only counts/links. Do not paste raw report contents into public messages.
If the proposal branch has unexpected changes, stop and inspect it; preserve
human work. Retry after an API conflict with fresh state, never force-update it.
Missing metadata or webhook permissions require owner action, not self-escalation.

Reconstruction answers:

- A new operator can rebuild from the workflow, pinned source and this runbook.
- Non-Git inputs are the optional reader credential, Discord webhook and Actions
  PR-creation setting; their owners, minimum access and recovery are documented
  above. Baseline read-only reports require no new long-lived credential.
- Reads are repeatable; identical proposals are no-ops; partial PR creation is
  recoverable on the next authorized run. Failed/ambiguous writes stop for review.
- GitHub Actions owns this CI path; existing issuers/secret tools own lifecycle;
  the owner reviews proposals. It is not a cluster bootstrap dependency.
- Numeric summaries, fixed-path PR diffs and Discord count messages provide safe
  verification without disclosing values.

Disable the workflow or revert its integration to stop collection/notification;
close the review PR after owner assessment. Revoke the optional reader/webhook at
their issuers if retiring them. No production cluster rollback is involved.
