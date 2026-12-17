"""Build a self-contained MedChain node bundle: no Python and no Docker needed on the hospital's computer.

    python packaging/bundle/build_bundle.py build --target macos-arm64 --version v1.2.0 --out dist/
    python packaging/bundle/build_bundle.py lock [--target ...]     # regenerate locks/<target>.txt (needs uv)
    python packaging/bundle/build_bundle.py targets                 # the targets, as JSON

A bundle is one folder, `medchain-node/`, archived per platform:

    medchain-node            the launcher (medchain-node.cmd on Windows): runs node/native.py with the bundle's
                             own Python, isolated (-I) from any Python on the computer
    runtime/                 CPython from python-build-standalone (pinned by URL and SHA-256 in TARGETS), with
                             the node's dependencies installed from locks/<target>.txt (exact versions, hashes
                             required, wheels only)
    app/                     node/, directory/, scripts/pki.py and preflight.py, models/ (the ECG model and the
                             risk model trained here, as node/Dockerfile does), deploy/node.yml, BUNDLE.json
    README.txt, LICENSE

Run it on a machine of the target's own OS and architecture (CI does: .github/workflows/bundles.yml): it runs
the bundle's Python to train the risk model and to byte-compile. It uses only the standard library, so any
Python 3.10+ can run it. Nothing is signed (see README.txt and the workflow's signing stub).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
LOCKS = HERE / "locks"
NAME = "medchain-node"

PBS = "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/"
PYTHON = "3.12"

# target -> how to build it. `runtime`: python-build-standalone's stripped install_only CPython, pinned by SHA-256.
# `overrides`: pins that differ from node/requirements.txt because the platform has no wheel of the pinned version.
TARGETS: dict[str, dict] = {
    "macos-arm64": {
        "triple": "aarch64-apple-darwin", "os": "macos", "arch": "arm64", "archive": "tar.gz",
        # onnxruntime 1.30's only macOS wheel is macosx_14_0_arm64
        "macos": "14.0",
        "runtime": ("cpython-3.12.16%2B20261215-aarch64-apple-darwin-install_only_stripped.tar.gz",
                    "608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255"),
    },
    "macos-x64": {
        "triple": "x86_64-apple-darwin", "os": "macos", "arch": "x64", "archive": "tar.gz", "macos": "13.0",
        # Intel Macs: torch stopped publishing x86_64 macOS wheels after 2.2.2 (which needs numpy < 2), and
        # onnxruntime after 1.23.2. xgboost 3.1 and later need a newer OpenMP runtime (___kmpc_dispatch_deinit) than
        # the libomp in scikit-learn's Intel wheel, which fix_macos_openmp points it at; 3.0.5 needs none it lacks
        # (check_macos_openmp proves that at build time).
        "overrides": {"torch": "2.2.2", "numpy": "1.26.4", "onnxruntime": "1.23.2", "xgboost": "3.0.5"},
        "runtime": ("cpython-3.12.16%2B20261215-x86_64-apple-darwin-install_only_stripped.tar.gz",
                    "c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995"),
    },
    "windows-x64": {
        "triple": "x86_64-pc-windows-msvc", "os": "windows", "arch": "x64", "archive": "zip",
        "runtime": ("cpython-3.12.16%2B20261215-x86_64-pc-windows-msvc-install_only_stripped.tar.gz",
                    "51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da"),
    },
    "linux-x64": {
        "triple": "x86_64-unknown-linux-gnu", "os": "linux", "arch": "x64", "archive": "tar.gz", "deb": "amd64",
        "runtime": ("cpython-3.12.16%2B20261215-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz",
                    "482ab7e324d42b0701f9ae88a8a86e9591b84a9a89d69e91d760796474609aad"),
    },
    "linux-arm64": {
        "triple": "aarch64-unknown-linux-gnu", "os": "linux", "arch": "arm64", "archive": "tar.gz", "deb": "arm64",
        "runtime": ("cpython-3.12.16%2B20261215-aarch64-unknown-linux-gnu-install_only_stripped.tar.gz",
                    "377068f63325422b75679c9c1b3f9a73d5630ea545b289cfe4bc6b969dfd1c20"),
    },
}

# what goes into app/ (from the repository), as node/Dockerfile copies it into the image
APP_FILES = ["node", "directory", "scripts/pki.py", "scripts/preflight.py", "deploy/node.yml",
             "models/ecg-resnet18.onnx"]
# trimmed from the runtime: never used by a node, and large (C headers, test suites, Tk, pip itself)
PRUNE_DIRS = {"__pycache__", "tests", "test", "idlelib", "tkinter", "turtledemo", "ensurepip", "include"}
PRUNE_TOP = ["share", "include", "lib/tcl8.6", "lib/tk8.6", "lib/itcl4.2.4", "lib/thread2.8.10", "tcl"]
KEEP_TESTS = {"numpy/_core/tests", "numpy/testing"}  # importable modules numpy loads at runtime (keep them)
# wheel folders no node imports: onnxruntime's model-conversion tools and torch's experimental pruning code hold
# the bundle's longest paths. Code that imports from one of them (onnxruntime.tools, onnxruntime.quantization's
# tools, torch.ao.pruning._experimental) fails inside the bundle only: smoke_bundle.py imports the node to catch it
PRUNE_SITE = ["onnxruntime/tools", "torch/ao/pruning/_experimental"]
# the longest path inside a Windows bundle, relative to its folder: Windows refuses paths over 259 characters, and the
# installer (install-native.ps1) unpacks under the hospital's own folder
MAX_BUNDLE_PATH = 150
# the Visual C++ runtime the wheels' DLLs link to, copied from the Windows runner next to python.exe: a clean
# Windows PC may not have the redistributable (Microsoft allows redistributing these files)
VC_RUNTIME = ["msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcomp140.dll", "vcruntime140.dll",
              "vcruntime140_1.dll"]


def archive_name(target: str, version: str) -> str:
    t = TARGETS[target]
    return f"{NAME}-{version}-{target}.{t['archive']}"


def bundle_info(version: str, target: str, lockname: str) -> dict:
    t = TARGETS[target]
    return {"version": version, "target": target, "triple": t["triple"], "python": PYTHON,
            "commit": commit(), "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "lock": lockname, "signed": False}


def deb_name(target: str, version: str) -> str:
    return f"{NAME}_{version.removeprefix('v')}_{TARGETS[target]['deb']}.deb"


# -- the lock files (dev time: needs uv) -----------------------------------------------------------


def requirements_for(target: str) -> str:
    """node/requirements.txt with the target's overrides applied (same order, same comments)."""
    overrides = TARGETS[target].get("overrides", {})
    lines = []
    for line in (ROOT / "node" / "requirements.txt").read_text().splitlines():
        name = line.split("==")[0].split("[")[0].strip()
        if name in overrides and "==" in line:
            marker = line.partition(";")[2]
            line = f"{name}=={overrides[name]}" + (f"; {marker.strip()}" if marker else "")
        lines.append(line)
    return "\n".join(lines) + "\n"


