# Credential lifecycle: private staging pilot

CredGraph remains the read-only inventory and permission model. The real first
lifecycle operation is intentionally separate from that audit: stage a **new**
GitHub Actions repository secret from an exact, issuer-provisioned Bitwarden
Secrets Manager revision, using a local operator process. This supports creating
a destination secret and preparing a rotation without replacing the active
credential. It is not a new secret store and does not mint a personal PAT.

## Boundary and deployment status

- No CI, GitOps, agent, schedule, workflow dispatch, live test or automatic
  invocation. The daily audit remains unchanged. CI only runs fake-provider tests.
- Pilot only: an owner-controlled disposable **private** repository, no running
  automation or untrusted code, synthetic opaque credentials, single writer.
  The existing public infrastructure repository is not an allowed destination.
- Explicit dedicated BWS read-only machine account, restricted to the isolated
  pilot project; independently provisioned GitHub App installation token
  constrained to that repository (Secrets: write, Metadata: read). No broad PAT,
  no shared reader token, no existing Kubernetes BWS bootstrap token reuse.
- Trusted operator, trusted versions of Python 3 (Linux), `bws` and `gh`, private
  local execution host. Keep crash dumps, tracing, process inspection, debug
  logging and other users away from this process. Secret values are handled in
  process memory only; Python does not guarantee memory zeroization. Child
  environments are separated and CLI output/errors are suppressed.
- Config, plan, approval, state, and all detailed evidence are private and must
  never enter public Git/PRs/logs/artifacts. The tool requires owner-only files
  (0600) and directories (0700). It has no publication feature.

## Review, plan and stage

First run the existing private `credgraph discover`, `audit --dry-run`, and
`explain` for the relevant registered credential. Verify exact issuer, scope,
all consumers and permissions. UNKNOWN means incomplete evidence, not permission
to rotate. Issue a replacement at the credential issuer; store it as a separate
BWS item, leaving the old item and credential active. Use a harmless synthetic
value for the first pilot. A source must be a single-line opaque credential
(ASCII printable, no whitespace); multiline keys and other formats are refused.

Use a new private directory outside the checkout, or under the Git-ignored
`.runtime/`; substitute only the values obtained through owner-authorized private
metadata. The following is an entirely synthetic schema example; it will not
select any actual account or repository:

```json
{
  "version": 1,
  "repo": "example/disposable",
  "repo_id": 12345,
  "source_project": "11111111-1111-4111-8111-111111111111",
  "source_secret": "22222222-2222-4222-8222-222222222222",
  "source_revision": "2026-12-30T12:34:56.123456Z",
  "consumer": "fixture.yml",
  "mode": "stage-rotation",
  "previous_secret": "PREVIOUS"
}
```

`mode: create` uses `previous_secret: null`. `stage-rotation` requires the old
name to exist. Neither mode replaces it. The operator owns the policy and
registers the issuer identity and permissions in CredGraph separately; this
pilot does not automatically infer them from the BWS value or the GitHub target.

```sh
umask 077
mkdir -m 700 .runtime/credgraph-stage
# Save the reviewed private policy.json with mode 0600 in this directory.
python3 hacks/credgraph-stage.py plan \
  --policy .runtime/credgraph-stage/policy.json \
  --plan .runtime/credgraph-stage/plan.json
# Inspect the private plan locally. The plan operation is offline and reads no values.
# Only after approving its exact operations and digest, inject the two dedicated
# tokens privately into the environment from the operator's credential manager.
# Never put tokens on the command line, in shell history or in the policy.
python3 hacks/credgraph-stage.py apply \
  --policy .runtime/credgraph-stage/policy.json \
  --plan .runtime/credgraph-stage/plan.json \
  --approve '<reviewed exact plan digest>' \
  --state-dir .runtime/credgraph-stage
```

Required environment variable names: `BWS_ACCESS_TOKEN` and
`CREDGRAPH_STAGE_GITHUB_TOKEN`. These are **operator** credentials, not the
credential being staged. Apply regenerates the canonical plan from the trusted
policy, checks exact digest approval, one-hour expiry, repository ID, privacy and
archive state, complete GitHub secret-name metadata and exact source revision.
A unique random staging name is fixed in the reviewed plan. Only `bws secret get`
and fixed GitHub metadata reads are used before the stage write. `gh secret set`
reads its value on stdin and encrypts locally; its output is discarded. The
separate source and target identities never share a subprocess environment.

GitHub's API is an upsert, not an atomic create-if-absent. Rechecking before
writing plus a random fresh name does not remove a concurrent writer race.
A private isolated test repository and exclusive operator access are required.
Do not use the script for concurrent or live production consumers.

A successful result means `staged_metadata_only`: the staging name appeared in
the target inventory and the previous names were preserved. It is **not** proof
of the secret value, token grants, old credential validity, runtime health, or
consumer switch. The tool cannot read back GitHub secret contents. A fixed
creation receipt is retained locally; no value or provider body is persisted.

## Rotation promotion and recovery (separate approval)

1. Review the new staged binding and the actual issuer permissions. Test every
   intended consumer in isolation with a separately approved narrowly-scoped
   check; never issue a live dispatch just to prove a credential works.
2. Review a consumer change using the new secret reference, and switch through
   the usual repository PR and deployment process. Test actual outcomes. Keep
   the old secret, issuer identity and rollback path intact until validation.
3. Only after all consumers verify and unknown/external consumers are reviewed,
   separately approve retirement at the issuer and deletion of the old location.
   No automatic deletion, scope edit or revocation is implemented here.
4. If any step fails or is interrupted, the exclusive durable claim blocks
   replay. Even a failed write may have reached GitHub. Inspect the exact private
   stage metadata and journal; do not delete the claim or blindly retry. If a
   stage exists, reconcile it manually before creating a new plan. Clean private
   temporary CLI homes after a crash using the trusted operator account.

## Next increments

- Validate the real adapter with the disposable repository and a synthetic value
  before allowing any production scope. No such live test is claimed yet.
- Prefer per-job, short-lived GitHub App tokens or workload federation over
  storing rotating personal PATs when the workflow supports them. A PAT's
  issuance and scope change stay human-assisted. The Bitwarden CLI's create/edit
  takes value arguments: do not automate that through a plaintext argv. Evaluate
  an issuer-native SDK/SecretZero adapter with reviewed safe transport instead.
- Add issuer-specific creation and all-consumer verification, durable private
  state per credential and a separately authorized promotion/revocation stage.
  Do not enable a generic arbitrary-command or agent-powered write executor.

## Tests

```sh
python3 -m unittest discover -s hacks/tests -p test_credgraph_stage.py -v
```

Tests use deliberately synthetic policy/values, mocks and executable fake CLIs.
They exercise the actual entry point, digest/expiry/replay, source drift,
private target, collisions, complete metadata, uncertain writes, previous-secret
preservation, and redaction. No provider credentials or real network calls.

References: [BWS CLI](https://bitwarden.com/help/secrets-manager-cli/),
[`gh secret set`](https://cli.github.com/manual/gh_secret_set),
[GitHub Actions secrets API](https://docs.github.com/en/rest/actions/secrets).
