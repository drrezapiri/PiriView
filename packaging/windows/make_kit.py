"""Export one committed source tree and its reviewed documentation for Windows."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile

from documentation import SHA256, check_assets
from collect_sources import references


def write_kit(target, assets, sha, tree, archive, *, working_tree):
    check_assets(assets)
    target.mkdir(parents=True, exist_ok=False)
    (target / "source.zip").write_bytes(archive)
    with zipfile.ZipFile(target / "source.zip") as z:
        version = tomllib.loads(z.read("pyproject.toml").decode())["project"]["version"]
        for file in ("Build.ps1", "WINDOWS.md"):
            output = "Build-PiriView.ps1" if file == "Build.ps1" else file
            (target / output).write_bytes(z.read("packaging/windows/" + file))
        # Pin the edition to the exported revision even when a different checkout runs this tool.
        if z.read("packaging/windows/documentation.py") != Path(__file__).with_name("documentation.py").read_bytes().replace(b"\r\n", b"\n"):
            raise ValueError("Export using the documentation pins from the requested revision")
        for name in ("windows.lock.json", "native-sources.json", "collect_sources.py"):
            if z.read("packaging/windows/" + name) != Path(__file__).with_name(name).read_bytes().replace(b"\r\n", b"\n"):
                raise ValueError("Export using the source references from the requested revision")
    manifest = dict(revision=sha, tree=tree, source_sha256=hashlib.sha256(archive).hexdigest(),
                    references=references(), release_clearance=False)
    (target / "corresponding-source.json").write_text(json.dumps(manifest, indent=2) + "\n", "ascii")
    for name in SHA256:
        shutil.copyfile(assets / name, target / name)
    check_assets(target)
    ref = dict(version=version, revision=sha, tree=tree, sha256=hashlib.sha256(archive).hexdigest(),
               documents=SHA256, working_tree=working_tree)
    (target / "revision.json").write_text(json.dumps(ref, indent=2) + "\n", "ascii")


def export(repo, target, assets, revision="HEAD"):
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args])
    sha = git("rev-parse", "--verify", revision + "^{commit}").decode().strip()
    tree = git("rev-parse", sha + "^{tree}").decode().strip()
    # Record only the state. Never include local filenames, a patch or untracked bytes.
    dirty = bool(git("status", "--porcelain", "--untracked-files=normal"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    try:
        from source_snapshot import export as export_source
    finally:
        sys.path.pop(0)
    with tempfile.TemporaryDirectory() as work:
        snapshot = Path(work) / "source.zip"
        export_source(repo, sha, tree, snapshot)
        write_kit(target, assets, sha, tree, snapshot.read_bytes(),
                  working_tree="dirty" if dirty else "clean")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("revision", nargs="?", default="HEAD")
    parser.add_argument("--assets", required=True, type=Path, help="Folder containing the manual and tutorial ZIP")
    args = parser.parse_args()
    export(Path(__file__).resolve().parents[2], args.target, args.assets, args.revision)