def lock(target: str) -> Path:
    t = TARGETS[target]
    LOCKS.mkdir(exist_ok=True)
    out = LOCKS / f"{target}.txt"
    with tempfile.TemporaryDirectory() as tmp:
        req = Path(tmp) / "requirements.txt"
        req.write_text(requirements_for(target))
        env = {**os.environ, **({"MACOSX_DEPLOYMENT_TARGET": t["macos"]} if "macos" in t else {})}
        subprocess.run(["uv", "pip", "compile", "--quiet", "--generate-hashes", "--only-binary", ":all:",
                        "--index-strategy", "unsafe-best-match", "--python-version", PYTHON,
                        "--python-platform", t["triple"], "--no-header", "--no-annotate", "--emit-index-url",
                        str(req), "-o", str(out)], check=True, env=env)
    text = out.read_text()
    out.write_text(f"# {target}: node/requirements.txt, resolved for {t['triple']} by\n"
                   f"#   python packaging/bundle/build_bundle.py lock --target {target}\n"
                   "# The bundle installs exactly these wheels (pip --require-hashes --only-binary :all:).\n" + text)
    return out


# -- the bundle ------------------------------------------------------------------------------------


def run(*cmd, **kw) -> None:
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def fetch_runtime(target: str, cache: Path) -> Path:
    filename, sha256 = TARGETS[target]["runtime"]
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / filename.replace("%2B", "+")
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        print(f"downloading {filename}", flush=True)
        with urllib.request.urlopen(PBS + filename, timeout=120) as r, open(path, "wb") as f:
            shutil.copyfileobj(r, f)
    got = hashlib.sha256(path.read_bytes()).hexdigest()
    if got != sha256:
        raise SystemExit(f"{path.name}: SHA-256 {got}, expected {sha256}")
    return path


