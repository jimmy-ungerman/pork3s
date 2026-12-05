# Importing Prometheus history into vmsingle (optional, run before stage 3 merges)

Prometheus (`prometheus-kube-prometheus-stack-0`) still holds about 27 days
(2026-11-08 → now, ~37 GB of blocks, ~420k head series). vmsingle only has data
since its first scrape at 2026-12-05 05:17Z. `vmctl remote-read` can copy the
older window through Prometheus' remote-read API (no admin API or snapshot
needed). Run it **while Prometheus is still running, i.e. before merging
stage 3**, and delete this file afterwards.

Notes

- End the window at vmsingle's first sample so the two series sets never overlap
  (an overlap would double-count `sum()` queries).
- Imported series carry Prometheus' external labels
  (`prometheus="o11y/kube-prometheus-stack"`, `prometheus_replica`); newer series have
  `prometheus="o11y/victoria-metrics"`. Dashboards do not group by those labels, but a
  `rate()` spanning the 2026-12-05 05:17Z boundary has a one-window gap.
- Prometheus reads are heavy: it has a 4Gi limit and 420k series. The job uses two
  workers and day-sized steps; if Prometheus OOMs nothing is lost, rerun a smaller window.
- Expect a few GB in vmsingle (retention 1y, 50Gi volume). Re-importing a window is idempotent.
- Apply it by hand; it is deliberately not part of the Flux tree.

```yaml
apiVersion: batch/v1
kind: Job
metadata:
    name: vmctl-prometheus-history
    namespace: o11y
spec:
    backoffLimit: 0
    ttlSecondsAfterFinished: 86400
    template:
        spec:
            restartPolicy: Never
            securityContext:
                runAsNonRoot: true
                runAsUser: 65534
                runAsGroup: 65534
                seccompProfile:
                    type: RuntimeDefault
            containers:
                - name: vmctl
                  image: quay.io/victoriametrics/vmctl:v1.157.0
                  args:
                      - remote-read
                      - --remote-read-src-addr=http://prometheus-operated.o11y.svc.cluster.local:9090
                      - --remote-read-filter-time-start=2026-11-08T00:00:00Z
                      - --remote-read-filter-time-end=2026-12-05T05:17:00Z
                      - --remote-read-step-interval=day
                      - --remote-read-filter-label=__name__
                      - --remote-read-filter-label-value=.+
                      - --remote-read-use-stream
                      - --remote-read-http-timeout=10m
                      - --vm-addr=http://vmsingle-victoria-metrics.o11y.svc.cluster.local:8428
                      - --vm-concurrency=2
                      - --vm-batch-size=100000
                      - -s
                  securityContext:
                      allowPrivilegeEscalation: false
                      readOnlyRootFilesystem: true
                      capabilities:
                          drop: [ALL]
                  resources:
                      requests:
                          cpu: 100m
                      limits:
                          memory: 1Gi
```

Check afterwards: a Grafana dashboard with a 14d range (for example node-exporter-full)
should show data before 2026-12-05.
