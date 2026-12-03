# Observability

`labprod` runs ECK-managed Elasticsearch, kube-prometheus-stack and Fluent
Bit. Grafana is private at `grafana.lab.bingo`, resolved by the production
Tailscale split-DNS service. Alertmanager's internal Hermes bearer and Elasticsearch client
passwords are delivered from the Bitwarden `labprod` project.

Argo CD owns the operator, configuration, monitoring and log-forwarding
Applications. Verify them without reading Secrets:

```sh
kubectl --context labprod get applications -n argocd-system monitoring-labprod eck-operator-labprod observability-config-labprod fluent-bit-labprod
kubectl --context labprod get elasticsearch,pods,pvc -n logging
```

Fluent Bit persists its tail database and filesystem backlog under
`/var/lib/fluent-bit` on each node. Its HTTP metrics endpoint is discovered by
Prometheus through a `ServiceMonitor`; the `LabOps / Logging` Grafana dashboard
shows collection/indexing throughput, retries, errors, dropped records and the
latest Elasticsearch logs. The `labops-log-pipeline` rules alert when Fluent
Bit is no longer scraped, stops reading container logs, encounters sustained
Elasticsearch errors, drops records or skips oversized lines.

Alertmanager routes notifications through the authenticated internal Hermes
receiver; Hubertnetes posts warning/critical incidents to **`「🚨」alertes` in
`〔🛟〕 labops`**. The three internal routes retain native grouping and critical
repeat timing but use the same Discord destination. `info`/`none` notifications
are excluded from Discord; their metrics and alert states remain in Prometheus.
The daily 07:42 report uses `「📊」status`, separately from live incident messages.
`「📦」software-updates` remains dedicated to versions and update actions.

Messages include the status, cluster, severity, namespace, grouped occurrence
count, summary, description, and dashboard or runbook links when supplied by
the alert. No additional Discord channel is required until a separate on-call
audience or retention policy is needed.

Gatus endpoint failures reuse the `applications` receiver instead of copying a
Discord token into the `gatus` namespace. Prometheus scrapes Gatus through
the workload-owned `ServiceMonitor`; two consecutive failed checks raise
`GatusEndpointDown`, and the next successful check produces the resolved
notification. A separate critical alert detects missing Gatus metrics. The
dedicated Bitwarden `hermes_alerts_relay_token` and the bot's own credential are
the notification inputs. The former Discord webhook mappings remain retained
without an active consumer, pending explicit credential retirement.

Alertmanager's grouping, inhibition, delays and resolved delivery remain native.
The bot updates a persistent card on repeated/resolved events. Material membership
changes and source-confirmed resolution create a short notice in its incident thread;
changes coalesce over five minutes. Noncritical incidents receive one reminder from
08:00 Europe/Paris on the next day after the last notice; critical reminders use a
two-hour interval. One rolling notice is retained in each thread; its main card is updated in place.
Only active critical notifications may mention the exact owner ID.
Identical source renewals do not count as changes. Reopening creates a new episode.
The detailed policy is Git-owned in `production.notifications`. The owner-only **Corriger avec un agent** button starts
diagnosis, a targeted operational repair and result verification. The click
authorizes a bounded incident grant; no intermediate PR or GitHub credential is
required. Workload Pod eviction and selected backup CronJob recovery use a
separate namespace-scoped identity. Durable configuration still belongs in GitOps.
See the [production notification runbook](../../apps/workloads/hermes/PRODUCTION.md)
for the cutover/rebuild order, authenticated intake, recovery, CNI limitation
and execution identity. No free-form shell, arbitrary API patch, storage or
system-node action is exposed to the model.

Elasticsearch runs as a single node. The bootstrap Job therefore installs the
`logs-labprod` index template (priority 200, above the built-in `logs`
template, which Elasticsearch refuses to overwrite) with
`number_of_replicas: 0` and the failure store disabled, and sets zero replicas
on existing `logs-labprod-*` indices and their failure-store indices. With any
replica the cluster stays yellow, Argo CD reports
`observability-config-labprod` as Progressing and its sync never completes.
`kubectl --context labprod get elasticsearch -n logging` must report `green`.