def python_in(runtime: Path, target: str) -> Path:
    return runtime / ("python.exe" if TARGETS[target]["os"] == "windows" else "bin/python3")


def site_packages(runtime: Path, target: str) -> Path:
    return runtime / ("Lib/site-packages" if TARGETS[target]["os"] == "windows" else f"lib/python{PYTHON}/site-packages")


def copy_app(app: Path) -> None:
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for rel in APP_FILES:
        src, dst = ROOT / rel, app / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst, ignore=ignore)
        else:
            shutil.copy2(src, dst)


def prune(runtime: Path, target: str) -> None:
    for rel in PRUNE_TOP:
        shutil.rmtree(runtime / rel, ignore_errors=True)
    site = site_packages(runtime, target)
    stdlib = site.parent
    for base in (stdlib, site):
        for path in sorted(base.rglob("*"), key=lambda p: len(p.parts), reverse=True):
            if not path.is_dir() or path.name not in PRUNE_DIRS:
                continue
            rel = path.relative_to(site).as_posix() if path.is_relative_to(site) else ""
            if any(rel == k or rel.startswith(k + "/") for k in KEEP_TESTS):
                continue
            if path.name == "include" and not path.is_relative_to(site):
                continue  # the stdlib has no such package; only wheels' C headers go
            shutil.rmtree(path, ignore_errors=True)
    for rel in PRUNE_SITE:
        shutil.rmtree(site / rel, ignore_errors=True)
    # static libraries and debug symbols nothing loads at run time
    for pattern in ("*.a", "*.lib", "*.pdb"):
        for f in site.rglob(pattern):
            f.unlink()


LAUNCHER_SH = """#!/bin/sh
# MedChain node launcher: runs node/native.py with this bundle's own Python, isolated (-I) from any Python on this
# computer. `medchain-node --help` lists the commands.
here=$(cd "$(dirname "$0")" && pwd -P)
MEDCHAIN_LAUNCHER="$here/medchain-node"
export MEDCHAIN_LAUNCHER
exec "$here/runtime/bin/python3" -I -m node.native "$@"
"""

LAUNCHER_CMD = """@echo off
rem MedChain node launcher: runs node\\native.py with this bundle's own Python, isolated (-I) from any Python on
rem this computer. `medchain-node --help` lists the commands.
set "MEDCHAIN_LAUNCHER=%~dp0medchain-node.cmd"
"%~dp0runtime\\python.exe" -I -m node.native %*
exit /b %ERRORLEVEL%
"""

README = """MedChain node {version} for {target}
{rule}

A self-contained MedChain hospital node: it brings its own Python ({python}) and every library it needs,
so this computer needs neither Python nor Docker. Built from {commit}.

You normally never open this folder: the MedChain installer downloads it, checks it against SHA256SUMS,
and runs it. See deploy/install/ in the repository, and the README's "Install a hospital" section.

  {launcher} --help                 the commands
  {launcher} version
  {launcher} data validate FILE     check a data export before the node trains on it

This build is NOT code-signed:
  - macOS: the installer command shows no warning. If you download this archive in a browser and open
    the program by hand, macOS says it "cannot be opened because the developer cannot be verified":
    Control-click (right-click) the file, choose Open, then Open again; or allow it under System
    Settings > Privacy & Security > Open Anyway.
  - Windows: the installer command shows no warning. If you download this archive in a browser and run
    the program by hand, SmartScreen says "Windows protected your PC": click More info, then Run anyway.

No telemetry and no auto-update: the node talks only to the hub and the hospitals of your network.
"""


