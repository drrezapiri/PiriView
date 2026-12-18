"""Build from an immutable kit or a clean exported Git tree, never the active Python environment."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zipfile


sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_evidence
from collect_sources import references
from documentation import MANUAL, SHA256, check_assets, check_help
from assemble import HERE, LOCK, digest, numeric, pe, require, stage, write


def verify_snapshot(source, reference):
    entries = {}
    paths = sorted(p for p in source.rglob("*") if p.is_file())
    for path in paths:
        name = path.relative_to(source).as_posix()
        data = path.read_bytes()
        node = entries
        *dirs, leaf = name.split("/")
        for d in dirs:
            node = node.setdefault(d, {})
        node[leaf] = hashlib.sha1(b"blob %d\0" % len(data) + data).digest()

    def tree(folder):
        buf = bytearray()
        for key in sorted(folder, key=lambda x: x + ("/" if isinstance(folder[x], dict) else "")):
            item = folder[key]
            sub = isinstance(item, dict)
            buf += (b"40000 " if sub else b"100644 ") + key.encode() + b"\0"
            buf += tree(item) if sub else item
        return hashlib.sha1(b"tree %d\0" % len(buf) + buf).digest()

    require(tree(entries).hex() == reference["tree"], "Source tree failed verification")
    print("Verified", len(paths), "files for", reference["revision"], flush=True)


def index_bootstrap(app, papers, records):
    """The embedded pip wheel is retained as an archive, including its vendors."""
    package = next(r for r in LOCK if r["name"] == "pip")
    wheel = app / "runtime/Lib/ensurepip/_bundled" / package["filename"]
    require(digest(wheel) == package["sha256"], "Unexpected pip bootstrap wheel")
    prefix = f"pip-{package['version']}.dist-info/licenses/"
    with zipfile.ZipFile(wheel) as archive:
        require(prefix + "LICENSE.txt" in archive.namelist(), "Missing pip license")
        for member in archive.infolist():
            name = member.filename
            if member.is_dir() or not (name.startswith(prefix) or name == "pip/_vendor/vendor.txt"):
                continue
            data = archive.read(member)
            label = hashlib.sha256(data).hexdigest() + ".txt"
            if not (papers / label).exists():
                (papers / label).write_bytes(data)
            records[wheel.relative_to(app).as_posix() + "!/" + name] = label


def inventory(root, app, info, compiler, kind):
    print("Collecting license and component evidence", flush=True)
    evidence = root / "evidence"
    evidence.mkdir()
    shutil.copyfile(root / "wheel-exclusions.json", evidence / "wheel-exclusions.json")
    papers = app / "Licenses"
    shutil.copytree(HERE / "legal", papers)
    shutil.copytree(app / "runtime/Lib/site-packages/piriview/help_data/licenses", papers / "references")
    for item in ["LICENSE", "THIRD_PARTY_NOTICES.md", "COPYRIGHT.md", "DISCLAIMER.md"]:
        shutil.copyfile(app / item, papers / (item + ".txt" if item == "LICENSE" else item))
    records = {}
    for p in sorted((app / "runtime").rglob("*")):
        name = p.name.lower()
        # Retain original paths in the index, including alternate spellings and
        # nested package notices whose basenames do not identify their purpose.
        if p.is_file() and (
            name.startswith(("license", "licence", "copying", "copyright", "notice", "authors",
                             "third_party_notice", "third-party-notice", "attribution", "ofl.",
                             "gpl-", "lgpl-", "mpl-"))
            or name.endswith((".license", ".licence", ".license.txt", ".licence.txt"))
            or any(part.lower() in ("licenses", "licences") for part in p.relative_to(app).parts[:-1])
        ):
            key = p.relative_to(app).as_posix()
            label = digest(p) + ".txt"
            if not (papers / label).exists():
                shutil.copyfile(p, papers / label)
            records[key] = label
    index_bootstrap(app, papers, records)
    write(papers / "index.json", records)
    packages = [r for r in LOCK if r["scope"] == "runtime"]
    ffmpeg, = (app / "runtime/Lib/site-packages/imageio_ffmpeg/binaries").glob("*.exe")
    compiler_meta = dict(path=compiler.name, sha256=digest(compiler), engine=kind)
    write(evidence / "compiler.json", compiler_meta)
    selected = references()
    selected += [dict(name="PiriView", revision=info["revision"], status="Source archive in BuildKit"),
                 dict(name=ffmpeg.name, sha256=digest(ffmpeg), status="FFmpeg executable, static codec sources including x264 and x265, patches and build scripts required"),
                 dict(name="Qt Multimedia FFmpeg DLLs", status="Separate matching shared library sources, patches and build scripts required"),
                 dict(name=kind, status="Verify exact compiler, emitted stub, plugins and compression terms")]
    write(evidence / "corresponding-source.json", selected)
    write(evidence / "dependencies.json", LOCK)
    components = [{"type": "library", "name": r["name"], "version": r["version"],
                   "hashes": [{"alg": "SHA-256", "content": r["sha256"]}],
                   "licenses": [{"license": {"name": r["license"]}}],
                   "externalReferences": [{"type": "distribution", "url": r["url"]}]}
                  for r in packages]
    files = sorted(p for p in app.rglob("*") if p.is_file())
    hashes = {p.relative_to(app).as_posix(): digest(p) for p in files}
    require(len(hashes) == len({p.casefold() for p in hashes}), "Windows path collision")
    require(max(map(len, hashes)) <= 178, "Review maximum installation path")
    for name, value in hashes.items():
        if Path(name).suffix.lower() in (".dll", ".exe", ".pyd"):
            components.append({"type": "file", "name": name, "hashes": [{"alg": "SHA-256", "content": value}]})
    write(evidence / "sbom.cdx.json", {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
          "metadata": {"component": {"type": "application", "name": "PiriView", "version": info["version"]},
                       "properties": [{"name": "git:revision", "value": info["revision"]}]},
          "components": components})
    write(app / "files.json", hashes)
    write(evidence / "installed-files.json", {**hashes, "files.json": digest(app / "files.json")})
    shutil.make_archive(str(evidence / "third-party-licenses"), "zip", papers)
    write(evidence / "build.json", info)
    print("Verified", len(files), "payload hashes and", len(records), "notice paths", flush=True)
    return evidence


def configure(root, app, info, kind):
    name = "PiriView-Setup"
    version = info["version"]
    quad = ".".join(map(str, numeric(version)))
    identity = root / "identity"
    identity.mkdir()
    (identity / ("community-" + kind + ".id")).write_text(info["revision"], "ascii")
    if kind == "inno":
        (root / "metadata.iss").write_text(
            f'#define PVVersion "{version}"\n#define PVNumeric "{quad}"\n#define PVBase "{name}"\n', "utf-8-sig")
        (root / "setup.iss").write_text((HERE / "setup.iss").read_text("utf-8"), "utf-8-sig")
    else:
        size = sum(p.stat().st_size for p in app.rglob("*") if p.is_file()) // 1024
        (root / "metadata.nsh").write_text(
            f'!define VERSION "{version}"\n!define NUMERIC "{quad}"\n'
            f'!define SIZEKB {size}\n!define FILENAME "{name}.exe"\n', "ascii")
        (root / "setup.nsi").write_text((HERE / "setup.nsi").read_text("utf-8"), "utf-8-sig")
        shutil.copyfile(HERE / "RetireFiles.ps1", root / "RetireFiles.ps1")
        commands = []
        for p in sorted(app.rglob("*"), reverse=True):
            path = str(p.relative_to(app)).replace("/", "\\").replace("$", "$$")
            require('"' not in path and "*" not in path and "?" not in path, "Unsafe uninstall entry")
            commands.append(('Delete' if p.is_file() else 'RMDir') + ' "$INSTDIR\\' + path + '"')
        (root / "remove-owned.nsh").write_text("\n".join(commands) + "\n", "utf-8-sig")
    return root / (name + ".exe")


def compile_installer(root, compiler, kind, app, info, evidence):
    target = configure(root, app, info, kind)
    print("Compiling installer. Compression may take several minutes.", flush=True)
    cmd = [compiler, "setup.iss"] if kind == "inno" else [compiler, "-V3", "setup.nsi"]
    with (root / "compiler.log").open("wb") as stream:
        process = subprocess.Popen(cmd, cwd=root, stdout=stream, stderr=subprocess.STDOUT)
        start = time.monotonic()
        while process.poll() is None:
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                print("Compiler active for", int(time.monotonic() - start), "seconds", flush=True)
    if process.returncode:
        print((root / "compiler.log").read_bytes()[-2000:].decode("utf-8", "replace"), flush=True)
        raise ValueError(f"Compilation failed. See {root / 'compiler.log'}")
    require(target.stat().st_size > 100_000_000, "Incomplete installer")
    if kind == "nsis":
        pe(target, True)
    elif os.name == "nt":
        require(target.open("rb").read(2) == b"MZ", "Missing installer header")
    build_evidence.finalize(target, compiler, kind, app, info, evidence)
    hashes = [target, *sorted(evidence.iterdir())]
    (root / "SHA256SUMS.txt").write_text("".join(
        digest(p) + "  " + p.relative_to(root).as_posix() + "\n" for p in hashes), "utf-8")
    print("Setup:", target, "\nSHA-256:", digest(target), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--compiler", type=Path)
    parser.add_argument("--kind", choices=("inno", "nsis"), required=True)
    parser.add_argument("--cross-zig", type=Path)
    args = parser.parse_args()
    require(sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32, "Use x64 CPython 3.12")
    source, root = args.source.resolve(), args.root.resolve()
    ref = json.loads(args.reference.read_text("utf-8"))
    verify_snapshot(source, ref)
    kit = args.reference.resolve().parent
    require(ref["documents"] == SHA256, "Documentation pins disagree with this source revision")
    check_assets(kit)
    require(digest(kit / "source.zip") == ref["sha256"], "Source ZIP mismatch")
    require(ref.get("working_tree") in ("clean", "dirty"), "Export this revision with the matching kit tool")
    compiler = args.compiler.resolve() if args.compiler else None
    root.mkdir(exist_ok=False)
    if os.name == "nt" and args.kind == "nsis":
        from PiriViewResume import select_nsis
        compiler = select_nsis(compiler, root / "nsis", args.cache.resolve())
        print("Using verified amd64 NSIS:", compiler, flush=True)
    require(compiler and compiler.is_file(), "Missing installer compiler")
    app, info = stage(source, root, args.cache.resolve(), ref["revision"],
                      args.cross_zig.resolve() if args.cross_zig else None)
    require(info["version"] == ref["version"], "Kit and application versions differ")
    check_help(source, app / "runtime/Lib/site-packages/piriview/help_data")
    manual = app / "Documentation" / MANUAL
    manual.parent.mkdir()
    shutil.copyfile(kit / MANUAL, manual)
    require(digest(manual) == SHA256[MANUAL], "Manual copy failed")
    info["manual_sha256"] = SHA256[MANUAL]
    info.update(tree=ref["tree"], working_tree=ref["working_tree"], source_sha256=ref["sha256"],
                documents=SHA256)
    evidence = inventory(root, app, info, compiler, args.kind)
    if os.name == "nt":
        subprocess.run([app / "runtime/python.exe", "-I", "-B", "-X", "utf8",
                        app / "validate_installed.py", root / "stage-checks", "--stage"],
                       check=True, cwd=app, env={**os.environ, "QT_QPA_PLATFORM": "offscreen",
                       "PATH": os.path.join(os.environ["SystemRoot"], "System32"),
                       "PIP_CONFIG_FILE": "NUL"})
    else:
        require(args.cross_zig, "Cross-build requires a verified Zig toolchain")
        print("Cross-compiled payload. Windows execution pending.", flush=True)
    compile_installer(root, compiler, args.kind, app, info, evidence)
    build_evidence.retain(kit, evidence)


if __name__ == "__main__":
    main()
