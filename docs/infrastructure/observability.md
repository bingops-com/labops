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
receiver; the existing Hubertnetes bot posts to the three Discord channels:

- `critical` for every critical alert;
- `infrastructure` for Kubernetes, Argo CD, monitoring and logging components;
- `applications` for the remaining workload alerts.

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
The bot updates a persistent card on repeated/resolved events; identical repeats
do not create a new Discord push every two hours. Reopening an incident creates
a new episode/message. The owner-only **Corriger avec un agent** button starts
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
