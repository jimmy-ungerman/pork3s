# Bootstrap

This directory takes Talos nodes to a cluster that Flux manages. The nodes
must be booted into Talos maintenance mode (for example from the ISO that
`mise run //talos:download-image` fetches, or `mise run //talos:boot-iso <node> <version>` on nodes
with a JetKVM). One command runs the full process:

```sh
mise run //bootstrap:cluster
```

After the command completes, Flux reconciles
[`kubernetes/apps/`](../kubernetes/apps/). You do not use this directory again
until the next rebuild.

> [!WARNING]
> The `iroh` configuration selects its internal 4 TB NVMe and sets `wipe: true`
> (see [`talos/nodes/workers/iroh.yaml.j2`](../talos/nodes/workers/iroh.yaml.j2)).
> The install replaces the factory DGX OS and destroys everything on that
> drive. Back up anything you need first.

## Prerequisites

Before you run the command, do these steps:

- Install these tools on the PATH: `mise`, `talosctl`, `minijinja-cli`, `op`,
  `yq`, `jq`, `kubectl`, `helm`, `helmfile`, `kustomize`, `gum` and `curl`.
- Sign in to the 1Password CLI (`op`).
- Put a valid `talosconfig` file at the root of the repository.
  `mise run //talos:gen-talosconfig` writes one from the Talos secrets bundle.
  The file uses the node names (`aang`, `katara`, `sokka`, `iroh`) as
  endpoints, so the machine that runs mise must resolve them to the node IPs
  without cluster DNS.
- Make sure the UDM (the UniFi gateway) peers with the nodes over BGP (see the
  next section).

This repository holds no machine secrets. The Talos configuration reads the
Talos secrets bundle (the `talos-secrets` document in the `kube-secrets` vault)
from 1Password. `op inject` resolves each `op://` reference in the bootstrap
manifests at apply time.

mise points `TALOSCONFIG` at the `talosconfig` file. The bootstrap tasks read
the controller endpoint and the node list from `talosctl config info`, so this
directory hardcodes no node addresses.

`kube.porkboi.io` points at the Cilium LoadBalancer VIP (virtual IP). This VIP
exists only after the `apps` stage installs Cilium. Until then, bootstrap
connects directly to the first endpoint in `talosconfig`.

## Networking

The Kubernetes API is available through a Cilium LoadBalancer `Service`:
`kube-api` at `10.7.0.120`. The `Service` uses `externalTrafficPolicy: Local`,
so only nodes with a healthy apiserver receive traffic. Every Linux node peers
with the UDM over BGP and announces the LoadBalancer IPs from the `10.7.0.0/24`
pool (see
[`kubernetes/apps/kube-system/cilium/app/networking.yaml`](../kubernetes/apps/kube-system/cilium/app/networking.yaml)).

```mermaid
graph LR
    client[LAN client] -->|"kube-api VIP, hashed flow"| udm["UDM (ASN 64513, 10.0.0.1)"]
    udm -->|ECMP| aang["aang (10.3.0.2)"]
    udm -->|ECMP| katara["katara (10.3.0.3)"]
    udm -->|ECMP| sokka["sokka (10.3.0.4)"]
    aang & katara & sokka & iroh -. "BGP (ASN 64514): VIPs from 10.7.0.0/24" .-> udm
```

`iroh` is a worker with no apiserver, so it peers with the UDM for the other
VIPs but is never a next hop for `10.7.0.120`.

This document uses these VIPs:

| VIP          | Backs                            |
| ------------ | -------------------------------- |
| `10.7.0.120` | `kube-api` `Service` (apiserver) |
| `10.7.0.121` | `envoy-internal` `Gateway`       |
| `10.7.0.126` | `envoy-external` `Gateway`       |
| `10.7.0.128` | Plex                             |

A DNS record for `kube.porkboi.io` points at `10.7.0.120`. external-dns manages
it from the annotation on the `kube-api` `Service`, so a rebuilt cluster
publishes the record again.

The UDM side of BGP (the neighbor list for the four nodes, ASN `64513`) is not
in this repository. If you replace the UDM, configure it again by hand under
`Settings → Routing → BGP`.

