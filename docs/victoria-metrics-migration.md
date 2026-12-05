# kube-prometheus-stack → VictoriaMetrics migration plan

Goal: replace `kubernetes/apps/o11y/kube-prometheus-stack` with the
VictoriaMetrics k8s stack, the way onedr0p/home-ops runs it
(`kubernetes/apps/o11y/victoria-metrics`, `prometheus-operator-crds`).
Alerting and the zeroscaler HPAs must keep working at every step. One PR per
stage; nothing deletes data or removes the old stack without Jimmy's go-ahead.
Delete this file when the migration is finished.

## Target (mirrors onedr0p, chart `victoria-metrics-k8s-stack` 0.99.1)

| Role      | Today                                        | After                                                                                                                                               |
| --------- | -------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| Operator  | prometheus-operator (KPS 94.2.2)             | victoria-metrics-operator, `enable_converter_ownership: true` (converts the Prometheus CRs, so apps keep their `ServiceMonitor`/`PrometheusRule`/…) |
| TSDB      | Prometheus, 30d / 40GiB, 50Gi ceph-block     | vmsingle, 1y, ceph-block                                                                                                                            |
| Scrape    | Prometheus                                   | vmagent (`promscrape.dropOriginalLabels`, 20s clamp, apiserver/etcd bucket drops)                                                                   |
| Rules     | Prometheus                                   | vmalert                                                                                                                                             |
| Alerts    | Alertmanager (`AlertmanagerConfig`)          | vmalertmanager (inline config, same Pushover + heartbeat routes)                                                                                    |
| Exporters | KPS node-exporter + kube-state-metrics       | same subcharts, bundled in the VM chart                                                                                                             |
| CRDs      | KPS chart via `bootstrap/helmfile/crds.yaml` | `prometheus-operator-crds` HelmRelease + helmfile entry                                                                                             |
| Logs      | standalone `victoria-logs`                   | unchanged (deliberate deviation: onedr0p uses `vlsingle`)                                                                                           |

Deliberate deviations from onedr0p, to confirm with Jimmy:

- **Enterprise image / downsampling.** onedr0p runs `victoria-metrics:…-enterprise` with `eula: "true"` and
  `downsampling.period: 30d:5m,180d:1h`. Accepting an EULA is Jimmy's call, so stage 1 uses the OSS image (no downsampling).
- **kopiur snapshots/restore for vmsingle.** onedr0p backs the TSDB up; pork never backed Prometheus up. Proposed as an optional later stage.
- **Hostnames.** `*.porkboi.io`, not `*.turbo.ac`; vmsingle keeps `prometheus.porkboi.io` after cutover.
- **node-exporter flag.** `--no-collector.thermal_zone` is pork-specific (iroh sysfs EIO) and must be carried over.

## Inventory: what depends on Prometheus / Alertmanager today

**Query consumers (URL must move)**

| Consumer                                                                             | File                                                                  | Points at                                                                         |
| ------------------------------------------------------------------------------------ | --------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| Grafana datasource `prometheus` (default)                                            | `o11y/grafana-operator/instance/grafanadatasource.yaml`               | `prometheus-operated:9090`                                                        |
| Grafana datasource `alertmanager`                                                    | same                                                                  | `alertmanager-operated:9093`                                                      |
| prometheus-adapter (zeroscaler `probe_success`)                                      | `o11y/prometheus-adapter/app/helmrelease.yaml`                        | `prometheus-operated`                                                             |
| kromgo badges (incl. `alertmanager_alerts`)                                          | `o11y/kromgo/app/helmrelease.yaml`                                    | `prometheus-operated:9090`                                                        |
| Rook-Ceph dashboard                                                                  | `rook-ceph/rook-ceph/cluster/helmrelease.yaml` (`prometheusEndpoint`) | `prometheus-operated:9090`                                                        |
| silence-operator                                                                     | `o11y/silence-operator/app/helmrelease.yaml`                          | `kube-prometheus-stack-alertmanager:9093`                                         |
| tuppr                                                                                | `system-upgrade/tuppr/app/helmrelease.yaml`                           | `kube-prometheus-stack-alertmanager.o11y:9093`                                    |
| Flux notification `Provider` `alertmanager` (all namespaces via `components/alerts`) | `components/alerts/alertmanager/provider.yaml`                        | `alertmanager-operated:9093/api/v2/alerts/`                                       |
| talos-logs-relay NetworkPolicy (allows Prometheus to scrape Fluent Bit)              | `o11y/talos-logs-relay/app/networkpolicy.yaml`                        | pod labels `app.kubernetes.io/name: prometheus`, instance `kube-prometheus-stack` |
| HTTPRoutes                                                                           | KPS HelmRelease                                                       | `prometheus.porkboi.io`, `alertmanager.porkboi.io`                                |

