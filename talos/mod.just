set default-list
set default-script
set quiet
set script-interpreter := ['bash', '-euo', 'pipefail']
set shell := ['bash', '-euo', 'pipefail', '-c']

[doc('Validate every node config using a generated throwaway secrets bundle (no 1Password)')]
validate:
    secrets="$(talosctl gen secrets -o -)"
    # Map each op:// reference used by the templates to the matching generated value
    sedscript="$(mktemp)"
    trap 'rm -f "$sedscript"' EXIT
    while IFS='=' read -r key path; do
        printf 's|op://kube-secrets/talos/%s$|%s|g\n' "$key" "$(yq -r -e "$path" <<<"$secrets")"
    done <<'MAP' >"$sedscript"
    CLUSTER_AGGREGATORCA_CRT=.certs.k8saggregator.crt
    CLUSTER_AGGREGATORCA_KEY=.certs.k8saggregator.key
    CLUSTER_CA_CRT=.certs.k8s.crt
    CLUSTER_CA_KEY=.certs.k8s.key
    CLUSTER_ETCD_CA_CRT=.certs.etcd.crt
    CLUSTER_ETCD_CA_KEY=.certs.etcd.key
    CLUSTER_ID=.cluster.id
    CLUSTER_SECRET=.cluster.secret
    CLUSTER_SECRETBOXENCRYPTIONSECRET=.secrets.secretboxencryptionsecret
    CLUSTER_SERVICEACCOUNT_KEY=.certs.k8sserviceaccount.key
    CLUSTER_TOKEN=.secrets.bootstraptoken
    MACHINE_CA_CRT=.certs.os.crt
    MACHINE_CA_KEY=.certs.os.key
    MACHINE_TOKEN=.trustdinfo.token
    MAP
    inject() { minijinja-cli "$@" | sed -f "$sedscript"; }
    for node in "{{ source_directory() }}"/nodes/*/*.yaml.j2; do
        name="$(basename "$node" .yaml.j2)"
        role="$(basename "$(dirname "$node")")"
        [[ "$name" == *.schematic ]] && continue
        talosctl machineconfig patch <(inject "{{ source_directory() }}/cluster.yaml.j2" -D schematic=validate) \
            -p @<(inject "{{ source_directory() }}/${role}.yaml.j2") \
            -p @<(inject "$node") |
            talosctl validate --strict --mode metal --config /dev/stdin
        echo "Validated Talos config: ${name}"
    done

[confirm('Apply Talos config to ' + node + ' [y|N] ?')]
[doc('Apply Talos config to a node')]
apply-node node *args:
    just talos render-config "{{ node }}" | talosctl -n "{{ node }}" apply-config -f /dev/stdin {{ args }}

[doc('Download Talos machine image')]
download-image version node="" arch="amd64":
    export SCHEMATIC="$(just talos schematic-id "{{ node }}")"
    curl -fL --remove-on-error --retry 5 --retry-delay 5 --retry-all-errors --progress-bar \
        -o "{{ source_directory() }}/talos-{{ version }}-{{ arch }}-${SCHEMATIC:0:8}.iso" \
        "https://factory.talos.dev/image/${SCHEMATIC}/{{ version }}/metal-{{ arch }}.iso"
    just log info "Downloaded Talos" version "{{ version }}" schematic "${SCHEMATIC}"

[confirm('Reboot node ' + node + ' [y|N] ?')]
[doc('Reboot a node')]
reboot-node node:
    talosctl -n {{ node }} reboot -m powercycle

[doc('Render Talos config for a node')]
render-config node:
    schematic="$(just talos schematic-id "{{ node }}")"
    role="controlplane"
    if [[ -f "{{ source_directory() }}/nodes/workers/{{ node }}.yaml.j2" ]]; then
        role="workers"
    fi
    talosctl machineconfig patch <(just template "{{ source_directory() }}/cluster.yaml.j2" -D "schematic=${schematic}") \
        -p @<(just template "{{ source_directory() }}/${role}.yaml.j2") \
        -p @<(just template "{{ source_directory() }}/nodes/${role}/{{ node }}.yaml.j2")

[confirm('Reset node ' + node + ' [y|N] ?')]
[doc('Reset a node')]
reset-node node *args:
    talosctl -n "{{ node }}" reset --system-labels-to-wipe STATE --system-labels-to-wipe EPHEMERAL --graceful=false {{ args }}

[confirm('Shutdown node ' + node + ' [y|N] ?')]
[doc('Shutdown a node')]
shutdown-node node *args:
    talosctl -n "{{ node }}" shutdown --force {{ args }}

[confirm('Upgrade Kubernetes to ' + version + ' [y|N] ?')]
[doc('Upgrade Kubernetes version on the cluster')]
upgrade-k8s version:
    talosctl -n "$(talosctl config info -o yaml | yq -r -e '.endpoints[0]')" upgrade-k8s --to {{ version }}

[confirm('Upgrade node ' + node + ' [y|N] ?')]
[doc('Upgrade Talos version on a node')]
upgrade-node node *args:
    talosctl -n "{{ node }}" upgrade -i "$(just talos machine-image "{{ node }}")" -m powercycle --timeout=10m {{ args }}

[private]
schematic-file node="":
    file="{{ source_directory() }}/schematic.yaml.j2"
    if [[ -n "{{ node }}" ]]; then
        for f in "{{ source_directory() }}"/nodes/*/"{{ node }}".schematic.yaml.j2; do
            [[ -f "$f" ]] && file="$f"
        done
    fi
    echo "$file"

[private]
schematic-id node="":
    curl -sX POST --data-binary @<(just template "$(just talos schematic-file "{{ node }}")") "https://factory.talos.dev/schematics" | jq -r '.id'

[private]
machine-image node="":
    just template "{{ source_directory() }}/cluster.yaml.j2" -D "schematic=$(just talos schematic-id "{{ node }}")" | yq -r -e 'select(.kind == "UnattendedInstallConfig") | .installer.image'
