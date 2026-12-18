"""Run with the deployed interpreter only. Capture only controlled synthetic results."""
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
EXE = RUNTIME / "python.exe"
PKG = RUNTIME / "Lib/site-packages/piriview"
FLAGS = ["-I", "-B", "-X", "utf8"]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def clean(text, folder):
    for p in (ROOT, folder, Path.home(), Path(tempfile.gettempdir())):
        for form in (str(p), p.as_posix(), str(p).replace("\\", "\\\\")):
            text = re.sub(re.escape(form), "[path]", text, flags=re.I)
    return re.sub(r"(?i)\b[a-z]:[\\/]+users[\\/]+[^\\/\n\"']+", "[home]", text)


def integrity(root):
    manifest = json.loads((root / "files.json").read_text("utf-8"))
    require("PiriView.exe" in manifest and "runtime/python.exe" in manifest, "Incomplete file manifest")
    bad = []
    for name, value in manifest.items():
        path = root / name
        require(path.resolve().is_relative_to(root.resolve()), "File escaped installation")
        if not path.is_file() or sha(path) != value:
            bad.append(name)
    require(not bad, "Missing or changed components: " + ", ".join(bad[:12]))
    return len(manifest)


def engines():
    from piriview.ai.engine_install_worker import engine_base
    with tempfile.TemporaryDirectory(prefix="PVengine-") as d:
        base = Path(d)
        interpreter = Path(engine_base(base))
        require(interpreter.is_relative_to(base), "Managed engine still tied to desktop")
        subprocess.run([interpreter, *FLAGS, "-m", "venv", "--copies", base], check=True)
        py = base / "Scripts/python.exe"
        subprocess.run([py, *FLAGS, "-m", "pip", "--version"], check=True)
        subprocess.run([py, *FLAGS, "-c",
                        "import sys,pathlib;sys.exit(0 if pathlib.Path(sys.base_prefix).is_relative_to(sys.argv[1]) else 1)",
                        str(base)], check=True)
        (base / "request.json").write_text(json.dumps(
            dict(protocol=1, job_id="synthetic", operation="diagnostic.echo")), "utf-8")
        subprocess.run([py, *FLAGS, PKG / "ai/runtime/worker.py"], check=True, cwd=base)
        answer = json.loads((base / "result.json").read_text("utf-8"))
        require(answer["job_id"] == "synthetic" and answer["model_execution"] is False, "Worker failed")
    for path in ["ai/runtime/model_worker.py", "ai/training/worker.py", "ai/engine_install_worker.py"]:
        compile((PKG / path).read_bytes(), path, "exec")
    print("Independent venv, pip, diagnostic worker and AI entry files passed.")


def report_status(code, report, qt=False):
    if code == 2:
        return "unavailable"
    if code or report.get("status") != ("ready" if qt else "passed"):
        return "failed"
    if qt:
        return "passed" if report.get("synthetic") is True else "failed"
    checks = report.get("checks", {})
    return "passed" if len(checks) >= 84 and all(v is True for v in checks.values()) else "failed"


def main(dest, stage=False):
    dest = dest.resolve()
    evidence = dest / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    records = {}
    system = dict(python=platform.python_version(), machine=platform.machine(),
                  windows=platform.platform(), stage=stage, tests=records)

    def test(name, args, graphics=False):
        print("Checking", name, flush=True)
        code, message, result = None, "", "failed"
        try:
            proc = subprocess.run([EXE, *FLAGS, *args], cwd=ROOT, timeout=600, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
            code, message = proc.returncode, proc.stdout
            if graphics:
                path = evidence / name / "report.json"
                report = json.loads(path.read_text("utf-8")) if path.is_file() else {}
                result = report_status(code, report, name == "qt")
                if name == "renderer":
                    system["OpenGL"] = [s for s in report.get("capabilities", "").splitlines()
                                        if s.startswith(("OpenGL vendor", "OpenGL renderer", "OpenGL version"))]
            elif code == 0:
                result = "passed"
        except Exception as exc:
            message += "\n" + str(exc)
            if code == 2 and graphics:
                result = "unavailable"
        records[name] = dict(status=result, exit_code=code)
        (evidence / (name + ".log")).write_text(clean(message[-24000:], dest), "utf-8")

    try:
        require(Path(sys.executable).resolve() == EXE.resolve(), "Use the installed runtime")
        system.update(json.loads((RUNTIME / "piriview-runtime.json").read_text("utf-8")))
        system["verified_files"] = integrity(ROOT)
        for name in ("PySide6", "vtk", "piriview"):
            system[name] = metadata.version(name)
        require(system["piriview"] == system["version"] and system["PySide6"] == "6.11.2"
                and system["vtk"] == "9.5.2", "Package versions differ")
        require(system["python"] == "3.12.16" and sys.maxsize > 2**32, "Incorrect CPython")
        records["integrity"] = {"status": "passed"}
    except Exception as exc:
        records["integrity"] = {"status": "failed", "error": clean(str(exc), dest)}
    if not stage and (evidence / "system.json").is_file():
        system_meta = json.loads((evidence / "system.json").read_text("utf-8-sig"))
        versions = [system_meta.get(k) for k in ("installedApps","launcher")]
        if "installer" in system_meta:
            versions.append(system_meta["installer"])
        ok = all(v == system.get("version") for v in versions)
        records["registration"] = {"status": "passed" if ok else "failed"}
    test("dependencies", ["-m", "pip", "--isolated", "--disable-pip-version-check", "check"])
    test("imports", ["-c", "import vtk, PySide6.QtWidgets, numpy, scipy, pydicom, nibabel, SimpleITK, "
          "shapely, libjpeg, openjpeg, rle, xlsxwriter, keyring, supabase, piriview.main"])
    test("startup-and-images", [ROOT / "synthetic.py", dest])
    test("engine", [ROOT / "validate_installed.py", "--engine"])
    test("mp4", ["-c", "from piriview.three_d.video import _ffmpeg_executable; import subprocess,sys;"
          "subprocess.run([_ffmpeg_executable(),'-v','error','-f','lavfi','-i','color=size=64x64:rate=5',"
          "'-frames:v','3','-c:v','libx264','-pix_fmt','yuv420p',sys.argv[1]],check=True)", dest / "test.mp4"])
    if not stage:
        for name, flag in (("renderer", "--check"), ("qt", "--qt-smoke")):
            test(name, ["-m", "piriview.three_d.diagnostic", flag, "--output", evidence / name], True)
    statuses = {v["status"] for v in records.values()}
    code = 1 if "failed" in statuses else (2 if "unavailable" in statuses else 0)
    system["exit_code"] = code
    (evidence / "summary.json").write_text(json.dumps(system, indent=2), "utf-8")
    print(json.dumps(records, indent=2), flush=True)
    archive = dest.with_suffix(".zip")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for p in evidence.rglob("*"):
            if p.is_file() and not p.is_symlink() and p.suffix in (".log", ".json", ".png"):
                b = p.read_bytes() if p.suffix == ".png" else clean(p.read_text("utf-8-sig", errors="replace"), dest).encode()
                z.writestr(p.relative_to(evidence).as_posix(), b)
    print("Review privately:", archive)
    return code


if __name__ == "__main__":
    if sys.argv[1] == "--engine":
        engines()
    else:
        sys.exit(main(Path(sys.argv[1]), "--stage" in sys.argv))
