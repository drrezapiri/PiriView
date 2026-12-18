"""Fixed managed nnU-Net installer, contained by the parent's Windows Job Object.

No user commands or plugin code are accepted. Pip logs go directly to a durable
file; process-tree termination includes venv, pip and their spawned children.
"""

import hashlib
import json
import tarfile
import os
from pathlib import Path
import subprocess
import sys


def engine_base(target, runtime=None):
    """Keep installed engines independent of future desktop moves and removals."""
    runtime = Path(sys.executable).parent if runtime is None else Path(runtime)
    if not (runtime / "piriview-runtime.json").is_file():
        return sys.executable
    archive = runtime / "engine-base.tar.gz"
    metadata = json.loads((runtime / "piriview-runtime.json").read_text("utf-8"))
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != metadata["python_sha256"]:
            raise ValueError("The engine base runtime is damaged. Repair PiriView.")
        stream.seek(0)
        base = target / ".base"
        base.mkdir()
        with tarfile.open(fileobj=stream, mode="r:gz") as source:
            source.extractall(base, filter="data")
    return str(base / "python" / "python.exe")


def main(request_path):
    request = Path(request_path)
    if request.is_symlink() or request.stat().st_size > 4096:
        raise ValueError("Unsafe installation request")
    value = json.loads(request.read_text())
    if set(value) != {"target", "variant"} or value["variant"] not in {"cpu", "cuda"}:
        raise ValueError("Unsupported managed installation request")
    target = Path(value["target"])
    if not target.is_absolute() or target.is_symlink() or request.parent != target:
        raise ValueError("Invalid managed installation target")
    interpreter = target / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    source = "https://download.pytorch.org/whl/" + (
        "cpu" if value["variant"] == "cpu" else "cu128"
    )
    steps = [
        (
            [engine_base(target), "-I", "-m", "venv", "--copies", str(target)],
            "Creating Python environment",
        ),
        (
            [
                str(interpreter),
                "-I",
                "-m",
                "pip",
                "--isolated",
                "install",
                "--index-url",
                source,
                "torch==2.11.0",
            ],
            "Installing PyTorch",
        ),
        (
            [
                str(interpreter),
                "-I",
                "-m",
                "pip",
                "--isolated",
                "install",
                "--index-url",
                "https://pypi.org/simple",
                "nnunetv2==2.8.1",
            ],
            "Installing nnU-Net",
        ),
    ]
    with (target / "installation.log").open("a", encoding="utf-8") as log:
        for index, (argv, message) in enumerate(steps):
            temp = target / "install.progress.tmp"
            temp.write_text(
                json.dumps({"progress": index / len(steps), "message": message}),
                encoding="utf-8",
            )
            os.replace(temp, target / "install.progress.json")
            log.write(message + "\n" + subprocess.list2cmdline(argv) + "\n")
            log.flush()
            child = subprocess.Popen(
                argv,
                cwd=Path.cwd(),
                stdout=log,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                shell=False,
            )
            code = child.wait()
            if code:
                return code
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise ValueError("Expected a managed installation request")
    raise SystemExit(main(sys.argv[1]))
