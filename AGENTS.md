# AGENTS.md

Guidance for AI coding agents working in **pork3s**, Jimmy's homelab: a Talos Linux + Kubernetes cluster managed with Flux, Renovate and GitHub Actions. It is closely modelled on [onedr0p/home-ops](https://github.com/onedr0p/home-ops).

## The one rule that matters

**Merging to `main` deploys to the live cluster, and the cluster runs the house.** There is no staging. Flux applies merged changes within minutes. Judge every change by whether it could break the house, not by whether it looks tidy.

- Work on a branch and open a PR. Never push to `main`.
- Do not merge a PR unless Jimmy asked you to, and never bypass checks (`--admin`).
- Do not run mutating `kubectl`, `flux`, `talosctl` or `ceph` commands against the cluster without being asked. Reads are fine.
- Never put secrets in the repo. They come from 1Password through ExternalSecrets.

## Repo layout

```
bootstrap/                 helmfile + kustomize to bring up a fresh cluster
kubernetes/
  apps/<namespace>/<app>/  one directory per app, grouped by namespace
  components/              reusable kustomize components (see below)
talos/                     machine config templates and per-node patches
.github/workflows/         CI, label sync, tag, tensorfold image build
.agents/skills/            repo skills for all agents (.claude/skills is a local symlink to it)
```

Namespaces under `kubernetes/apps`: `actions-runner-system`, `agentgateway-system`, `ai`, `cert-manager`, `cnpg-system`, `default`, `dragonfly-system`, `external-secrets`, `flux-system`, `gpu-operator`, `kopiur-system`, `kritika-system`, `kube-system`, `miroir-system`, `network`, `o11y`, `rook-ceph`, `system-upgrade`.

### Cluster

- Three control-plane mini PCs (`aang`, `katara`, `sokka`, amd64, also schedulable, hold Rook Ceph and Miroir disks) and one NVIDIA DGX Spark worker (`iroh`, arm64) tainted `ai`, which runs only AI workloads.
- A separate NAS provides NFS and S3 for bulk storage and backups.
- Networking is Cilium (veth datapath) with Envoy Gateway; public traffic goes through a Cloudflare tunnel.
- Storage classes: `ceph-block` (Rook) and `miroir-slow` (DRBD). Backups and restores use Kopiur. Databases use CloudNativePG and Dragonfly.

## Adding or changing an app

Every app follows the same shape. Copy a neighbour (for example `kubernetes/apps/default/radarr`) rather than inventing a new layout.

```
kubernetes/apps/<ns>/<app>/
  ks.yaml                  Flux Kustomization (name = app, targetNamespace = ns)
  app/
    kustomization.yaml
    helmrelease.yaml       bjw-s app-template via OCIRepository
    externalsecret.yaml    secrets from 1Password
    pvc.yaml, ...          as needed
```

