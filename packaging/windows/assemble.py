"""Assemble a relocatable CPython installation from exact Windows artifacts."""
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import time
import tomllib
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
LOCK = json.loads((HERE / "windows.lock.json").read_text("utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", "utf-8")


def fetch(row, cache):
    path = cache / row["filename"]
    if path.is_file() and digest(path) == row["sha256"]:
        print("Verified cached", path.name, flush=True)
        return path
    require(not path.exists(), "Invalid cache entry. Move aside and retry: " + str(path))
    temp = path.with_suffix(".part-" + str(os.getpid()))
    print("Acquiring", path.name, row["bytes"], "bytes", flush=True)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(row["url"], timeout=120) as conn, temp.open("wb") as stream:
                shutil.copyfileobj(conn, stream)
            require(digest(temp) == row["sha256"], "Download checksum failed for " + path.name)
            temp.replace(path)
            return path
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def example_only(name):
    """Exclude upstream samples and tests, retaining pydicom display palettes."""
    parts = Path(name).parts
    return ("tests" in parts or parts[-1] == ".gitignore" or
            name.startswith(("pydicom/data/test_files/", "pydicom/data/charset_files/",
                             "matplotlib/mpl-data/sample_data/")) or
            (name.startswith("PySide6/qml/") and name.endswith(".cpp.obj")))


def unpack(wheel, dest, exclusions):
    """Expand locked wheel layouts. No machine-specific console entry points."""
    with zipfile.ZipFile(wheel) as z:
        for member in z.infolist():
            name = member.filename
            if member.is_dir():
                continue
            if example_only(name):
                exclusions.append([wheel.name, name])
                continue
            if ".data/" in name:
                _, category, name = name.split("/", 2)
                require(category in ("data", "scripts"), "Review changed wheel layout")
                # Ancillary manpage or CLI helper, kept outside site-packages.
                path = dest.parents[1] / "extras" / category / name
            else:
                path = dest / name
            require(path.resolve().is_relative_to(dest.parents[1].resolve()), "Unexpected wheel path")
            if path.exists():
                require(path.read_bytes() == z.read(member), "Conflicting wheel file " + name)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with z.open(member) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)


def numeric(value):
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:\.dev(\d+))?", value)
    require(match, "Review mapping for this package version")
    fields = [int(x or 0) for x in match.groups()]
    require(max(fields) <= 65535, "Version does not fit Windows fields")
    return fields


def pe(path, gui=False):
    with path.open("rb") as stream:
        require(stream.read(2) == b"MZ", "Missing PE header")
        stream.seek(60)
        stream.seek(struct.unpack("<I", stream.read(4))[0])
        require(stream.read(6) == b"PE\0\0\x64\x86", "Expected an x64 PE file: " + path.name)
        if gui:
            stream.seek(86, 1)
            require(stream.read(2) == b"\x02\x00", "Console executable instead of GUI")


def compile_launcher(app, work, zig, version, host):
    print("Compiling native x64 launcher and original logo resource", flush=True)
    for name in ["launcher.c", "launcher.rc"]:
        shutil.copyfile(HERE / name, work / name)
    nums = ",".join(map(str, numeric(version)))
    (work / "version.h").write_text(
        f'#define PV_NUMERIC {nums}\n#define PV_VERSION "{version}\\0"\n', "ascii")
    splash = app / "runtime/Lib/site-packages/piriview/assets/piriview_splash_original.png"
    subprocess.run([host, "-I", "-B", "-c",
        "from PIL import Image; import sys; Image.open(sys.argv[1]).crop((208,378,500,670))"
        ".save('PiriView.ico', sizes=[(i,i) for i in (16,24,32,48,64,128,256)])",
        splash], cwd=work, check=True)
    subprocess.run([zig, "rc", "/fo", "launcher.res", "launcher.rc"], cwd=work, check=True)
    subprocess.run([zig, "cc", "-target", "x86_64-windows-gnu", "-Os", "-nostdlib",
        "-isystem", zig.parent / "lib/libc/include/any-windows-any", "-Wl,--subsystem,windows",
        "-Wl,-e,start", "-lkernel32", "-luser32", "launcher.c", "launcher.res",
        "-o", app / "PiriView.exe"], cwd=work, check=True)
    pe(app / "PiriView.exe", True)