<!-- TODO: add the UDM FRR configuration and the on_boot.d scripts, if any. -->

Make sure that the BGP configuration works. Run these commands on the UDM:

```sh
vtysh -c "show bgp summary"             # expect: a session for each node
vtysh -c "show ip route 10.7.0.120"     # expect: one ECMP path for each healthy apiserver
```

Then run this command from a LAN client:

```sh
curl -k https://kube.porkboi.io:6443/livez   # expect: ok
```

`kube.porkboi.io` uses the Cilium `kube-api` LoadBalancer. If Cilium is not
healthy, connect directly to the Kubernetes API at `https://10.3.0.2:6443` (or
`.3`, `.4`). Use the same node addresses for the Talos API. These two APIs do
not depend on the CNI (the cluster network plugin, here Cilium).

## Stages

`mise run //bootstrap:cluster` runs these stages in order (see
[`mise.toml`](mise.toml)):

```mermaid
graph LR
    nodes --> k8s --> kc1[kubeconfig] --> base --> apps --> kc2[kubeconfig]
```

1. The `nodes` stage renders the Talos configuration of each node from the
   templates in [`talos/`](../talos/) and injects the 1Password secrets. It
   applies the configuration with `talosctl apply-config --insecure`. The
   stage skips nodes that already have a configuration.

2. The `k8s` stage runs `talosctl bootstrap` on the first endpoint in
   `talosconfig`. It tries again every 5 seconds until Talos answers
   `AlreadyExists`.

3. The `kubeconfig` stage fetches the kubeconfig with `talosctl kubeconfig`.
   The `--direct` flag then sets the server address to the first endpoint in
   `talosconfig`. The generated address `https://kube.porkboi.io:6443` points at
   the Cilium VIP, and this VIP does not exist until the `apps` stage installs
   Cilium.

4. The `base` stage waits until the apiserver on each control plane endpoint
   answers `/readyz`.
   It then waits until all nodes that Kubernetes lists are `Ready=True`, or
   all are `Ready=False`. A mixed set keeps waiting. Nodes stay `Ready=False`
   until the `apps` stage installs the CNI. The stage then applies the bootstrap `Secret` resources and the CRDs.

    [`kustomize/apps/`](kustomize/apps/) holds the bootstrap `Secret`
    resources and their namespaces: the 1Password Connect credentials and
    token (`external-secrets`) and the Cloudflare tunnel ID (`network`).
    `op inject` fills in the secret values. Each `Secret` exists before its
    controller starts, so no controller waits for a `Secret` that is missing.

    [`helmfile/crds.yaml`](helmfile/crds.yaml) lists the charts that supply
    the CRDs: `envoy-gateway`, `grafana-operator`, `kopiur`,
    `prometheus-operator-crds` and `snapshot-controller`. The stage renders the
    CRDs from these charts and applies them with `kubectl`. As a result, Flux
    `Kustomization` resources need no `dependsOn` entry to wait for these
    CRDs.

5. The `apps` stage runs `helmfile sync` on
   [`helmfile/apps.yaml`](helmfile/apps.yaml). These releases are the minimum
   that Flux needs before it can manage the cluster:

    ```text
    cilium → coredns → spegel → cert-manager → external-secrets →
    onepassword → flux-operator → flux-instance
    ```

    After the Cilium release, a hook applies `networking.yaml` (the BGP
    configuration and the `kube-api` `Service`). After the `onepassword`
    release, a hook applies the `ClusterSecretStore`. After `flux-instance` is
    healthy, Flux reconciles [`kubernetes/apps/`](../kubernetes/apps/) and
    manages these same releases.

6. The `kubeconfig` stage runs a second time, without `--direct`, and fetches
   the kubeconfig again. The server address is then
   `https://kube.porkboi.io:6443`, because Cilium now serves the VIP.

You can run each stage again safely. If bootstrap fails, correct the cause.
Then run `mise run //bootstrap:cluster` again.

## Data restore (Kopiur)

