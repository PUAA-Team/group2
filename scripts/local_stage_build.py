"""Build two local images from tracked snapshots without switching branches."""
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DOCKER = ["docker", "--context", "desktop-linux" if os.name == "nt" else "default"]
VERSIONS = ("a678db8bd5c77f8416a7b034b651e90dccf42cd4",
            "79978d00a8c907631ecb00af36326bdc7433427e")


def build(rev):
    commit = subprocess.check_output(["git", "rev-parse", "--verify", rev+"^{commit}"],
                                     cwd=ROOT, text=True).strip()
    with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as folder:
        archive = Path(folder) / "src.zip"
        src = Path(folder) / "src"
        subprocess.run(["git", "archive", "--format=zip", "-o", archive, commit,
                        "backend", "deploy/server", "scripts", "frontend", "worker/src",
                        ".dockerignore"], cwd=ROOT, check=True)
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(src)
        (src / "deploy/server/wheels").mkdir(exist_ok=True)
        subprocess.run([*DOCKER, "build", "--progress=plain", "-f", "deploy/server/Dockerfile",
                        "--label", "org.opencontainers.image.revision="+commit,
                        "-t", "local/mt-stage:"+commit[:7], "."], cwd=src, check=True)


if __name__ == "__main__":
    (ROOT / "runtime").mkdir(exist_ok=True)
    for revision in VERSIONS:
        build(revision)
