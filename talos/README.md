# Talos

This directory holds the [Talos Linux](https://www.talos.dev) machine configuration for the cluster.
Patches of several YAML documents build the configuration in layers. Nothing applies this directory
automatically. Tasks render the configuration on demand, and `talosctl` pushes it to the nodes.

## Layout

| Path                                    | Purpose                                                     |
| --------------------------------------- | ----------------------------------------------------------- |
| `cluster.yaml.j2`                       | Documents applied to every node                             |
| `controlplane.yaml.j2`                  | Control-plane-only documents, including `machine.type`      |
| `workers.yaml.j2`                       | Worker-only documents, including `machine.type`             |
| `nodes/<role>/<node>.yaml.j2`           | Per-node documents (hostname, zone, network, disks, taints) |
| `schematic.yaml.j2`                     | Shared [Image Factory](https://factory.talos.dev) schematic |
| `nodes/<role>/<node>.schematic.yaml.j2` | Optional per-node schematic override (`iroh` has one)       |
| `mise.toml`                             | Tasks (`mise run //talos:...`)                              |

## Nodes

| Node                      | Role          | Hardware                  | Notes                                           |
| ------------------------- | ------------- | ------------------------- | ----------------------------------------------- |
| `aang`, `katara`, `sokka` | control plane | Intel mini PCs, `amd64`   | Schedulable, Rook Ceph and Miroir disks         |
| `iroh`                    | worker        | NVIDIA DGX Spark, `arm64` | Tainted `ai`, own schematic with NVIDIA modules |

## Rendering

`mise run //talos:render-config <node>` builds the final machine configuration in three layers:

```
talosctl machineconfig patch <(cluster.yaml.j2) \
    -p @<(controlplane.yaml.j2 | workers.yaml.j2) \
    -p @<(nodes/<role>/<node>.yaml.j2)
```

Each layer passes through `minijinja-cli` (strict Jinja templating) and `op inject` before `talosctl`
merges the layers. The task passes the schematic ID and the node name as `-D` defines. `talosctl`
merges each later patch into the earlier layers with a strategic merge. It deep-merges documents
that have the same kind and name, and it appends new documents.

The task chooses the role by the file of the node: if `nodes/workers/<node>.yaml.j2` exists, the
node is a worker, and any other node is a control plane node. The role patch sets `machine.type`,
and the node file does not.

This repository holds no secrets. The 1Password document `talos-secrets` in the `kube-secrets`
vault holds the secrets bundle that `talosctl gen secrets` writes. The templates read its values by
key path, for example `{{ certs.os.crt }}`. Other secrets, such as the NUT password, are
`op://` references that `op inject` resolves.

## Schematics

The schematic defines the Image Factory build: the system extensions and the kernel arguments. The
hidden `//talos:schematic-id` task sends the schematic to the factory with a POST request. The
factory returns an ID that it derives from the content. The templates put this ID in the installer
image of the `UnattendedInstallConfig` document. The `download-image` and `upgrade-node` tasks use
the same ID.

The task resolves the schematic for each node. If `nodes/<role>/<node>.schematic.yaml.j2` exists,
the task uses it. If not, the task uses the shared `schematic.yaml.j2`. An override is a complete
file, not a list of differences. Overrides are for nodes with hardware that differs from the other
nodes. `iroh` has one, because it needs the NVIDIA and Realtek extensions and arm64 kernel
arguments.

A change to a schematic only takes effect at the next Talos upgrade of the node. To install a
changed schematic by hand, run `upgrade-node`, then `apply-node`. Routine Talos and Kubernetes
version changes are declarative: see
[`kubernetes/apps/system-upgrade/tuppr/upgrades/`](../kubernetes/apps/system-upgrade/tuppr/upgrades/).
Do not run a manual upgrade during one of those rollouts.

## Applying changes

Flux does not apply this directory. After you merge a change, apply it to each node from an
up-to-date `main`, one node at a time:

```sh
mise run --yes //talos:apply-node <node> --dry-run
mise run //talos:apply-node <node>
```

A stale checkout pushes older Kubernetes images back to the node. Check the dry run first, because
a diff can print secret values.

## Gotchas

- `machine.ca` merges as one unit of certificate and key. A patch that supplies only `key` blanks
  `crt`. For this reason, `controlplane.yaml.j2` repeats the `crt` reference next to the key.
- The secrets bundle holds certificates and keys as base64 (the v1alpha1 format), but the CA and
  service account documents take PEM. When `talosctl` parses the patch, the YAML `!!binary` tag
  decodes the base64.
- If a template names a bundle key that does not exist, the `minijinja-cli` error prints the first
  100 characters of the secret values near that line.
- Workers only trust the cluster CA. `workers.yaml.j2` has a `KubeAPIServerCAConfig` that lists the
  cluster CA certificate under `acceptedCAs`, and no key.
- The documents in this directory are for Talos 1.15. An older `talosctl` cannot parse them. Run
  `mise exec talosctl@<version> --` if the one on the PATH is older.
- The system disks of the control plane nodes are 480 GB Samsung SM863a drives, which Talos reports
  as `SAMSUNG MZ7KM480`. They are replacing 250 GB Samsung 870 EVO drives one node at a time, so
  the install disk selector in `controlplane.yaml.j2` matches both models. A different model needs
  an entry there before it can be installed on.
- The 870 EVO only takes unqueued TRIM, so `FilesystemTrimConfig` trims in small chunks. One big
  pass stalls etcd.

## Common tasks

```sh
mise run //talos:render-config <node>        # render a node's full machine config to stdout
mise run //talos:apply-node <node>           # render and apply (talosctl apply-config)
mise run //talos:upgrade-node <node>         # upgrade Talos using the node's schematic image
mise run //talos:upgrade-k8s <version>       # upgrade Kubernetes across the cluster
mise run //talos:validate                    # validate every node's config with a generated secrets bundle
mise run //talos:download-image <version>    # fetch a metal ISO from the Image Factory
mise run //talos:download-image <version> iroh arm64   # fetch the DGX Spark ISO
mise run //talos:boot-iso <node> <version>   # boot a node into maintenance mode from its JetKVM (aang, katara)
mise run //talos:unmount-iso <node>          # unmount the JetKVM virtual media
mise run //talos:gen-talosconfig             # write a talosconfig from the secrets bundle
mise run //talos:reboot-node <node>          # power cycle a node
mise run //talos:shutdown-node <node>        # shut a node down
mise run //talos:reset-node <node>           # wipe STATE and EPHEMERAL on a node
```

`boot-iso` uses the JetKVM HTTP API (firmware 0.5.12 or newer) at `jetkvm-<node>.porkboi.io`. It
downloads the Image Factory ISO to the JetKVM (and reuses it on later runs), mounts it as a CD-ROM,
power cycles the node and waits for maintenance mode. It then ejects the ISO, because the live image
runs from RAM and a mounted ISO would be booted again after the install reboot. Requirements:

- The JetKVM **DC Power Control** extension. A node that answers `talosctl` is shut down cleanly
  first; otherwise (wiped, broken, or already in maintenance mode) DC power is cut hard. The BIOS
  needs **After Power Failure = Power On** (#3431) or the node stays off when DC returns, and it
  must boot USB/CD before disk. With no media mounted the virtual drive is skipped and the node
  boots from disk.
- A disk without Talos on it. The ISO sets `talos.halt_if_installed`, so on a node that is still
  installed it halts instead of entering maintenance mode (seen on aang). To rebuild an installed
  node, wipe the whole disk first (a plain `talosctl reset` (default wipe mode `all`), not `reset-node`, which keeps
  the boot partition), then run `boot-iso`. On timeout the task ejects the ISO so a power cycle
  boots from disk.
- Tokens from `op://kube-secrets/jetkvm/JETKVM_<NODE>_TOKEN`. Create them as **Control** tokens,
  never Admin (an Admin token is a root shell on the JetKVM).
- The API is plain HTTP on the trusted LAN, as in the JetKVM docs. The Control token is only as
  private as that network.

`--no-power-cycle` mounts the ISO and returns, leaving the reboot to you. The task needs `curl`, `jq`, `op`, `perl`, `ping` and `talosctl`, and checks for them before it touches the node. sokka and iroh have no JetKVM and still use a USB stick.

The tasks that change a node ask for confirmation. Pass `--yes` to `mise run` to skip the prompt in a
script.

After a refactor of these templates, diff the rendered output before and after. Then make sure that
`mise run --yes //talos:apply-node <node> --dry-run` reports "No changes." on every node.
