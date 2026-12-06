# Talos 1.14.7 → 1.15 upgrade plan

Status as of 2026-12-05. Nothing in this document has been applied to the cluster.

## TL;DR

- Talos 1.15 has **no stable release yet**. Latest is `v1.15.0-beta.1` (2026-11-26); 1.14.7 is still the newest stable. onedr0p/home-ops and buroa/home-ops already run `v1.15.0-beta.1`.
- Recommendation: **wait for 1.15.0 GA** (Renovate's semver rule will open the "talos group" PR on its own, since it ignores prereleases), and use the beta only to rehearse the config. If Jimmy wants to go early, the same plan works with `v1.15.0-beta.1`.
- The 1.15-only config documents (`EtcdCAConfig`, `EtcdMemberConfig`, `KubePrismConfig.readinessCheck`) cannot be merged while nodes run 1.14: 1.14 rejects the unknown kinds/fields. They go in **after** all four nodes are on 1.15.
- Plan is two PRs after this one (B: version bump, C: 1.15 documents), one node at a time with etcd checks in between.

## Inventory (read-only, 2026-12-05)

| Item                        | Live state                                                                                                                                                                                                                                                                                       |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Talos                       | 1.14.7 on aang, katara, sokka (control plane, amd64) and iroh (worker, arm64 GB10)                                                                                                                                                                                                               |
| Kubernetes                  | 1.37.3; Talos 1.15 supports 1.33 - 1.38 (`talos115.MaximumKubernetesVersion`), so no Kubernetes change is needed                                                                                                                                                                                 |
| Kernel / containerd / etcd  | 6.18.65 / 2.3.7 / 3.7.4 now; 1.15 ships kernel **7.3.6**, containerd 2.3.7, etcd 3.7.4                                                                                                                                                                                                           |
| Upgrade path                | `MinimumHostUpgradeVersion` is 1.13.0, so 1.14.7 → 1.15 is a supported single hop                                                                                                                                                                                                                |
| etcd                        | 3 members, leader katara, all `learner=false`, ~108 MB in use, no errors                                                                                                                                                                                                                         |
| Ceph / CNPG                 | `HEALTH_OK`; 4 CNPG clusters (litellm, bookboss, sure, kritika), 2 instances each                                                                                                                                                                                                                |
| Cilium                      | 1.20.5, veth datapath (kernel 7.x is the biggest unknown for it, see Risks)                                                                                                                                                                                                                      |
| tuppr                       | `TalosUpgrade/talos` and `KubernetesUpgrade/kubernetes` both `Completed`; chart HelmRelease values need no change                                                                                                                                                                                |
| SELinux / audit-off (#3220) | **Already live.** All four nodes boot with `selinux=0 audit=0 talos.auditd.disabled=1` and the live schematic ids (`e2b26098…` CP, `67fcd55f…` iroh) equal what `just talos schematic-id` renders today. Nothing to verify after the first 1.15 node beyond confirming the cmdline is unchanged. |

### Extensions: every one has a 1.15 build

Checked against `factory.talos.dev/version/v1.15.0-beta.1/extensions/official`:

| Extension                                  | Now (1.14.7)       | 1.15.0-beta.1             |
| ------------------------------------------ | ------------------ | ------------------------- |
| drbd                                       | 9.3.5-v1.14.7      | 9.3.5-v1.15.0-beta.1      |
| gvisor                                     | 20260831.0         | 20261116.0                |
| i915                                       | 20261019-v1.14.7   | 20261124-v1.15.0-beta.1   |
| intel-ucode                                | 20261110           | 20261110                  |
| mei                                        | v1.14.7            | v1.15.0-beta.1            |
| nfsrahead                                  | 2.8.4              | 2.8.4                     |
| nonfree-kmod-nvidia-production (iroh)      | 595.112.07-v1.14.7 | 595.112.13-v1.15.0-beta.1 |
| nvidia-container-toolkit-production (iroh) | 595.112.07-v1.19.1 | 595.112.13                |

The schematic YAML (`talos/schematic.yaml.j2`, `talos/nodes/workers/iroh.schematic.yaml.j2`) lists extensions by name only, so the factory resolves the new builds from the installer version. The **schematic id does not change**; only the tag does.

## Breaking changes that touch this repo

From the 1.15.0-beta.1 release notes, filtered to what matters here:

1. **Kernel 6.18 → 7.3.6.** Affects every out-of-tree module: DRBD 9.3.5 (Miroir), i915 on Meteor Lake, NVIDIA 595.112.13 on arm64 GB10, plus Cilium eBPF programs and the Ceph kernel client. The extension builds exist, but iroh's NVIDIA/CX-7 stack and DRBD are the things to watch. This is why iroh goes last and why DRBD/Miroir state is checked after each node.
2. **containerd config version 4.** Only top-level `[metrics]`, `[grpc]`, `[ttrpc]`, `[debug]` sections moved. Our `CRICustomizationConfig` (`talos/cluster.yaml.j2`) only sets `io.containerd.cri.v1.images` and `io.containerd.cri.v1.runtime` plugin keys, which are unchanged. **No edit needed.**
3. **CRI layers are `syncfs`'d on unpack.** Slower image pulls and some extra I/O on EPHEMERAL. Optional opt-out is a `CRICustomizationConfig` setting `sync_fs = false`; not planned.
4. **Kubelet image GC defaults** become 75% high / 65% low. Nodes above 75% disk will GC unused images on upgrade. Expected and harmless (we already set `imageMaximumGCAge`).
5. **`.cluster.etcd` is deprecated** in favour of `EtcdCAConfig` / `EtcdMemberConfig`; the two cannot be mixed. Both are control-plane only. Changing etcd extra args/image/subnets restarts etcd **without a reboot** when applied, so these apply one node at a time with an etcd check in between.
6. **`machine.ca` stays legacy** (no document replaces it; onedr0p and buroa also keep it).
7. KubePrism `readinessCheck` needs anonymous `/readyz`; we already allow `/livez`, `/readyz`, `/healthz` in `KubeAuthenticationConfig`.
8. Secure Boot `lockdown` default change, `talosctl gen ca/crt/csr/key/keypair` removal, `multipath-tools` config move, `ExtensionServiceConfig` mount-path validation, route-ID changes, `selinuxCategories`: none apply (no secure boot, no multipath, no ExtensionServiceConfig, no Talos `BGPInstanceConfig`, SELinux is off). Cilium BGP is separate: it advertises the kube-api VIP `10.7.0.120` (`kube.porkboi.io`, `externalTrafficPolicy: Local`) to peer `10.0.0.1` from `kubernetes/apps/kube-system/cilium/app/networking.yaml`, so it is checked explicitly below.
9. New `talosctl` writes `0600` files; harmless.

Nothing else in the notes needs a config change before upgrading.

## Tooling

- **Version sources.** `talos/cluster.yaml.j2` (`UnattendedInstallConfig.installer.image` tag), `kubernetes/apps/system-upgrade/tuppr/upgrades/talosupgrade.yaml`, and `TALOS_VERSION` in `.github/workflows/ci.yaml` all carry `# renovate: datasource=custom.talos-factory depName=siderolabs/talos`. `.renovaterc.json5` groups them as "talos group" (`minimumGroupSize: 2`), using `home-operations/renovate-presets` `talosFactory.json5` with semver versioning, so prereleases are skipped until GA.
- **CI.** The `talos` job runs `just talos validate` with `talosctl@${TALOS_VERSION}`, so the 1.15 documents are only validated correctly once `TALOS_VERSION` is 1.15. That is the reason the version bump and the new documents ship in separate PRs: PR B bumps CI's talosctl, PR C adds the documents.
- **Local `talosctl` is 1.14.2** (`mise` does not pin it). Install the matching 1.15 client before running anything against the cluster after the first node moves (a 1.14 client cannot read 1.15-only resources such as `etcdmembershipstatus`). _Not done here: I could not install the 1.15 beta client in this session, so none of the 1.15 documents have been validated locally; CI is the first check._
- **Per-node flow.** `just talos apply-node <node>` renders `cluster.yaml.j2` + role template + node template (schematic id fetched from the factory) and pipes it to `talosctl apply-config`. `just talos upgrade-node <node>` runs `talosctl upgrade -i <installer image> -m powercycle`. tuppr's `TalosUpgrade` does the equivalent in-cluster: serial, drain, upgrade, reboot (`rebootMode: powercycle`), health checks (Snapshot/Restore, CephCluster `HEALTH_OK`, CNPG ready, MiroirVolume Ready), Alertmanager silences (now against vmalertmanager).
- **tuppr does not wait for `apply-node`.** tuppr 0.5.16 swaps the version into the node's live installer image and starts as soon as `TalosUpgrade/talos` changes, in its own order and before any etcd snapshot. Earlier experience (tuppr refusing after a schematic change without `apply-node`) is not something to rely on. So `TalosUpgrade/talos` carries the `tuppr.home-operations.com/suspend` annotation (added in PR B) for the whole manual rollout; run `apply-node` on every node anyway so the stored installer image matches.
- **Observability for checks.** vmsingle at `prometheus.porkboi.io`, vmalertmanager at `alertmanager.porkboi.io`.

## Proposed order

All steps after PR A need Jimmy's go-ahead for anything mutating (`apply-config`, `upgrade`, reboots).

### PR A (this PR): plan only

No config change. Nothing to apply.

### PR B: bump to Talos 1.15 (when GA lands, or beta.1 if wanted)

Changes (#3356; on GA this is usually the Renovate "talos group" PR, edit it directly if it needs fixes):

- `talos/cluster.yaml.j2` installer tag
- `ci.yaml` `TALOS_VERSION`
- `talosupgrade.yaml`: **version left unchanged** and the `tuppr.home-operations.com/suspend` annotation added, so merging starts nothing and tuppr cannot queue a downgrade or an out-of-order upgrade. Renovate may open a PR bumping this version; hold it until the rollout is finished.

Merging PR B is safe on its own (it only suspends tuppr and changes what `apply-node`/`upgrade-node` render and CI validates). Rollout after merge, from an up-to-date `main`:

0. **Preflight (read-only):** `talosctl etcd status` (3 members, one leader, no learner), `talosctl etcd alarm list`, Ceph `HEALTH_OK`, CNPG ready, Miroir/DRBD `UpToDate`, no firing alerts. Take an etcd snapshot: `talosctl -n 10.3.0.3 etcd snapshot db.snapshot` (**rollback point 0**: restore from snapshot is the last resort). Install a 1.15 `talosctl`.
1. `just talos apply-node` for **all four** nodes, one at a time. This only rewrites the installer image reference (no reboot expected); check `--dry-run` first. After each, `talosctl get machineconfig` shows the new image and etcd stays healthy.
2. Upgrade order: **aang → sokka → katara (current etcd leader, last control plane) → iroh.** Rationale: leader moves at most once, and iroh (arm64, NVIDIA, new kernel) goes last so a bad GPU stack cannot block control plane work. Two ways:
    - tuppr: **do not use it for this rollout.** Once unsuspended, tuppr picks the next eligible node itself as soon as the previous one is Ready (last time: katara, sokka, aang, iroh); its `healthChecks` cover Ceph/CNPG/Miroir/snapshots but not etcd or the BGP/VIP gates below, so it could reboot the next control-plane node before those gates are checked. Use the manual route; keep the suspend annotation on until all four nodes are done, then a small follow-up PR bumps `talosupgrade.yaml` to the version the nodes run and removes the annotation (tuppr then sees all nodes at target and does nothing). Suspending the HelmRelease does not stop `Kustomization/tuppr-upgrades`; use the annotation.
    - or manual: `just talos upgrade-node <node>` one at a time (`-m powercycle`, 10m timeout).
3. **After each node:** `talosctl version` on it; `kubectl get nodes`; `talosctl etcd status` (3 members, no errors, leader stable, raft indexes converging); `talosctl get extensions`; `talosctl read /proc/cmdline` (selinux=0, audit=0 intact); `talosctl dmesg | grep -i -e drbd -e i915 -e nvidia` for module load failures; Cilium agent ready on that node; **Cilium BGP peer `10.0.0.1` Established on that node (all four nodes), and for the three control-plane nodes only, that node's own advertisement of `10.7.0.120/32` present** (`cilium bgp routes advertised` from its agent, or the UniFi router's route table showing this node as a next hop; the VIP uses `externalTrafficPolicy: Local`, so each node advertises only if its own API endpoint is healthy; an Established session plus a VIP answered by another node can hide a lost route until the last advertiser reboots), (iroh has no local API backend, so it is not expected to advertise the VIP; for iroh check the session only), with `10.7.0.120:6443` answering from outside after every node (a kernel-7 node can withdraw the API VIP while agents stay Ready); Ceph back to `HEALTH_OK` before touching the next node; DRBD resources `UpToDate`; CNPG replicas caught up.
4. **Stop conditions** (do not proceed to next node): etcd member missing/learner/errored, Ceph not OK after ~15 min, DRBD `Inconsistent`, Cilium agent not ready, BGP peer not Established, an upgraded control-plane node (not iroh) not advertising `10.7.0.120/32`, or `10.7.0.120:6443` not answering, node NotReady > 10 min.

**Rollback points:**

- Before a node reboots: nothing changed; revert the PR.
- After a node reboots on 1.15: Talos keeps the previous boot entry; `talosctl rollback -n <node>` returns it to 1.14.7 (A/B boot). A failed boot also falls back automatically.
- Control plane: a 1.15 host can go back to 1.14 because `talos114.MaximumHostDowngradeVersion` is 1.16.0 (not inclusive); 1.15's own 1.17.0 constant only bounds downgrades _to_ 1.15. A mixed-version cluster is fine while paused, but do not leave it mixed for long, and **do not merge PR C until all four are on 1.15**.
- Whole-cluster: etcd snapshot from step 0.

### PR C: adopt the 1.15-only documents (after PR B is fully rolled out)

In `talos/controlplane.yaml.j2`, replace the legacy `cluster.etcd` block:

```yaml
---
apiVersion: v1alpha1
kind: EtcdCAConfig
issuingCA:
    cert: !!binary op://kube-secrets/talos/CLUSTER_ETCD_CA_CRT
    key: !!binary op://kube-secrets/talos/CLUSTER_ETCD_CA_KEY
---
apiVersion: v1alpha1
kind: EtcdMemberConfig
advertisedSubnets:
    - 10.3.0.0/24
extraArgs:
    listen-metrics-urls: http://0.0.0.0:2381
```

This matches the shape in onedr0p/home-ops and buroa/home-ops (both: `EtcdCAConfig` with `issuingCA` + `!!binary`, `EtcdMemberConfig` with `advertisedSubnets` + `extraArgs`). `machine.ca` stays as-is. In `talos/cluster.yaml.j2` add `readinessCheck: true` to `KubePrismConfig` (both references do).

Workers: `EtcdCAConfig`/`EtcdMemberConfig` are control-plane only, so iroh's `workers.yaml.j2` (which only carries `acceptedCAs` for the Kubernetes API CA) needs no change.

Optional: `KmsgLogConfig.extraTags` (what the reference repos use for `node: {{ node }}`). It needs a per-node template variable (`-D node=...`) in `render-config` and `validate`; only worth it if Kritika/Loki queries want a node label. Left out unless asked.

Verification before applying (per node, read-only first): render with `just talos render-config <node>`, compare `talosctl get machineconfig -o yaml | yq .spec` (secrets masked) against the render, and `apply-config --dry-run` should show only the etcd section moving. `just talos validate` must pass in CI with `talosctl@1.15`. Because etcd restarts on apply, go **one control-plane node at a time**, with `talosctl etcd status` between each, leader node last. No reboot is expected.

## Risks / open items

- **Kernel 7.3 jump** is the main risk: DRBD/Miroir, NVIDIA on GB10 (iroh), and Cilium 1.20.5 datapath on a never-run kernel. Cilium and Rook compatibility with kernel 7.3 was not verified beyond the extension builds existing; worth checking Cilium's release notes before the first node.
- **Beta vs GA.** Reference repos on beta.1 are a good smoke signal, but they are small and different hardware (no GB10, no DRBD).
- **etcd flapping** investigation (2026-12-04) is still within its re-check window; do not start until that re-check is done.
- **Out of scope for this PR:** the optional `CRICustomizationConfig sync_fs=false`, `DiskSMARTConfig` (new and off by default on upgrade; could be adopted separately), `CPUScalingConfig`, `KmsgLogConfig.extraTags`.