def macos_rpaths(lib: Path) -> list[str]:
    out = subprocess.run(["otool", "-l", str(lib)], capture_output=True, text=True, check=True).stdout.splitlines()
    return [out[i + 2].split()[1] for i, line in enumerate(out) if line.strip() == "cmd LC_RPATH"]


def fix_macos_openmp(site: Path) -> None:
    """xgboost's macOS wheel looks for the OpenMP runtime only where Homebrew puts it (/opt/homebrew/opt/libomp, or
    /usr/local on Intel), which a hospital's Mac does not have. Point it at the libomp scikit-learn's wheel already
    ships (one OpenMP runtime in the process, not two), and sign it again: changing a Mach-O voids its ad-hoc
    signature, and Apple Silicon refuses to load an unsigned library."""
    lib = site / "xgboost" / "lib" / "libxgboost.dylib"
    omp = site / "sklearn" / ".dylibs" / "libomp.dylib"
    if not lib.is_file() or not omp.is_file():
        raise SystemExit(f"expected {lib} and {omp}: has the xgboost or scikit-learn wheel changed its layout?")
    args = []
    for rpath in macos_rpaths(lib):
        if rpath.startswith("/"):
            args += ["-delete_rpath", rpath]
    run("install_name_tool", *args, "-add_rpath", "@loader_path/../../sklearn/.dylibs", lib)
    run("codesign", "--force", "--sign", "-", lib)


def check_macos_openmp(site: Path) -> None:
    """Every OpenMP symbol libxgboost imports must be exported by the libomp it now points at: otherwise it fails
    to load on a hospital's Mac (the macos-x64 build once did, with xgboost 3.4.1), so fail here, before training."""
    lib = site / "xgboost" / "lib" / "libxgboost.dylib"
    omp = site / "sklearn" / ".dylibs" / "libomp.dylib"

    def symbols(*args: str) -> set[str]:
        out = subprocess.run(["nm", *args], capture_output=True, text=True, check=True).stdout.split()
        return {w for w in out if w.lstrip("_").startswith(("kmpc_", "omp_"))}

    missing = symbols("-u", str(lib)) - symbols("-gU", str(omp))
    if missing:
        raise SystemExit(f"{lib.name} needs OpenMP symbols that {omp} does not export: {', '.join(sorted(missing))}. "
                         "Pin an xgboost release built against an older OpenMP for this target.")


def copy_vc_runtime(runtime: Path) -> None:
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    copied = []
    for name in VC_RUNTIME:
        if (system / name).is_file():
            shutil.copy2(system / name, runtime / name)
            copied.append(name)
    for needed in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll", "vcomp140.dll"):
        if needed not in copied:
            raise SystemExit(f"{needed} is not in {system}: the Windows bundle needs the Visual C++ runtime to ship it")


def check_path_lengths(bundle: Path) -> None:
    over = sorted((len(p.relative_to(bundle.parent).as_posix()), p.relative_to(bundle).as_posix())
                  for p in bundle.rglob("*") if len(p.relative_to(bundle.parent).as_posix()) > MAX_BUNDLE_PATH)
    if over:
        raise SystemExit(f"{len(over)} paths are over {MAX_BUNDLE_PATH} characters inside the bundle (Windows refuses "
                         "paths over 259 characters). Prune their trees:\n"
                         + "\n".join(f"  {n} {path}" for n, path in reversed(over)))


def write_launcher(bundle: Path, target: str) -> None:
    if TARGETS[target]["os"] == "windows":
        (bundle / "medchain-node.cmd").write_text(LAUNCHER_CMD.replace("\n", "\r\n"), newline="")
    else:
        launcher = bundle / "medchain-node"
        launcher.write_text(LAUNCHER_SH)
        launcher.chmod(0o755)


