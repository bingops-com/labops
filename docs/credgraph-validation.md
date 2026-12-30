# Read-only integration validation: aggregate results

Validation performed on 2026-12-30 after the report-only/privacy regression tests.
Only workflow-source and provider-metadata GETs plus local `audit --dry-run` were
used. No workflow/build/dispatch was executed, no secret value retrieved, and no
credential was created, rotated, revoked or granted additional access.

| Integration | Workflow files | Confirmed findings | Review candidates | UNKNOWN findings | Inventory complete |
| --- | ---: | ---: | ---: | ---: | --- |
| Blog | 1 | 0 | 0 | 9 | No |
| Portfolio | 3 | 0 | 0 | 21 | No |
| KubeQuest | 1 | 0 | 0 | 25 | No |

These are finding counts, not counts of credentials. Successful read-only
collection does not establish that the integrations or credentials are healthy.
Missing bindings, unavailable issuer metadata and unsupported workflow patterns
remain UNKNOWN. Zero confirmed findings with incomplete coverage is not an
all-clear. No PAT identity or expiration was inferred from a secret's name or
timestamps, and no GHCR package permission was assumed.

Detailed source, evidence, inventory, grants, snapshots, exact source revisions
and reports were retained only in operator-owned, Git-ignored private storage
under `.runtime/credgraph-private/validation/`, with directories 0700 and files
0600. They are intentionally absent from this document and public artifacts/PRs.
The public report is limited to the aggregate table above. No new reader access
was provisioned or broadened to make these checks pass.

The previous queued CredGraph CI run with raw report uploads was cancelled;
its artifact inventory was empty at inspection. New CI uploads only validated
`aggregate.json` and deletes private temporary details in an always-run cleanup.
Publication and Discord remain separate explicit manual opt-ins, both defaulting
to false on every event. See [the owning runbook](credgraph.md).

## Private blog pilot: local reader prototype

A local reader prototype was compared with the pinned reader against the same
workflow sources, using metadata GETs and `audit --dry-run` only. It models positive
organization-secret availability filtered by repository, skips organization PAT
metadata requests without a registered PAT token ID, and adds a reviewed legacy
dispatch-action model. Arbitrary scripts and unknown identity/grants remain
UNKNOWN. Available names never identify stored values.

| Reader | Confirmed findings | Review candidates | UNKNOWN findings |
| --- | ---: | ---: | ---: |
| Pinned reader | 0 | 0 | 9 |
| Local prototype | 0 | 0 | 4 |

One reference has verified presence; zero personal credential identities have
been confirmed by the owner. The remaining coverage gaps comprise two provider
evidence findings, one unregistered identity and one uninterpreted script. Complete
collection of requested metadata does not establish credential health or grants.
No binding was invented to improve the counts.

The proposed identity association and its source/location remain solely in the
private operator registration file, unconfirmed and inactive. No real identifiers,
locations, grants or detailed findings are included here. The generic reader
correction is committed on a local prototype branch only; this does not change the
published/pinned CredGraph version or authorize its deployment. Tests cover shared
availability, registered scope/shadowing, freshness, foreign repositories, read-only
requests and refusal of organization-scoped rotation.