Bootstrap restores no application data.
[Kopiur](https://github.com/home-operations/kopiur) restores the data after
Flux takes control. Flux deploys Kopiur from
[`kubernetes/apps/kopiur-system/`](../kubernetes/apps/kopiur-system/). Kopiur
uses the `ba-sing-se` `ClusterRepository`, which is a kopia repository in the
`kopiur` S3 bucket on the NAS (`nas.porkboi.io:30188`).

Most apps that keep data run as a StatefulSet and use the `kopiur/statefulset`
component (see
[`kubernetes/components/kopiur/statefulset/`](../kubernetes/components/kopiur/statefulset/)).
This component has no PVC. The StatefulSet creates the PVC from a
volumeClaimTemplate named `config`. The `spec.dataSourceRef` of this template
points at a Kopiur `Restore` with `target.populator: {}`. This configuration
makes the `Restore` a passive volume-populator source. When Flux applies the
app on a new cluster, Kopiur fills the PVC from the latest snapshot of the
app's `SnapshotPolicy`. The PVC stays unbound while the restore mover `Job`
runs, so the pod of the app stays `Pending` until the data is back. No ordering
logic is necessary.

VictoriaMetrics is the exception. It has its own `vmsingle` `SnapshotPolicy` and
`Restore` in [`kubernetes/apps/o11y/victoria-metrics/app/`](../kubernetes/apps/o11y/victoria-metrics/app/),
and it backs up the claim `vmsingle-victoria-metrics`.

For the shared component, the `SnapshotPolicy` backs up the PVC `config-${APP}-0`. It sets
`sourcePathOverride: /pvc/${APP}`, so the snapshots of an app keep the kopia
path that they had before the app became a StatefulSet. The restore mover
writes the files as `KOPIUR_PUID` and `KOPIUR_PGID`, which are `1000` by
default.

The `Restore` resources use `onMissingSnapshot: Continue`. An app that has no
snapshot starts with an empty volume and does not fail. As a result, the same
manifests do the first deploy and the disaster recovery
("deploy-or-restore").

Both of these are the component defaults. While `memini` and
`home-assistant-mcp` still carry their namespace-move patches (see the comment
in their `app/kustomization.yaml`), their `Restore` resources select the
snapshots filed under the kopia hostname `default` and use
`onMissingSnapshot: Fail`.

For disaster recovery, check that each app that should have data restored from
a real snapshot before it resumes writes. With `Continue`, an app whose
snapshot identity matches nothing gets an empty volume, and the `Restore` still
reports success. Starting is not proof of recovery.

The `ba-sing-se` repository uses `execution.mode: Central`, so the populator
movers of a rebuild run in `kopiur-system`, where the repository credentials
already live. An in-place restore into an existing PVC runs in the app
namespace and needs the secret synced to that namespace first.

## Data restore (CloudNativePG)

Kopiur does not restore Postgres. An app that needs Postgres uses the `cnpg`
component (see
[`kubernetes/components/cnpg/`](../kubernetes/components/cnpg/)). The Flux
Kustomization of the app sets `APP` and `CNPG_MAJOR` in
`postBuild.substitute`. For a volume larger than the default 5Gi, it also sets
`CNPG_CAPACITY`. The component creates the CloudNativePG `Cluster`
`${APP}-postgres` with two instances.

The Barman Cloud plugin archives the write-ahead log (WAL), the record of
every change, to the `cnpg` bucket on the NAS (`nas.porkboi.io:30188`). A daily
`ScheduledBackup` at 04:00 adds a base backup, which is a full copy of the data.
Each database uses the folder `s3://cnpg/${APP}/pg${CNPG_MAJOR}/`, and the
`ObjectStore` keeps 30 days of backups.

The `Cluster` uses `bootstrap.recovery`. CloudNativePG reads this setting only
at the creation of a `Cluster`. It has no effect on a running database. On a
new cluster, CloudNativePG restores the latest base backup and replays the
archived WAL. The annotation `cnpg.io/skipEmptyWalArchiveCheck: enabled` lets
the restored `Cluster` archive to the folder that it restored from.

The Flux Kustomization of each database lists `cloudnative-pg-catalog` and
`plugin-barman-cloud` (namespace `cnpg-system`) in `dependsOn`. The image catalog and the plugin are then ready before
Flux applies the `Cluster`.

The restore stops at the last archived WAL file. Before a planned rebuild,
stop the writes of the app, then archive the current WAL file of each
database. Run the command from this repository, where mise sets `KUBECONFIG`:

```sh
kubectl cnpg psql <cluster> -n <namespace> -- -c 'select pg_switch_wal();'
```

`pg_switch_wal()` only closes the segment. Confirm that the segment with the
last writes has reached the `cnpg` bucket on the NAS before you tear down the
cluster.

CloudNativePG has no equivalent of `onMissingSnapshot: Continue`. If the bucket
has no backup for a database, the restore fails and the database does not
start. For the first deploy of a new database:

1. Add `../../../../components/cnpg/initdb` to `spec.components` in the Flux
   Kustomization of the app. This component creates an empty database with
   `initdb`.
2. Merge the change.
3. Wait for the first base backup. After Flux creates the `Cluster`, the
   `ScheduledBackup` takes it (`immediate: true`).
4. Remove the `initdb` component from the Flux Kustomization. While a backup
   exists and the component is still set, the `PostgresInitdbBootstrap` alert fires.

Remove the `initdb` component before the next rebuild of the cluster. If it is
still set, the rebuilt `Cluster` starts with an empty database. Barman refuses
to archive into a folder that already has backups, so the old backups stay
safe, and the `PostgresWALArchivingFailing` alert fires.

For a Postgres major upgrade:

1. Add the new major to the `postgresql` `ClusterImageCatalog` in
   [`kubernetes/apps/cnpg-system/cloudnative-pg/catalog/`](../kubernetes/apps/cnpg-system/cloudnative-pg/catalog/),
   with the extensions that the database uses.
2. Take a base backup of the database:

    ```sh
    kubectl cnpg backup <cluster> -n <namespace> --method plugin --plugin-name barman-cloud.cloudnative-pg.io
    ```

    The command returns after it creates the `Backup` resource. Wait until
    that `Backup` reports `status.phase: completed`.

3. Change `CNPG_MAJOR` in the Flux Kustomization of the app. CloudNativePG
   upgrades the data with `pg_upgrade`. `pg_upgrade` starts a new WAL history,
   so the plugin archives to a new `pg<major>` folder. The upgrade is offline:
   CloudNativePG stops every instance, including the replica. Schedule a
   maintenance window before you merge.
4. Take a base backup again with the command from step 2. Until it completes,
   a rebuild cannot restore the database.

<!-- TODO: document the off-site copy of the NAS buckets, if one exists. -->

## UPS shutdown

The nodes read their UPS state from the NUT (Network UPS Tools) server on the
NAS (`ups@nas.porkboi.io`). The NAS runs the NUT server in the TrueNAS UPS
service, and this repository does not manage that service. Each node runs the
`siderolabs/nut-client` extension from
[`talos/schematic.yaml.j2`](../talos/schematic.yaml.j2) (and the `iroh`
schematic override) as a NUT client. The `ExtensionServiceConfig` in
[`talos/cluster.yaml.j2`](../talos/cluster.yaml.j2) holds its configuration and
powers the node off when the server orders a shutdown.

The nodes read their NUT password from `op://kube-secrets/nut/password`. The
`nut-exporter` in `o11y` publishes the UPS metrics.

<!-- TODO: add the UPS model, the shutdown timers and the TrueNAS UPS service fields. -->

## Single source of truth

The helmfiles define no chart versions and no values of their own. A template
reads the chart and the version of each release from the `OCIRepository` chart
template in the app's `helmrelease.yaml`. A second template reads the values
from the same file. The file is under
[`kubernetes/apps/`](../kubernetes/apps/) (see
[`helmfile/templates/`](helmfile/templates/)). As a result, bootstrap installs
the same releases that Flux reconciles later, and Renovate updates only one
place.

Both templates read from `kubernetes/apps/<namespace>/<release>/app`, so the
namespace and the name of a helmfile release must match that path.
