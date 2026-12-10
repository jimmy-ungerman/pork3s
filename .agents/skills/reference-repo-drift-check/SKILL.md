---
name: reference-repo-drift-check
description: >-
    Re-checks this pork3s homelab cluster repo against onedr0p/home-ops and
    buroa/home-ops (public reference repos on near-identical Talos+Flux
    hardware) for config drift worth adopting or fixing. Use this whenever the user asks to "check
    what's changed in onedr0p's repo", "see what's drifted", "compare against
    onedr0p again", "rerun the onedr0p comparison", "check buroa's repo",
    or similar — including
    follow-ups like "anything else drifted?" after a previous round of fixes.
    Always re-fetches both repos fresh; never relies on a past comparison's
    cached assumptions, since their repos move fast and renamed/moved charts are
    a real recurring failure mode worth catching.
---

# Reference repo drift check

Jimmy deliberately keeps pork3s (this repo) close to onedr0p/home-ops and
buroa/home-ops (both are in the home-operations org; buroa's is a close
sibling that shares most tooling and often adopts changes slightly before or
after onedr0p) — same Talos+Flux GitOps pattern, near-identical hardware,
similar app choices. He
does **not** run the torrent/download stack (qbittorrent, autobrr, slskd,
brrpolice, go2rtc, qui, recyclarr, smtp-relay, tautulli, thelounge, zwave,
atuin) — skip those entirely, even where both repos happen to have them.

The goal of this skill is to find real, actionable drift: version lag with a
_reason_ (e.g. a chart literally moved OCI paths and can't be bumped further
without a URL change — this exact thing happened with
`intel-gpu-resource-driver` and is exactly the kind of bug this skill should
catch), structural differences in how an app is wired (chart choice,
persistence, security context, probes), and config in the shared tooling
(Talos, Renovate, CI, bootstrap, mise) that's worth adopting. It is not
looking for cosmetic noise — comments, whitespace, or differences that are
clearly intentional for this cluster (its own OCI chart mirror at
`ocharted.porkboi.io`, its own domain, its own hardware-specific kernel args).

onedr0p is the primary reference. Treat buroa as a second opinion: use it to
confirm a change is a pattern rather than one person's quirk, to catch things
onedr0p doesn't run, and as a tiebreaker when onedr0p looks stale or odd. When
the two disagree, report both and say which pork3s is closer to.

## Why delegate this to a subagent

Comparing two repos file-by-file burns a lot of context on fetches and
reads that the main conversation doesn't need to see — only the findings do.
Launch an `Agent` (general-purpose) with the full brief below rather than
doing the fetching inline. Run it in the background unless the user is
waiting on the result right now.

## Before launching the agent

Get the actual current shape of this repo first so the brief is accurate,
since apps get added/removed/renamed between runs:

```bash
find kubernetes/apps -mindepth 2 -maxdepth 2 -type d | sort
```

This gives the real namespace/app list to hand to the agent — don't rely on
a list from a previous run of this skill, it goes stale.

## The agent brief

Spawn one `Agent` call (subagent_type: general-purpose) with a prompt that
includes:

1. **The actual current app list** from the command above, so the agent
   knows what "shared" means without guessing.
2. **Instructions to fetch both repos fresh** — prefer shallow clones
   (`git clone --depth 1 https://github.com/onedr0p/home-ops.git` and
   `https://github.com/buroa/home-ops.git`, each into its own scratch dir;
   record both commit SHAs) over many individual `gh api contents` calls; it's faster
   for bulk file comparison and avoids rate limits. Use
   `git ls-tree -r --name-only HEAD` or plain `find` on the clone to get
   exact paths rather than assuming directory structure matches ours.
   buroa's namespaces differ from ours and onedr0p's (e.g. `media`,
   `networking`, `observability`, `openebs-system`), so match apps by app
   name, not by namespace.