**Zeroscaler** (`components/zeroscaler`, 9 apps: bazarr jellyfin plex prowlarr radarr sabnzbd seerr shelfmark sonarr):
HPA min 0 / max 1, External metric `probe_success{job="nfs_probe"}` →
prometheus-adapter → Prometheus. The series comes from the blackbox `Probe` `ltcp`
(`jobName: nfs_probe`); the VM operator converts it to a `VMProbe` with the same job.
If the metric is unavailable the HPA reports `FailedGetExternalMetric` and **keeps the current replica count**
(no flapping), but a scaled-to-zero app would not scale up. So the adapter backend only switches
after vmsingle is verified to hold `probe_success{job="nfs_probe"}`.

**Alert routing / receivers.** `AlertmanagerConfig` `alertmanager` (routes: InfoInhibitor→blackhole,
Watchdog→heartbeat webhook, critical→Pushover; inhibit critical over warning) and ExternalSecret
`alertmanager` → `alertmanager-secret` (1Password `alertmanager` + `pushover`: `ALERTMANAGER_HEARTBEAT_URL`,
`ALERTMANAGER_PUSHOVER_TOKEN`, `PUSHOVER_USER_KEY`). Flux `Alert` → alertmanager Provider (Kritika/Gatus alert via their own
PrometheusRules, below). Silences (silence-operator `Silence` CRs, 6): ceph-node-nfsmount-diskspace-warning,
ceph-node-local-diskspace-warning, ceph-node-network-packet-drops, nas-memory-high-utilization,
**hpa-maxed-out (KubeHpaMaxedOut)**, iroh-memory-high-utilization. These are API calls to the
Alertmanager, so they are lost with the old Alertmanager and must be re-applied to vmalertmanager
(re-reconcile after the address switch; do not forget `KubeHpaMaxedOut` or the zeroscaler HPAs page constantly).

**Prometheus Operator CRs (kept as-is, converted by the VM operator)**

- PrometheusRule: litellm, vllm, cert-manager, barman-cloud plugin, psu-parlay, flux-instance, kritika, cloudflare-dns, gatus, nut-exporter, smartctl-exporter, talos-logs-relay, `components/postgres/initdb`, plus rules from chart values (kopiur, miroir, memini, tuppr, blackbox, smartctl, kritika).
- ServiceMonitor/PodMonitor: grafana-operator, envoy-gateway (`observability.yaml`), flux-instance, kritika database, `components/dragonfly`, `components/postgres/cluster`, and every chart's `serviceMonitor.enabled`.
- Probe `blackbox-exporter`, ScrapeConfig (garage, node-exporter, smartctl-exporter, jetkvm; NAS targets).
- KPS-defined: `additionalPrometheusRulesMap` (dockerhub, oom, zfs) → `extraRules`; flux kube-state-metrics `customResourceState` (`resources/flux-metrics.yaml`) is reused as-is.

**Dashboards.** 10 GrafanaDashboards in `kube-prometheus-stack/app/grafanadashboard.yaml` (move to `victoria-metrics/app`), 14 other
files across apps use `datasourceName: prometheus`; the vLLM JSON dashboard uses type `prometheus`.
Keeping the datasource **name** `prometheus` (uid `VictoriaMetrics`) means none of them need edits.
KPS's own k8s-mixin dashboards are replaced by the VM chart's `defaultDashboards`.

**Flux wiring.** `o11y/kustomization.yaml`; ks `kube-prometheus-stack`, `prometheus-adapter`, `silence-operator(-silences)`, `grafana-instance`
have no `dependsOn` on each other or healthChecks; CRDs come out-of-band from `bootstrap/helmfile/crds.yaml`
(`kube-prometheus-stack` entry). `.renovaterc.json5` auto-merges `/kube-prometheus-stack/` weekly. Storage:
Prometheus 50Gi + Alertmanager 1Gi on `ceph-block`; no kopiur backup.