def build_wheel(source, work, paths):
    tools = work / "tools"
    tools.mkdir()
    for name in ("setuptools", "wheel", "packaging"):
        with zipfile.ZipFile(paths[name]) as z:
            z.extractall(tools)
    build = work / "project"
    build.mkdir()
    for p in source.iterdir():
        if p.name in ("src", "licenses", "docs"):
            shutil.copytree(p, build / p.name, ignore=shutil.ignore_patterns(
                "__pycache__", "*.pyc", "*.egg-info"))
        elif p.name in ("pyproject.toml", "setup.py", "LICENSE", "CITATION.cff",
                        "account.example.json") or p.suffix == ".md":
            shutil.copyfile(p, build / p.name)
    subprocess.run([sys.executable, "-I", "-B", "-c",
        "import runpy,sys;sys.path.insert(0,sys.argv.pop(1));runpy.run_path('setup.py',run_name='__main__')",
        tools, "-q", "bdist_wheel"], cwd=build, check=True)
    result, = (build / "dist").glob("*.whl")
    return result


def stage(source, root, cache, revision, zig=None):
    """A cross-build uses a host Zig. A Windows build uses the locked Windows tool."""
    app = root / "payload"
    app.mkdir()
    work = root / "work"
    work.mkdir()
    runtime = app / "runtime"
    site = runtime / "Lib/site-packages"
    version = tomllib.loads((source / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    numeric(version)
    for file in ("CITATION.cff", "src/piriview/__init__.py"):
        require('"' + version + '"' in (source / file).read_text("utf-8"), "Version mismatch " + file)
    cache.mkdir(parents=True, exist_ok=True)
    print("Checking runtime and build dependencies", flush=True)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        paths = {r["name"]: p for r, p in zip(LOCK, pool.map(lambda r: fetch(r, cache), LOCK))}
    if zig is None:
        with zipfile.ZipFile(paths["ziglang"]) as z:
            z.extractall(work)
        zig = work / "ziglang/zig.exe"
    print("Preparing full CPython with ensurepip and venv", flush=True)
    with tarfile.open(paths["CPython"]) as tar:
        tar.extractall(work, filter="data")
    (work / "python").rename(runtime)
    for p in list(runtime.rglob("__pycache__")):
        shutil.rmtree(p)
    shutil.copyfile(paths["CPython"], runtime / "engine-base.tar.gz")
    info = dict(revision=revision, version=version, python_sha256=LOCK[0]["sha256"])
    write(runtime / "piriview-runtime.json", info)
    print("Building the application wheel", flush=True)
    wheel = build_wheel(source, work, paths)
    require(wheel.name == f"piriview-{version}-py3-none-any.whl", "Unexpected package version")
    info["wheel"] = dict(name=wheel.name, sha256=digest(wheel))
    exclusions = []
    for r in LOCK:
        if r["scope"] == "runtime" and r["name"] not in ("CPython", "pip"):
            print("Staging", r["name"], r["version"], flush=True)
            unpack(paths[r["name"]], site, exclusions)
    require(digest(runtime / "Lib/ensurepip/_bundled" / paths["pip"].name) ==
            digest(paths["pip"]), "Unexpected pip bootstrap version")
    unpack(wheel, site, exclusions)
    write(root / "wheel-exclusions.json", exclusions)
    for p in site.rglob("*"):
        if p.suffix.lower() == ".dcm":
            require(p.parent == site / "pydicom/data/palettes", "Unexpected medical sample")
        require(not p.name.lower().endswith((".nii", ".nii.gz", ".nrrd", ".mha", ".mnc", ".pt",
                                              ".pth", ".ckpt", ".onnx", ".safetensors", ".h5", ".hdf5")), "Review " + p.name)
    for path in (source / "src/piriview").rglob("*"):
        if path.is_file() and path.suffix in (".py", ".png"):
            require(digest(path) == digest(site / path.relative_to(source / "src")), str(path))
    help_root = site / "piriview/help_data"
    for p in help_root.rglob("*"):
        if p.is_file():
            require(digest(p) == digest(source / p.relative_to(help_root)), "Incorrect help resource")
    for path in ("python.exe", "pythonw.exe", "python312.dll", "Lib/venv/scripts/nt/python.exe",
                 "Lib/site-packages/PySide6/plugins/platforms/qwindows.dll",
                 "Lib/site-packages/PySide6/Qt6Core.dll",
                 "Lib/site-packages/vtkmodules/vtkRenderingOpenGL2.cp312-win_amd64.pyd"):
        pe(runtime / path)
    for path in ("LICENSE", "THIRD_PARTY_NOTICES.md", "DISCLAIMER.md", "COPYRIGHT.md", "CITATION.cff"):
        shutil.copyfile(source / path, app / path)
    for name in ("Shortcuts.ps1", "Validate-Installed-PiriView.ps1", "validate_installed.py", "windows.lock.json",
                 "synthetic.py"):
        shutil.copyfile(HERE / name, app / name)
    reader = (HERE / "WINDOWS.md").read_text("utf-8").split("## Maintainer build", 1)[0]
    (app / "WINDOWS.md").write_text(reader.rstrip() + "\n", "utf-8")
    compile_launcher(app, work, zig, version, runtime / "python.exe" if os.name == "nt" else sys.executable)
    return app, info