3. **The comparison scope**, explicitly:
    - Apps shared by namespace+name with onedr0p (and by app name with buroa): diff
      the chart tag + OCI url (here `spec.chart.spec` in `app/helmrelease.yaml`;
      a reference may still use `app/ocirepository.yaml`) and the
      `helmrelease.yaml` values for each. Flag a version a few patches behind as low-priority
      noise; flag a chart whose OCI url differs, or whose values use a
      meaningfully different architecture (different chart entirely,
      different persistence/security/probe setup), as a real finding.
    - **Per-app spec drift, not just chart versions.** Version/URL checks alone
      missed real findings (e.g. kritika's CNPG `Cluster` lacked
      `primaryUpdateMethod: switchover`, `synchronous` replication and required
      pod anti-affinity that both references set, which caused a ~3 minute
      database outage on a rolling update). For every shared app, diff
      `helmrelease.yaml` `values` key by key (controllers: strategy, replicas,
      probes, resources, securityContext, env, initContainers; service/route;
      persistence; `defaultPodOptions`: securityContext, affinity, topology
      spread, priorityClass; reloader/pod annotations; monitors; HelmRelease
      install/upgrade/rollback settings), and diff every other resource in the
      app directory: `database/` (CNPG `Cluster`, `Database`, `ImageCatalog`,
      `Pooler`, backups), routes, `PodMonitor`/`ServiceMonitor`,
      `PrometheusRule`, `ExternalSecret`, network policies, kopiur/PVC, the
      app `kustomization.yaml` resource list, and `ks.yaml` (`healthChecks`,
      `healthCheckExprs`, `dependsOn`, `wait`, `timeout`, `postBuild`). Also
      compare every CNPG `Cluster` in pork3s against the references'
      equivalents, and `kubernetes/components/`. Classify each difference as
      adopt / intentional (with the reason) / cosmetic, and for context-dependent
      advice (e.g. required anti-affinity with only 2 instances) say what it
      implies for this cluster.
    - When a chart tag looks stuck (same version across multiple runs of this
      skill, or clearly behind for no obvious reason), verify with
      `helm pull`/`helm show values` against the chart source's own `url`
      — if the current tag is the newest one that URL actually serves, the
      chart may have moved to a new OCI path upstream (this happened with
      `ghcr.io/intel/intel-resource-drivers-for-kubernetes/intel-gpu-resource-driver-chart`
      → `ghcr.io/intel/intel-gpu-resource-driver-chart`). Don't just report
      "behind," figure out _why_.
    - Bootstrap steps (`bootstrap/`), Talos config (`talos/*.j2`), Renovate
      config (`.renovaterc.json5`), GitHub workflows (`.github/workflows/`),
      and `.mise/config.toml` — diff these directly, they're small enough to
      read in full on both sides.
    - Apps that exist in only one repo (including apps buroa has that neither
      pork3s nor onedr0p do): note them by name in one line each,
      don't deep-dive unless something about the name suggests it's directly
      relevant to something Jimmy already runs.
4. **Verification requirement**: don't report a finding on the strength of a
   single file read. Confirm a chart version actually exists and resolves
   (`helm show values oci://... --version X`), confirm a referenced file
   path is real, and where kubectl/talosctl access is available in the
   session, check whether a "finding" is already moot (e.g. a version bump
   that already landed, a feature that's already been adopted since the
   last run of this skill). Treat an unverified claim from a first pass as a
   hypothesis, not a finding.
5. **Output format**: a report grouped by area (Apps by namespace, Bootstrap,
   Talos, Renovate, CI/Workflows, mise), most actionable/interesting findings
   first within each section, explicitly separating "worth fixing" from
   "intentional difference, no action" (and saying _why_ it's intentional —
   e.g. "you don't run a Ceph object store, skip"). Keep it to bullet points,
   not prose paragraphs. For each finding, say which reference repo(s) it comes
   from (onedr0p, buroa, or both); a finding both repos agree on is stronger.
   For the per-app section, group by app, cite the file paths on both sides, and
   list the apps found identical so a clean result is distinguishable from
   an app that was skipped.

## After the agent reports back

Don't just relay the raw report. Skim it against what's already true in
this session/repo (e.g. via memory of past `reference-repo-drift-check` runs, or a
quick `git log`/`gh pr list` check) and strip anything already fixed or
already known to be intentional, so the user isn't re-reading old ground.
Present only what's new or still open, and offer to act on the top item the
way past rounds of this check have gone — one focused PR per fix, not a
giant combined change, unless the user explicitly asks to batch several
together.
