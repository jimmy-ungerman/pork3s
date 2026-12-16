<div align="center">

<img src="https://user-images.githubusercontent.com/14128371/210153083-55fc62ad-72be-4600-be05-1e5535fedd5d.png" align="center" width="144px" height="144px"/>

### 🚀 Pork3s 🚧

_... the Talos cluster of Pork Chop, managed with Flux, Renovate, and GitHub Actions_ 🤖

</div>

<div align="center">

[![Discord](https://img.shields.io/discord/673534664354430999?style=for-the-badge&label&logo=discord&logoColor=white&color=blue)](https://discord.gg/home-operations)&nbsp;&nbsp;
[![Talos](https://kromgo.porkboi.io/badges/talos_version?style=for-the-badge)](https://talos.dev)&nbsp;&nbsp;
[![Kubernetes](https://kromgo.porkboi.io/badges/kubernetes_version?style=for-the-badge)](https://kubernetes.io)&nbsp;&nbsp;
[![Flux](https://kromgo.porkboi.io/badges/flux_version?style=for-the-badge)](https://fluxcd.io)&nbsp;&nbsp;
![Renovate](https://img.shields.io/badge/enabled-blue?logo=renovate)

</div>

<div align="center">

[![Age-Days](https://kromgo.porkboi.io/badges/cluster_age_days?style=flat-square)](https://github.com/home-operations/kromgo)&nbsp;&nbsp;
[![Uptime-Days](https://kromgo.porkboi.io/badges/cluster_uptime_days?style=flat-square)](https://github.com/home-operations/kromgo)&nbsp;&nbsp;
[![Node-Count](https://kromgo.porkboi.io/badges/cluster_node_count?style=flat-square)](https://github.com/home-operations/kromgo)&nbsp;&nbsp;
[![Pod-Count](https://kromgo.porkboi.io/badges/cluster_pod_count?style=flat-square)](https://github.com/home-operations/kromgo)&nbsp;&nbsp;
[![CPU-Usage](https://kromgo.porkboi.io/badges/cluster_cpu_usage?style=flat-square)](https://github.com/home-operations/kromgo)&nbsp;&nbsp;
[![Memory-Usage](https://kromgo.porkboi.io/badges/cluster_memory_usage?style=flat-square)](https://github.com/home-operations/kromgo)&nbsp;&nbsp;
[![Power-Usage](https://kromgo.porkboi.io/badges/cluster_power_usage?style=flat-square)](https://github.com/home-operations/kromgo)&nbsp;&nbsp;
[![Alerts](https://kromgo.porkboi.io/badges/cluster_alert_count?style=flat-square)](https://github.com/home-operations/kromgo)

</div>

---

## 💡 Overview

This is a mono repository for my home infrastructure and Kubernetes cluster. I try to follow Infrastructure as Code (IaC) and GitOps practices, using [Talos](https://www.talos.dev), [Kubernetes](https://kubernetes.io/), [Flux](https://github.com/fluxcd/flux2), [Renovate](https://github.com/renovatebot/renovate) and [GitHub Actions](https://github.com/features/actions) as my main tools. It is closely modelled on [onedr0p/home-ops](https://github.com/onedr0p/home-ops) and the rest of the [Home Operations](https://discord.gg/home-operations) community.

---

## 🌱 Kubernetes

My cluster runs [Talos](https://www.talos.dev) on three mini PCs (control plane, also schedulable) and one NVIDIA GB10 box (`iroh`) that is tainted for AI workloads only. It is a semi-hyper-converged cluster: workloads and block storage share the nodes, while a separate NAS provides NFS shares and S3 for bulk storage and backups.

### Core Components

- **Networking**: [cilium](https://github.com/cilium/cilium) provides eBPF-based networking and [envoy-gateway](https://github.com/envoyproxy/gateway) routes HTTP traffic with the Gateway API. [cloudflared](https://github.com/cloudflare/cloudflared) sends public traffic through a Cloudflare tunnel, [external-dns](https://github.com/kubernetes-sigs/external-dns) keeps DNS in sync, and [multus](https://github.com/k8snetworkplumbingwg/multus-cni) attaches pods such as Matter to the IoT VLAN.
- **Security and secrets**: [cert-manager](https://github.com/cert-manager/cert-manager) manages TLS certificates. [external-secrets](https://github.com/external-secrets/external-secrets) with [1Password Connect](https://github.com/1Password/connect) injects secrets.
- **Storage and data protection**: [rook](https://github.com/rook/rook) provides distributed block storage, [kopiur](https://github.com/home-operations/kopiur) handles backups and restores, [CloudNativePG](https://github.com/cloudnative-pg/cloudnative-pg) and [Dragonfly](https://github.com/dragonflydb/dragonfly-operator) run the databases, and [spegel](https://github.com/spegel-org/spegel) mirrors OCI images inside the cluster.
- **Observability**: [VictoriaMetrics](https://github.com/VictoriaMetrics/VictoriaMetrics) and [VictoriaLogs](https://github.com/VictoriaMetrics/VictoriaLogs) with [Grafana](https://github.com/grafana/grafana), [Gatus](https://github.com/TwiN/gatus) for status checks and [kromgo](https://github.com/home-operations/kromgo) for the badges above.
- **Automation and upgrades**: [flux-operator](https://github.com/controlplaneio-fluxcd/flux-operator) manages Flux, [tuppr](https://github.com/home-operations/tuppr) upgrades Talos and Kubernetes, and [actions-runner-controller](https://github.com/actions/actions-runner-controller) runs self-hosted GitHub Actions runners.
- **AI**: an NVIDIA GPU operator, [LiteLLM](https://github.com/BerriAI/litellm), [Open WebUI](https://github.com/open-webui/open-webui), Whisper/Piper for voice, and MCP servers for Home Assistant and UniFi, all scheduled on `iroh`.

### GitOps

[Flux](https://github.com/fluxcd/flux2) watches the [kubernetes](./kubernetes/) folder and makes the cluster match the state of this Git repository.

Flux searches `kubernetes/apps` recursively. Each namespace directory has a top-level `kustomization.yaml` that lists a namespace resource and one or more Flux kustomizations (`ks.yaml`). Each Flux kustomization then applies a `HelmRelease` or other resources for the application.

[Renovate](https://github.com/renovatebot/renovate) watches the whole repository for dependency updates and opens a PR for each. After a PR merges, Flux applies the change. [Kritika](./kubernetes/apps/kritika-system/) reviews PRs.

### Directories

```sh
📁 bootstrap     # helmfile and kustomize used to bring up a fresh cluster
📁 kubernetes
├── 📁 apps       # applications, grouped by namespace
└── 📁 components # reusable kustomize components
📁 talos         # machine config templates and per-node patches
```

### Flux Workflow

A `Kustomization` can depend on other `Kustomization` resources, and Flux applies it only after each dependency is healthy. In this example Flux does not deploy `kritika` until its database is ready, and the database waits for the CloudNativePG operator, the image catalog and the backup plugin.

```mermaid
graph TD
    A>Kustomization: cloudnative-pg] -->|Creates| B[HelmRelease: cloudnative-pg]
    C>Kustomization: cloudnative-pg-catalog] -->|Depends on| A
    D>Kustomization: cloudnative-pg-plugin] -->|Depends on| A
    E>Kustomization: kritika-database] -->|Depends on| C
    E -->|Depends on| D
    E -->|Creates| F[Cluster: kritika-postgres]
    G>Kustomization: kritika] -->|Depends on| E
    G -->|Creates| H(HelmRelease: kritika)
```

---

## 😶‍🌫️ Cloud Dependencies

Most of my infrastructure and workloads are self-hosted, but I rely on a few cloud services to avoid chicken-and-egg problems and to keep things running whether or not the cluster is up.

| Service                                   | Use                                                           |
| ----------------------------------------- | ------------------------------------------------------------- |
| [1Password](https://1password.com/)       | Secrets with [External Secrets](https://external-secrets.io/) |
| [Cloudflare](https://www.cloudflare.com/) | Domain, DNS and tunnel for public routes                      |
| [GitHub](https://github.com/)             | Hosting this repository and CI/CD                             |
| [Pushover](https://pushover.net/)         | Kubernetes alerts and application notifications               |

---

## 🌎 DNS

Two instances of [ExternalDNS](https://github.com/kubernetes-sigs/external-dns) run in the cluster. One syncs private records to my UniFi gateway with the [UniFi webhook provider](https://github.com/home-operations/external-dns-unifi-webhook). The other syncs public records to Cloudflare. An application's `HTTPRoute` attaches to either `envoy-internal` or `envoy-external`: the UniFi instance creates a record for every route, and the Cloudflare instance only for routes on `envoy-external`.

---

## ⚙️ Hardware

### Compute

```mermaid
graph TD
    subgraph cp["ASUS NUC 14 Pro (Core Ultra 5 125H) × 3 · 96 GB RAM · 2.5 GbE · aang, katara, sokka"]
        os["OS: 480 GB Samsung SM863a SATA SSD"]
        local["Local storage: 1 TB Corsair MP600 Micro NVMe (2242)"]
        ceph["Rook-Ceph: 4 TB Seagate FireCuda 530 NVMe (2280)"]
    end
    subgraph ai["NVIDIA DGX Spark (GB10) × 1 · 128 GB RAM · 10 GbE + ConnectX-7 · iroh"]
        aios["OS and models: 4 TB Samsung NVMe"]
    end
    cp -->|"3 × 4 TB = 12 TB raw Ceph"| pool[("Ceph pool")]
```

| Node                      | CPU                | RAM    | OS disk                    | Local storage            | Ceph OSD                  |
| ------------------------- | ------------------ | ------ | -------------------------- | ------------------------ | ------------------------- |
| `aang`, `katara`, `sokka` | Core Ultra 5 125H  | 96 GB  | 480 GB Samsung SM863a SATA | 1 TB Corsair MP600 Micro | 4 TB Seagate FireCuda 530 |
| `iroh` (DGX Spark, GB10)  | 20-core Arm (GB10) | 128 GB | 4 TB Samsung NVMe          | shared with the OS disk  | none (tainted `ai`)       |

All nodes use jumbo frames on an active-backup `bond0`. The three mini PCs run a single 2.5 GbE link each. `iroh` uses its onboard 10 GbE, and its ConnectX-7 ports are left alone.

### Storage

**NAS**: 45Drives HL15 chassis · Intel Core i5-12600K · 128 GB RAM · 2.5 GbE · TrueNAS Community Edition 25.10 / ZFS. It serves NFS and S3 for media, bulk storage and backups, and runs the NUT server for the UPS.

```mermaid
graph TD
    subgraph nas["NAS · 45Drives HL15 · i5-12600K · 128 GB RAM · TrueNAS"]
        boot["boot-pool: 250 GB WD Black SN770 NVMe"]
        subgraph air["air: bulk pool · 300 TiB raw"]
            v0["raidz1: 5 × 22 TB Seagate IronWolf Pro"]
            v1["raidz1: 5 × 22 TB Seagate IronWolf Pro"]
            v2["raidz1: 5 × 22 TB Seagate IronWolf Pro"]
            slog["SLOG: 1 TB Samsung 980 PRO NVMe"]
        end
        subgraph bk["backups: fast pool · 3.6 TiB"]
            m["mirror: 2 × 4 TB Seagate FireCuda 530 NVMe"]
        end
    end
```

| Pool        | Layout                                | Drives                                                | Notes                                           |
| ----------- | ------------------------------------- | ----------------------------------------------------- | ----------------------------------------------- |
| `air`       | 3 × 5-wide RAIDZ1 (15 drives), 1 SLOG | 15 × 22 TB Seagate ST22000NT001, 1 TB Samsung 980 PRO | 300 TiB raw, lz4, 1M recordsize, bulk and media |
| `backups`   | 1 mirror of 2                         | 2 × 4 TB Seagate FireCuda 530                         | 3.6 TiB, lz4, database and app backups          |
| `boot-pool` | single device                         | 250 GB WD Black SN770                                 | TrueNAS boot                                    |

### Networking

UniFi gateway and switches: routing, VLANs (IoT on VLAN 5) and 2.5 G / 10 G switching.

<!-- TODO: exact UniFi models, UPS model and the rack photo. -->

---

## 🙏 Gratitude and Thanks

Thanks to [onedr0p](https://github.com/onedr0p/home-ops), [buroa](https://github.com/buroa/home-ops) and everyone in the [Home Operations](https://discord.gg/home-operations) Discord community. See [kubesearch.dev](https://kubesearch.dev/) for ideas on what to deploy and how to deploy it.
