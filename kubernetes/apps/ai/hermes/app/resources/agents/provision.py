"""Creates the git-defined agents on the data volume. Runs before the gateway on every start,
so git wins over edits made to these files on the volume."""

import os
import shutil
import subprocess
from pathlib import Path

from hermes_cli.config import DEFAULT_CONFIG
from ruamel.yaml import YAML

SOURCE = Path("/opt/agents")
ROOT = Path("/opt/data")
PROFILE = ROOT / "profiles" / "scout"
JOB = "homelab-scout"


def install_pushover(home: Path) -> None:
    target = home / "plugins" / "pushover-platform"
    target.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SOURCE / "pushover_init.py", target / "__init__.py")
    shutil.copyfile(SOURCE / "pushover_plugin.yaml", target / "plugin.yaml")
    yaml = YAML()
    path = home / "config.yaml"
    config = (yaml.load(path.read_text()) if path.is_file() else None) or {}
    # Without a version Hermes takes a new file for a years-old one it cannot migrate
    config.setdefault("_config_version", DEFAULT_CONFIG["_config_version"])
    plugins = config.setdefault("plugins", {})
    enabled = plugins.get("enabled") or []
    if "pushover-platform" not in enabled:
        plugins["enabled"] = [*enabled, "pushover-platform"]
        with path.open("w") as out:
            yaml.dump(config, out)


def main() -> None:
    if not PROFILE.is_dir():
        subprocess.run(["/opt/hermes/.venv/bin/hermes", "profile", "create", "scout", "--no-skills", "--no-alias"],
                       check=True, env={**os.environ, "HERMES_HOME": str(ROOT)})
    for home in (ROOT, PROFILE):
        home.mkdir(parents=True, exist_ok=True)
        install_pushover(home)
    shutil.copyfile(SOURCE / "soul.md", PROFILE / "SOUL.md")
    (PROFILE / "scripts").mkdir(exist_ok=True)
    shutil.copyfile(SOURCE / "scout.py", PROFILE / "scripts" / "scout.py")

    # The cron store follows HERMES_HOME, so set it before importing
    os.environ["HERMES_HOME"] = str(PROFILE)
    from cron.jobs import create_job, list_jobs, update_job

    job = {
        "prompt": "Write this week's scout report from the data above.\n\n" + (SOURCE / "ignore.md").read_text(),
        "schedule": "0 7 * * 1",
        "deliver": "pushover",
        "script": "scout.py",
        # The model reads strangers' commit titles, so it gets no tools to act on them
        "enabled_toolsets": [],
        "wrap_response": False,
    }
    existing = next((j for j in list_jobs(include_disabled=True) if j.get("name") == JOB), None)
    if existing:
        update_job(existing["id"], job)
    else:
        create_job(name=JOB, **job)
    print(f"provisioned {JOB}")


if __name__ == "__main__":
    main()