def commit() -> str:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def tree_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink())


def make_archive(bundle: Path, out: Path) -> None:
    if out.suffix == ".zip":
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for f in sorted(bundle.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(bundle.parent).as_posix())
    else:
        def clean(info: tarfile.TarInfo) -> tarfile.TarInfo:
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            return info

        with tarfile.open(out, "w:gz", compresslevel=9) as t:
            t.add(bundle, arcname=bundle.name, filter=clean)


def make_deb(bundle: Path, target: str, version: str, out: Path) -> None:
    """A .deb for Linux IT departments: the bundle at /opt/medchain-node, `medchain-node` on the PATH. The installer
    (deploy/install/install-native.sh) uses the plain tar.gz instead, per user, with no root."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "pkg"
        shutil.copytree(bundle, root / "opt" / NAME, symlinks=True)
        (root / "usr" / "bin").mkdir(parents=True)
        wrapper = root / "usr" / "bin" / NAME
        wrapper.write_text(f'#!/bin/sh\nexec /opt/{NAME}/{NAME} "$@"\n')
        wrapper.chmod(0o755)
        (root / "DEBIAN").mkdir()
        size_kb = tree_size(root) // 1024
        (root / "DEBIAN" / "control").write_text(
            f"Package: {NAME}\nVersion: {version.removeprefix('v')}\nArchitecture: {TARGETS[target]['deb']}\n"
            "Maintainer: MedChain <https://github.com/Denimworld12/Hospital-Chain>\n"
            f"Installed-Size: {size_kb}\nSection: science\nPriority: optional\n"
            "Homepage: https://github.com/Denimworld12/Hospital-Chain\n"
            "Description: MedChain hospital node (self-contained: brings its own Python)\n"
            " Trains a shared heart-disease model with other hospitals; patient data stays on this computer.\n"
            " Enroll and start it with deploy/install/install-native.sh (MEDCHAIN_BUNDLE=/opt/medchain-node).\n")
        run("dpkg-deb", "--build", "--root-owner-group", "-Zxz", root, out)


def build(target: str, version: str, out_dir: Path, cache: Path, deb: bool, installer: str = "pip") -> dict:
    t = TARGETS[target]
    lockfile = LOCKS / f"{target}.txt"
    if not lockfile.is_file():
        raise SystemExit(f"no {lockfile}: run `build_bundle.py lock --target {target}` first")
    out_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp) / NAME
        bundle.mkdir()
        with tarfile.open(fetch_runtime(target, cache)) as tar:
            tar.extractall(tmp, filter="tar")  # Python 3.12 (3.10.12+, 3.11.4+)
        (Path(tmp) / "python").rename(bundle / "runtime")
        runtime = bundle / "runtime"
        py = python_in(runtime, target)
        sizes = {"runtime_mb": round(tree_size(runtime) / 2**20, 1)}

        pip_env = {**os.environ, "PIP_CONFIG_FILE": os.devnull, "PIP_DISABLE_PIP_VERSION_CHECK": "1",
                   "PIP_NO_CACHE_DIR": "1", "PYTHONNOUSERSITE": "1"}
        if installer == "uv":  # the same wheels, from uv's cache when it has them (faster local builds)
            run("uv", "pip", "install", "--python", py, "--no-deps", "--require-hashes", "--only-binary", ":all:",
                "--index-strategy", "unsafe-best-match", "-r", lockfile)
        else:
            run(py, "-I", "-m", "pip", "install", "--no-deps", "--require-hashes", "--only-binary", ":all:",
                "--no-compile", "--no-warn-script-location", "-r", lockfile, env=pip_env)
        site = site_packages(runtime, target)
        sizes["installed_mb"] = round(tree_size(site) / 2**20, 1)
        for name in sorted(os.listdir(site)):
            p = site / name
            if p.is_dir():
                sizes.setdefault("largest_packages_mb", {})[name] = round(tree_size(p) / 2**20, 1)
        sizes["largest_packages_mb"] = dict(sorted(sizes["largest_packages_mb"].items(), key=lambda kv: -kv[1])[:8])
        run(py, "-I", "-m", "pip", "uninstall", "--yes", "pip", env=pip_env)
        if t["os"] == "macos":
            fix_macos_openmp(site)
            check_macos_openmp(site)
        if t["os"] == "windows":
            copy_vc_runtime(runtime)

        app = bundle / "app"
        copy_app(app)
        # the app's code on the bundle's sys.path, relative to site-packages so the folder can move anywhere
        (site / "medchain.pth").write_text(os.path.relpath(app, site).replace(os.sep, "/") + "\n")
        info = bundle_info(version, target, lockfile.name)
        (app / "BUNDLE.json").write_text(json.dumps(info, indent=2) + "\n")
        # the risk-assessment model, trained by the bundle's own libraries (node/Dockerfile trains it the same way)
        run(py, "-I", "-m", "node.assess.train_tabular", "--csv", ROOT / "data/cardio/cardio_train.csv",
            "--out", app / "models/heart-risk.joblib")

        prune(runtime, target)
        write_launcher(bundle, target)
        launcher = "medchain-node.cmd" if t["os"] == "windows" else "./medchain-node"
        (bundle / "README.txt").write_text(README.format(
            version=version, target=target, rule="=" * (len(version) + len(target) + 21), python=PYTHON,
            commit=info["commit"], launcher=launcher))
        shutil.copy2(ROOT / "LICENSE", bundle / "LICENSE")
        # byte-compiled once here: an installed bundle may sit in a folder its user cannot write to (/opt)
        run(py, "-I", "-m", "compileall", "-q", "-j", "0", runtime, app)
        if t["os"] == "windows":  # only Windows refuses long paths; macOS and Linux have no such limit
            check_path_lengths(bundle)
        sizes["unpacked_mb"] = round(tree_size(bundle) / 2**20, 1)

        artifacts = []
        archive = out_dir / archive_name(target, version)
        make_archive(bundle, archive)
        artifacts.append(archive)
        if deb and "deb" in t:
            debfile = out_dir / deb_name(target, version)
            make_deb(bundle, target, version, debfile)
            artifacts.append(debfile)
    report = {**info, **sizes, "build_seconds": round(time.monotonic() - started),
              "artifacts": {a.name: {"mb": round(a.stat().st_size / 2**20, 1),
                                     "sha256": hashlib.sha256(a.read_bytes()).hexdigest()} for a in artifacts}}
    (out_dir / f"{NAME}-{version}-{target}.sizes.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build one target's bundle")
    b.add_argument("--target", required=True, choices=sorted(TARGETS))
    b.add_argument("--version", required=True, help="the release this bundle is, e.g. v1.2.0")
    b.add_argument("--out", type=Path, default=ROOT / "dist")
    b.add_argument("--cache", type=Path, default=Path(tempfile.gettempdir()) / "medchain-bundle-cache")
    b.add_argument("--deb", action="store_true", help="also build a .deb (Linux targets; needs dpkg-deb)")
    b.add_argument("--installer", choices=("pip", "uv"), default="pip",
                   help="install the locked wheels with the bundle's own pip (default) or with uv")
    lk = sub.add_parser("lock", help="regenerate the lock files (needs uv)")
    lk.add_argument("--target", action="append", choices=sorted(TARGETS))
    sub.add_parser("targets", help="the targets, as JSON")
    args = ap.parse_args(argv)
    if args.cmd == "build":
        build(args.target, args.version, args.out, args.cache, args.deb, args.installer)
    elif args.cmd == "lock":
        for target in args.target or sorted(TARGETS):
            print(lock(target))
    else:
        print(json.dumps({k: {"os": v["os"], "arch": v["arch"], "archive": v["archive"], "deb": v.get("deb")}
                          for k, v in TARGETS.items()}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