1. Add `./<app>/ks.yaml` to the namespace's `kubernetes/apps/<ns>/kustomization.yaml`. A missing entry means Flux never deploys it.
2. Keep the `# yaml-language-server: $schema=...` header on each manifest.
3. Use `components:` in `ks.yaml` instead of copying boilerplate:
    - `zeroscaler`: HPA scale-to-zero
    - `kopiur/statefulset`: backup and restore of the config PVC (needs `APP` and `KOPIUR_CAPACITY` under `postBuild.substitute`)
    - `cnpg`, `dragonfly`: database clusters
    - `gpu`: GPU resource claims (AI node)
    - `alerts`: alertmanager and GitHub status wiring (added in the namespace's `kustomization.yaml`, not per app)
4. Pin images by tag **and** sha256 digest. Renovate maintains both.
5. Containers should be hardened by default: `allowPrivilegeEscalation: false`, `readOnlyRootFilesystem: true`, `capabilities.drop: [ALL]`. Add `reloader.stakater.com/auto: "true"` where a config or secret change should restart the pod.
6. Set CPU requests and a memory limit. Apps that care about local time use `TZ: America/Boise`.
7. `${VAR}` substitutions only work where `postBuild.substitute` defines them. Check that each one exists.
8. Prefer a Prometheus rule or alert in the app's directory when failure would be silent. Recent PRs add alerts alongside features.

## Talos

`talos/` holds Jinja templates (`*.yaml.j2`), layered cluster, then role, then node. **Nothing applies automatically**: merged `talos/` changes do nothing until someone runs `apply-node`.

- `mise run //talos:validate` checks every node config with a throwaway secrets bundle, with no 1Password. CI runs it.
- `mise run //talos:render-config <node>` renders a node (needs `op`).
- Rolling out: `apply-node` for config; `upgrade-node` when the schematic or Talos version changes (do `upgrade-node` first, then `apply-node`). Tuppr handles scheduled Talos and Kubernetes upgrades, one node at a time.
- Do `reboot-node`, `reset-node`, `shutdown-node` and `upgrade-*` only when Jimmy asks, one node at a time.
- Gotchas on Talos hostPaths: no `subPath`, and no `Directory` type check on `/var` hostPaths. Removing an address from a node needs a reboot.
- `kubeconfig` and `talosconfig` live in the repo root and are gitignored. `mise.toml` sets `KUBECONFIG`, `TALOSCONFIG` and `FLATE_PATH` for you.

## Tooling

Tasks run through [mise](https://mise.jdx.dev) (monorepo roots: `bootstrap`, `kubernetes`, `talos`). Run `mise tasks --all` for the list. Commonly useful:

| Command                                                     | Purpose                                                 |
| ----------------------------------------------------------- | ------------------------------------------------------- |
| `mise run //kubernetes:render-local-ks <ns> <ks>`           | Render a Flux Kustomization locally with `flate`        |
| `mise run //kubernetes:apply-ks <ns> <ks>`                  | Apply a local Kustomization to the cluster (mutating)   |
| `mise run //kubernetes:sync <hr\|ks\|gitrepo\|ocirepo\|es>` | Force-reconcile a resource kind                         |
| `mise run //kubernetes:view-secret <ns> <secret>`           | Read a secret (sensitive; do not paste output into PRs) |
| `mise run //talos:validate`                                 | Validate all Talos node configs                         |

Other tools: `flate` (renders and validates Flux manifests), `minijinja-cli`, `lefthook` (git hooks, shared config from `home-operations/.github`), `oxfmt` (formatting), `shellcheck`, `crane` (inspect images and charts).

Read-only cluster health checks:

```bash
flux get ks -A --status-selector ready=false
flux get hr -A --status-selector ready=false
kubectl -n rook-ceph exec deploy/rook-ceph-tools -- ceph status
```

## CI and PRs

CI (`.github/workflows/ci.yaml`) runs Extract Images, Pull Images (pulls each new image on a cluster runner), Flate, Talos validate and Zizmor, rolled up into **`Build Success`**, which is required. Konflate posts a rendered manifest diff at `https://konflate.porkboi.io/#/pr/<N>`. Kritika, the self-hosted AI reviewer, also reviews PRs.

- Commits and PR titles use Conventional Commits with the PR number appended: `fix(litellm): stop paid health probes (#3469)`. PRs squash-merge.
- **Always pass `--repo jimmy-ungerman/pork3s` to `gh`.** The repo has no `upstream` remote now, but `gh` defaults have pointed at onedr0p before, and writing to the wrong repo is bad.
- Renovate is the **Mend app** (PRs from `app/renovate`, dashboard in issue 9), not a self-hosted job. When a reviewer or Kritika calls out a fix on a Renovate PR, push it onto the Renovate branch instead of opening a separate PR.
- Use `reviewing-pull-requests` for PR work and `reference-repo-drift-check` to compare against onedr0p/home-ops and buroa/home-ops.

## High-care areas

Treat changes here as high blast radius even when the diff is small. Check cluster health before and after, and never stack two of them back to back.

- **Storage**: `rook-ceph` (operator and cluster), `miroir`, `cloudnative-pg`, `kopiur`.
- **Networking**: `cilium`, `envoy-gateway`, `cloudflare-tunnel`, `cloudflare-dns`, `unifi-dns`, `coredns`.
- **Core**: `flux-operator`, Talos and Kubernetes versions (Tuppr), `cert-manager`, `external-secrets`, `spegel`.

Specific traps:

- **Cilium datapath** changes must roll node by node with reboots, never in place.
- **DB-migrating image bumps**: take a snapshot and have a rollback plan before merging.
- **Kopiur** in-place restores need the secret synced to the app namespace first (the secret itself is central).
- **Secrets** are ExternalSecrets backed by 1Password Connect. Judge key names and mappings from manifests; you cannot read the values.

## Not in this repo

- **Home Assistant** automations, dashboards and entities live in HA itself and are managed through the ha-mcp server, not here. Only the HA deployment lives in `kubernetes/apps/default/home-assistant`.
- Network config (UniFi VLANs, firewall) lives in the UniFi controller. A UniFi MCP is exposed at `unifi-mcp.porkboi.io` (see `kubernetes/apps/ai/unifi-mcp`).
- Shared agent memory runs on memini (`memini.porkboi.io`, deployed from `kubernetes/apps/ai/memini`). Do not store secrets in it.

## Style

- YAML: 2-space indent, `---` document start, schema comment on top. Formatting is enforced by `.editorconfig` and oxfmt.
- Keep changes minimal and match neighbouring apps. Do not refactor unrelated manifests in the same PR.
- Comments explain _why_, not _what_.