Confirm the `fluent-bit` Prometheus target, the `LabOps / Logging` dashboard,
recent `logs-labprod-*` documents and firing/resolved Discord notifications
after reconciliation.

## Operational coverage and freshness

`labprod/operations-rules.yaml` owns heartbeat/scrape, delivery backlog and stale
incident receipt checks for Hermes. Its internal ServiceMonitor exposes aggregate
metrics only, without credentials or incident content. These rules still depend
on Prometheus being available. If Hermes is entirely down, its own Discord route
cannot warn immediately: inspect Alertmanager/Grafana directly. There is no
independent notification destination in this setup.

Backup freshness is tracked separately from failed Job history:

| Profile | Selected active CronJobs | Maximum age |
| --- | --- | --- |
| Daily | affine/affine-backup, rom/rom-files-r2-backup, hermes/hermes-backup | 30 hours |
| Game worlds | gaming/gaas-i-* generated CronJobs | 30 hours |
| GaaS state | gaming/gaas-state-backup | 2 hours |

Suspended CronJobs are excluded. Never-successful active jobs get their first
profile window after creation before an alert can start. Both freshness alerts
must persist for 15 minutes. A successful Job proves execution completion, not
backup integrity or recoverability; keep restore acceptance tests separately.
Deleting the CronJob removes its series; this policy does not prove inventory
completeness. Extend the explicit profile selectors when adding backup families.
Existing KubeJobFailed evidence is retained; the new rules do not clean failed
Jobs, silence them, or claim to fix a backup.

The Operations dashboard now distinguishes active alert scope, backup age,
never-successful backups, Hermes worker/heartbeat/outbox and Alertmanager
transport errors. Its original historical Pod inventory is labelled accordingly.
The non-sensitive checks are target UP, operational rules loaded with no errors,
and current Discord incident content matching the persisted source group.

Grafana fetches dashboards using init containers to avoid permanent sidecar
resource use. Its `podAnnotations` therefore include a verified digest of both
Git-owned dashboard ConfigMaps. After any dashboard edit, run
`python3 apps/workloads/hermes/tests/check_observability.py --update-dashboard-revision`
with PyYAML and commit the updated monitoring Application together with the
dashboard. CI rejects a stale digest. Argo then rolls Grafana declaratively to
load the new dashboard files; no manual restart or extra credential is needed.

Run `PROMTOOL=/path/to/promtool python3 apps/workloads/hermes/tests/check_observability.py`
with PyYAML to validate the real expressions, daily/half-hourly thresholds,
never-successful and suspended jobs, recovery and notice-backlog detection. CI
uses Prometheus 3.13.1's promtool, matching the current deployed image family.

Reconstruction contract: Git contains manifests, thresholds, selectors, dashboards
and notification policy; the runbooks require no chat history. The existing
Bitwarden relay/bot credentials and persisted Codex OAuth remain the only external
inputs, recovered through Hermes SETUP/PRODUCTION. The receipt-column migration,
message adoption, notice retry and already-absent channel retirement are idempotent.
Argo owns Kubernetes resources, Hermes owns generated SQLite/Discord state, and
monitoring must precede its ServiceMonitor/rule reconciliation. Safe verification
reads target/rule statuses, aggregate metrics and bot-owned cards, without Secrets.

Discord consolidation reuses the infrastructure channel's ID/messages/repair
threads and the daily report's ID/message. The legacy production/archive category and its three historical channels are
explicitly retired by the owner through `production.archive.remove: true`. Their
Discord history is deleted; active incident/report/update channels are excluded. The owning [notification runbook](../../apps/workloads/hermes/PRODUCTION.md#organisation-et-migration-discord)
describes identity guards, cold reconstruction and permissions. This migration
adds no credential and changes no Kubernetes monitoring/storage lifecycle.
