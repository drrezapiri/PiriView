"""Cross-platform contract tests. Real installer/desktop execution is a separate check."""
import hashlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
import tomllib

import pytest

from piriview.ai.engine_install_worker import engine_base
from piriview.three_d.process import RendererProcess

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "packaging/windows"
ASSEMBLY = runpy.run_path(str(DIST / "assemble.py"))
VALIDATE = runpy.run_path(str(DIST / "validate_installed.py"))


def test_runtime_pins_and_version():
    lock = ASSEMBLY["LOCK"]
    assert len(lock) == len({row["filename"] for row in lock})
    versions = {r["name"].lower(): r["version"] for r in lock if r["scope"] == "runtime"}
    assert versions["cpython"] == "3.12.16"
    assert versions["vtk"] == "9.5.2" and versions["pyside6"] == "6.11.2"
    assert {"pylibjpeg-libjpeg", "imageio-ffmpeg", "pip", "pylibjpeg-rle", "pylibjpeg-openjpeg"} <= versions.keys()
    assert not ({"torch", "torchvision", "nnunetv2", "ziglang"} & versions.keys())
    for item in lock:
        assert len(bytes.fromhex(item["sha256"])) == 32
        assert item["url"].startswith("https://")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    assert ASSEMBLY["numeric"](version) == [0, 1, 0, 216]
    with pytest.raises(ValueError):
        ASSEMBLY["numeric"]("1.0.2.3.4")


def test_launcher_and_owned_uninstall():
    launcher = (DIST / "launcher.c").read_text("utf-8")
    assert "CreateProcessW(python" in launcher and "CREATE_NO_WINDOW" in launcher
    assert "runtime\\\\python.exe" in launcher and "-I -B -X utf8 -m piriview.main" in launcher
    recipe = (DIST / "setup.nsi").read_text("utf-8")
    assert "Target amd64-unicode" in recipe and "RequestExecutionLevel user" in recipe
    assert "PiriViewCommunity_is1" in recipe and "remove-owned.nsh" in recipe
    assert "RMDir /r" not in recipe and "DeleteRegKey HKLM" not in recipe
    assert 'File /r "payload\\*"' in recipe and "community-nsis.id" in recipe
    assert 'PrivilegesRequired=lowest' in (DIST / "setup.iss").read_text("utf-8")


def test_independent_worker_base_and_hash(tmp_path):
    target = tmp_path / "engine Ø test"
    target.mkdir()
    assert engine_base(target, tmp_path) == sys.executable
    archive = tmp_path / "engine-base.tar.gz"
    with tarfile.open(archive, "w:gz") as t:
        entry = tarfile.TarInfo("python/python.exe")
        entry.size = 4
        t.addfile(entry, io.BytesIO(b"demo"))
    (tmp_path / "piriview-runtime.json").write_text(json.dumps(
        {"python_sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}))
    result = Path(engine_base(target, tmp_path))
    archive.unlink()
    assert result.is_relative_to(target) and result.read_bytes() == b"demo"
    archive.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="damaged"):
        engine_base(target, tmp_path)


def test_missing_or_changed_payload(tmp_path):
    for name in ["runtime/python.exe", "PiriView.exe", "runtime/Lib/site-packages/piriview/help_data/FAQ.md"]:
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"sample")
    (tmp_path / "files.json").write_text(json.dumps({
        f.relative_to(tmp_path).as_posix(): VALIDATE["sha"](f) for f in tmp_path.rglob("*") if f.is_file()}))
    assert VALIDATE["integrity"](tmp_path) == 3
    (tmp_path / "runtime/python.exe").unlink()
    with pytest.raises(RuntimeError, match="python.exe"):
        VALIDATE["integrity"](tmp_path)


def test_exit_two_and_missing_reports_cannot_pass():
    check = VALIDATE["report_status"]
    good = {"status": "passed", "checks": {str(i): True for i in range(84)}}
    assert check(0, good) == "passed"
    assert check(2, good) == "unavailable"
    assert check(0, {}) == "failed"
    assert check(0, {"status": "ready", "synthetic": True}, True) == "passed"
    good["checks"]["0"] = False
    assert check(0, good) == "failed"


def test_installed_renderer_launch_and_early_exit(monkeypatch, tmp_path):
    (tmp_path / "piriview-runtime.json").write_text("{}")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python.exe"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    class Ended:
        def poll(self):
            return 0
    def launch(argv, **kwargs):
        assert argv[:7] == [sys.executable, "-I", "-B", "-X", "utf8", "-m", "piriview.three_d.diagnostic"]
        return Ended()
    monkeypatch.setattr(subprocess, "Popen", launch)
    runner = RendererProcess()
    runner.start()
    assert "before initialization" in runner.poll().message
    path = tmp_path / "PiriView Community/Diagnostics/last-3d.json"
    assert json.loads(path.read_text())["stage"] == "early-close"


def test_upstream_samples_excluded_but_runtime_data_kept():
    exclude = ASSEMBLY["example_only"]
    for name in ("pydicom/data/test_files/image.dcm", "pydicom/data/charset_files/example.dcm",
                 "nibabel/nicom/tests/data/0.dcm", "nibabel/tests/data/t1.nii.gz",
                 "matplotlib/mpl-data/sample_data/example.ima.gz"):
        assert exclude(name)
    for name in ("pydicom/data/palettes/pet.dcm", "piriview/assets/splash.png",
                 "scipy/stats/_sobol_direction_numbers.npz", "numpy/testing/__init__.py",
                 "PySide6/plugins/platforms/qwindows.dll"):
        assert not exclude(name)
