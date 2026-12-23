import os
from pathlib import Path
import shutil
import subprocess

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "staging_release.sh"


@pytest.mark.skipif(not shutil.which("git") or not shutil.which("bash"), reason="needs local git and bash")
def test_plan_requires_ancestry_and_apply_cannot_run_locally(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], text=True).strip()

    git("init", "-q")
    git("config", "user.name", "Synthetic")
    git("config", "user.email", "synthetic@example.invalid")
    git("commit", "--allow-empty", "-qm", "baseline")
    baseline = git("rev-parse", "HEAD")
    git("commit", "--allow-empty", "-qm", "candidate")
    candidate = git("rev-parse", "HEAD")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "RUNNER_", "DOCKER_"))}

    def invoke(mode, first, last):
        return subprocess.run(["bash", str(SCRIPT), mode, first, last], cwd=tmp_path,
                              env=env, text=True, capture_output=True, timeout=10, check=False)

    plan = invoke("--plan", baseline, candidate)
    assert plan.returncode == 0 and "forced failure" in plan.stdout and candidate in plan.stdout
    assert invoke("--plan", candidate, candidate).returncode != 0
    assert invoke("--plan", "latest", candidate).returncode != 0
    assert invoke("--plan", baseline, baseline).returncode != 0
    assert invoke("--apply", baseline, candidate).returncode != 0
