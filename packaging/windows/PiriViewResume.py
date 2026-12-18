"""Select a complete NSIS amd64 toolchain or resume the staged Windows kit.

Run with the build job's isolated CPython 3.12 x64. No setup program is run.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile


# https://packages.msys2.org/packages/mingw-w64-ucrt-x86_64-nsis
NSIS = "mingw-w64-ucrt-x86_64-nsis-3.13-2-any.pkg.tar.zst"
NSIS_HASH = "262c2453ee69924e4995a6f3c685edb96e57e57e749d38f8f89732be6ffccff7"
# https://pypi.org/project/zstandard/0.25.0/#files
WHEEL = "zstandard-0.25.0-cp312-cp312-win_amd64.whl"
WHEEL_HASH = "ffef5a74088f1e09947aecf91011136665152e0b4b359c42be3373897fb39b01"
PYPI = ("https://files.pythonhosted.org/packages/79/3b/"
        "fa54d9015f945330510cb5d0b0501e8253c127cca7ebe8ba46a965df18c5/")
OUTPUT = "PiriView-Setup.exe"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def acquire(cache, name, expected, urls):
    cache.mkdir(parents=True, exist_ok=True)
    file = cache / name
    if file.exists():
        require(digest(file) == expected, f"Wrong cached checksum. Move aside {file} and retry.")
        return file
    print("Downloading build tool", name, flush=True)
    errors = []
    for url in urls:
        try:
            with tempfile.TemporaryDirectory(dir=cache) as folder:
                part = Path(folder) / name
                with urllib.request.urlopen(url, timeout=90) as response, part.open("xb") as out:
                    shutil.copyfileobj(response, out)
                require(digest(part) == expected, f"SHA-256 mismatch for {name} from {url}")
                part.rename(file)
                return file
        except OSError as exc:
            errors.append(f"{url}: {exc}")
    raise OSError("Download failed. Retry with internet access.\n" + "\n".join(errors))


def portable_nsis(folder, cache):
    # Keep compiler, stubs, headers and plug-ins from the same package.
    archive = acquire(cache, NSIS, NSIS_HASH, [
        f"https://{host}/mingw/ucrt64/{NSIS}" for host in ("repo.msys2.org", "mirror.msys2.org")])
    wheel = acquire(cache, WHEEL, WHEEL_HASH, [PYPI + WHEEL])
    with zipfile.ZipFile(wheel) as whl:
        whl.extractall(folder / "tools")
    sys.path.insert(0, str(folder / "tools"))
    try:
        import zstandard
    finally:
        sys.path.pop(0)
    # Use a seekable tar so hard-linked package entries can be resolved.
    with tempfile.TemporaryFile(dir=folder) as unpacked:
        with archive.open("rb") as compressed:
            zstandard.ZstdDecompressor().copy_stream(compressed, unpacked)
        unpacked.seek(0)
        with tarfile.open(fileobj=unpacked, mode="r:") as tar:
            members = [m for m in tar if Path(m.name).parts[:1] == ("ucrt64",)]
            tar.extractall(folder, members=members, filter="data")
    base = folder / "ucrt64"
    data = base / "share/nsis"
    for name in ("Stubs/zlib-amd64-unicode", "Stubs/zlib_solid-amd64-unicode",
                 "Plugins/amd64-unicode/System.dll", "Plugins/amd64-unicode/nsDialogs.dll",
                 "Include/MUI2.nsh"):
        require((data / name).is_file(), "Incomplete NSIS package: " + name)
    # This process is dedicated to building. Never write to Program Files or the registry.
    os.environ["NSISDIR"] = str(data)
    return base / "bin/makensis.exe"


def probe(compiler, folder):
    """Actually compile a small native GUI stub without launching it."""
    from assemble import pe
    folder.mkdir()
    script = folder / "probe.nsi"
    script.write_text('''Target amd64-unicode
!include "MUI2.nsh"
Name "PiriView"
OutFile "probe.exe"
RequestExecutionLevel user
SetCompressor /SOLID zlib
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
Section
    System::Call 'kernel32::GetCurrentProcessId() i.r0'
SectionEnd
''', encoding="ascii")
    proc = subprocess.run([compiler, "-V3", script.name], cwd=folder, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=60)
    if proc.returncode:
        raise RuntimeError(f"NSIS returned {proc.returncode}.\n" + proc.stdout.decode("utf-8", "replace")[-1400:])
    pe(folder / "probe.exe", True)


def select_nsis(installed, work, cache):
    work.mkdir(parents=True, exist_ok=False)
    if installed:
        try:
            probe(installed, work / "installed")
            return installed
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            print("Local NSIS could not compile an amd64-unicode stub:", exc, flush=True)
    print("Preparing isolated NSIS 3.13 x64 with matched stubs and plugins.", flush=True)
    compiler = portable_nsis(work, cache)
    probe(compiler, work / "portable")
    print("Native x64 compiler probe passed.", flush=True)
    return compiler


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def link_payload(old, new, hashes):
    # Use only the files recorded before staging. Exclude logs and any extra files.
    for i, (name, expected) in enumerate(hashes.items(), 1):
        src, dst = old / name, new / name
        require(not Path(name).is_absolute() and ".." not in Path(name).parts and
                src.resolve().is_relative_to(old.resolve()) and dst.resolve().is_relative_to(new.resolve()),
                f"Invalid payload path: {name}")
        require(src.is_file() and not src.is_symlink() and digest(src) == expected,
                f"Changed or missing staged file: {name}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(src, dst)
        except OSError:
            shutil.copyfile(src, dst)
            require(digest(dst) == expected, f"Copy failed: {name}")
        if i % 2000 == 0:
            print(f"Checked {i} of {len(hashes)} files", flush=True)


def publish(kit, root, docs, version):
    exe = root / OUTPUT
    expected = (root / "SHA256SUMS.txt").read_text("utf-8").split()[0]
    require(digest(exe) == expected, "Setup checksum mismatch")
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    subprocess.run([ps, "-NoProfile", "-NonInteractive", "-Command",
                    "if ((Get-Item -LiteralPath $env:PV_SETUP_FILE -ErrorAction Stop).VersionInfo.ProductVersion"
                    " -ne $env:PV_EXPECTED_VERSION) { exit 1 }"],
                   env={**os.environ, "PV_SETUP_FILE": str(exe), "PV_EXPECTED_VERSION": version}, check=True)
    pending = Path(tempfile.mkdtemp(prefix="PV-output-", dir=kit))
    lines = []
    for name, checksum in {OUTPUT: expected, **docs}.items():
        target = pending / name
        shutil.copyfile(exe if name == OUTPUT else kit / name, target)
        require(digest(target) == checksum, "Output copy mismatch: " + name)
        lines.append(f"{checksum}  {name}\n")
    (pending / "SHA256SUMS.txt").write_text("".join(lines), "ascii")
    pending.rename(kit / "Output")
    print("Standalone setup:", kit / "Output" / OUTPUT)
    print("Size:", exe.stat().st_size, "bytes\nSHA-256:", expected)
    print("Build complete. Installation has not been started.")


def resume(job, kit):
    require(os.name == "nt" and sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32,
            "Run with the build job's 64-bit Windows Python 3.12.")
    require(not (kit / "Output").exists(), "Keep the previous Output by renaming it before retrying.")
    source, old = job / "s", job / "out"
    ref = read(kit / "revision.json")
    recipe = source / "packaging/windows"
    require(ref.get("working_tree") in ("clean", "dirty"), "Use the recovery helper supplied with the original build kit")
    require(digest(kit / "source.zip") == ref["sha256"], "Source ZIP mismatch")
    with zipfile.ZipFile(kit / "source.zip") as original:
        for name in ("build.py", "assemble.py", "documentation.py", "build_evidence.py",
                     "collect_sources.py", "PiriViewResume.py"):
            require(original.read("packaging/windows/" + name) == (recipe / name).read_bytes(),
                    "Changed build script: " + name)
    sys.path.insert(0, str(recipe))
    import build
    import documentation
    build.verify_snapshot(source, ref)
    require(ref["documents"] == documentation.SHA256, "Documentation pins disagree")
    documentation.check_assets(kit)
    evidence = old / "evidence"
    info = read(evidence / "build.json")
    summary = read(old / "stage-checks/evidence/summary.json")
    require(read(evidence / "compiler.json")["engine"] == "nsis", "Resume requires an NSIS build")
    require(all(info[k] == ref[k] for k in ("tree", "revision", "version")) and
            summary["revision"] == ref["revision"] and summary["version"] == ref["version"],
            "Kit and staged build differ")
    require(info["source_sha256"] == ref["sha256"] and info["documents"] == ref["documents"] and
            info["working_tree"] == ref["working_tree"], "Wrong source or reader edition")
    groups = {"integrity", "dependencies", "imports", "startup-and-images", "engine", "mp4"}
    require(summary["stage"] and summary["exit_code"] == 0 and groups <= set(summary["tests"]) and
            all(t["status"] == "passed" for t in summary["tests"].values()),
            "Cannot reuse an incomplete staging job")
    hashes = read(evidence / "installed-files.json")
    original_files = read(old / "payload/files.json")
    require(hashes == {**original_files, "files.json": digest(old / "payload/files.json")} and
            hashes["Documentation/" + documentation.MANUAL] == documentation.SHA256[documentation.MANUAL],
            "Staged file manifests disagree")
    root = Path(tempfile.mkdtemp(prefix="r", dir=job))
    print("Private retry directory:", root, flush=True)
    compiler = select_nsis(None, root / "nsis", job.parent / "cache")
    print("Rechecking staged files. No application rebuild.", flush=True)
    app = root / "payload"
    link_payload(old / "payload", app, hashes)
    (root / "work").mkdir()
    shutil.copyfile(old / "work/PiriView.ico", root / "work/PiriView.ico")
    new_evidence = root / "evidence"
    new_evidence.mkdir()
    for name in build.build_evidence.FILES:
        if (evidence / name).is_file():
            shutil.copyfile(evidence / name, new_evidence / name)
    build.write(new_evidence / "compiler.json",
                dict(engine="nsis", path=compiler.name, sha256=digest(compiler),
                     archive=NSIS, archive_sha256=NSIS_HASH))
    try:
        build.compile_installer(root, compiler, "nsis", app, info, new_evidence)
    except Exception:
        log = root / "compiler.log"
        if log.exists():
            print(log.read_bytes()[-2000:].decode("utf-8", "replace"), flush=True)
        raise
    build.build_evidence.retain(kit, new_evidence)
    publish(kit, root, documentation.SHA256, info["version"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", type=Path, required=True, help="Previous PVBuild job directory")
    parser.add_argument("--kit", type=Path, default=Path.cwd(), help="Extracted kit with revision.json")
    args = parser.parse_args()
    resume(args.job.resolve(), args.kit.resolve())