## Stages (one PR each, none merged by me)

| #   | PR                                      | What                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Alerting / HPA state                                                                                        |
| --- | --------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| 0   | this                                    | plan only                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | untouched                                                                                                   |
| 1   | `feat/victoria-metrics-stage1-parallel` | add `victoria-metrics` app next to KPS; operator converts all monitors/rules; vmagent drops apiserver/etcd buckets; vmalertmanager **fully blackholed** (single blackhole route tree incl. Watchdog/critical child routes, and `alertmanager.spec.selectAllByDefault: false` because the chart default would merge the converted `AlertmanagerConfig`, which still pages `namespace=o11y` alerts); talos-logs-relay policy also admits vmagent; node-exporter/KSM/dashboards off; extra non-default `victoria-metrics` datasource                                                                                                                                                                                                              | old stack still authoritative, no double pages                                                              |
| –   | manual gate                             | Jimmy compares: targets up, `probe_success{job="nfs_probe"}`, rule counts, query parity in Grafana                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |                                                                                                             |
| 2   | cutover                                 | datasource `prometheus` → vmsingle (default) and `alertmanager` → vmalertmanager; adapter, kromgo, rook-ceph, silence-operator, tuppr, Flux Provider, talos-logs-relay policy keeps vmagent; vmalertmanager routes enabled (Pushover + heartbeat); KPS `AlertmanagerConfig` route tree replaced by a single blackhole receiver with no child routes (Watchdog/critical would otherwise still hit the old heartbeat/Pushover) in the same PR, vmalertmanager `selectAllByDefault` revisited; Silences re-reconciled                                                                                                                                                                                                                             | one authoritative alertmanager at the end of the PR; short double-eval window is blackholed on the old side |
| 3   | removal (**asks Jimmy first**)          | delete `kube-prometheus-stack` app, enable VM node-exporter (must set `prometheus-node-exporter.extraArgs: [--no-collector.thermal_zone]` as KPS does; onedr0p lacks it and iroh scrapes fail without it)/KSM/dashboards, **first** copy dockerhub/oom/zfs into `extraRules` and confirm the VMRules exist (`enable_converter_ownership` garbage-collects converted rules when KPS's PrometheusRules go), move dashboards + `scrapeconfig`, publish `alertmanager.porkboi.io` (vmalertmanager) and `prometheus.porkboi.io` (vmsingle, keeping the old Prometheus URL for bookmarks) instead of the temporary `vmalertmanager`/`vmsingle` hosts, add `prometheus-operator-crds` HR + swap helmfile entry, update Renovate rule, delete old PVCs | exporters briefly flap during handover; PVC deletion = Prometheus history gone                              |
| 4   | optional                                | kopiur backups for vmsingle, enterprise/downsampling decision, README badge/links                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |                                                                                                             |

Rollback: stages 1–2 revert cleanly (revert PR; vmsingle PVC is new data only). Stage 2's rollback also re-enables the old
AlertmanagerConfig route and the old URLs. Stage 3 is the point of no return for the old data.

## Risks and notes

- **Metric history.** vmsingle starts empty at stage 1; Prometheus keeps its 30d on its own PVC until stage 3. Optional:
  one-off `vmctl prometheus` snapshot import before stage 3 (not planned unless Jimmy wants it; onedr0p doesn't).
- **CRD ownership.** KPS CRDs are applied by helm-controller (`crds: CreateReplace`) with no Helm ownership metadata, and `prometheus-operator-crds`
  ships CRDs as templates. Stage 3 adopts them with `helm.sh/resource-policy: keep` (as onedr0p) and must be checked with `helm template`
  plus a read-only `kubectl get crd` before merge; do the CRD hand-over _before_ deleting KPS so the CRDs are never GC'd.
- **Duplicate exporters.** KPS `node-exporter` holds hostPort 9100 on every node, so the VM chart's copy stays off until stage 3.
- **Scrape interval.** vmagent clamps monitors to 20s (KPS default was 30s); Grafana datasource `timeInterval: 20s`.
- **Memory.** vmsingle 4Gi / vmagent 1Gi limits, same as onedr0p; Prometheus' 4Gi limit goes away with it.
