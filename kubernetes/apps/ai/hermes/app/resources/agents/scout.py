"""Collects what changed in the reference repos; the cron job injects stdout into the scout's prompt.

Comparing is done here, not by the model: a small model misses things and invents others.
"""

import re
import subprocess
import tempfile
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

OURS = "jimmy-ungerman/pork3s"
REFERENCES = ("onedr0p/home-ops", "buroa/home-ops")
# Apps this cluster does not run, from the reference-repo-drift-check skill
SKIP = set("qbittorrent autobrr slskd brrpolice go2rtc qui recyclarr smtp-relay tautulli thelounge zwave atuin".split())
SHARED_PATHS = ("talos", "bootstrap", ".github", ".renovaterc.json5", "kubernetes/components")
BOT = re.compile(r"renovate|^(fix|feat|chore)\((container|helm|github-action|mise)\)", re.I)
DAYS = "8 days ago"  # A day of overlap on a weekly run
MAX_CHARS = 14000


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def clone(slug: str, root: Path) -> Path:
    target = root / slug.replace("/", "_")
    subprocess.run(["git", "clone", "-q", "--depth", "400", f"https://github.com/{slug}.git", str(target)],
                   check=True, capture_output=True, text=True, timeout=90)
    return target


def apps(repo: Path) -> dict[str, Path]:
    return {p.name: p for p in (repo / "kubernetes" / "apps").glob("*/*") if p.is_dir()}


def charts(app: Path) -> set[str]:
    """OCI chart URLs an app installs from, without versions: Renovate already handles version lag."""
    found: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            if str(node.get("url", "")).startswith("oci://"):
                found.add(node["url"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for file in app.rglob("*.yaml"):
        try:
            for doc in YAML(typ="safe").load_all(file.read_text()):
                walk(doc)
        except (YAMLError, UnicodeDecodeError):
            continue  # Jinja templates and the like
    return found


def commits(repo: Path, slug: str, shared: set[str]) -> list[str]:
    log = git(repo, "log", f"--since={DAYS}", "--no-merges", "--name-only", "--pretty=format:%x00%h%x09%an%x09%s")
    out = []
    for block in filter(None, log.split("\x00")):
        head, *files = block.strip().split("\n")
        sha, author, subject = head.split("\t", 2)
        if BOT.search(author) or BOT.search(subject):
            continue
        touched = set()
        for name in filter(None, files):
            parts = name.split("/")
            if name.startswith("kubernetes/apps/") and len(parts) > 3 and parts[3] in shared:
                touched.add(parts[3])
            touched.update(path for path in SHARED_PATHS if name == path or name.startswith(path + "/"))
        if touched:
            out.append(f"- {subject} | touches {', '.join(sorted(touched))} | https://github.com/{slug}/commit/{sha}")
    return out


def added_apps(repo: Path) -> set[str]:
    log = git(repo, "log", f"--since={DAYS}", "--diff-filter=A", "--name-only", "--pretty=format:")
    return {p[3] for p in (line.split("/") for line in log.split("\n")) if p[-1] == "ks.yaml" and len(p) == 5}


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ours = apps(clone(OURS, Path(tmp)))
        sections = []
        for slug in REFERENCES:
            repo = clone(slug, Path(tmp))
            theirs = apps(repo)
            shared = (set(ours) & set(theirs)) - SKIP
            moved = []
            for name in sorted(shared):
                a, b = charts(ours[name]), charts(theirs[name])
                if a and b and not a & b:
                    moved.append(f"- {name}: ours {', '.join(sorted(a))}; theirs {', '.join(sorted(b))}")
            new = sorted(added_apps(repo) - set(ours) - SKIP)
            sections.append("\n".join([
                f"## {slug}",
                "### Commits to things we also run, last week",
                *(commits(repo, slug, shared) or ["none"]),
                "### Apps they added last week that we do not run",
                *([f"- {n} | https://github.com/{slug}/tree/main/kubernetes/apps/{theirs[n].parent.name}/{n}"
                   for n in new if n in theirs] or ["none"]),
                "### Shared apps installed from a different chart (standing difference, not new)",
                *(moved or ["none"]),
            ]))
    report = "\n\n".join(sections)
    print(report if len(report) <= MAX_CHARS else report[:MAX_CHARS] + "\n(truncated)")


if __name__ == "__main__":
    main()
