"""Smoke-test a node bundle on this machine: a local hub (directory), a join code, `medchain-node enroll`, then
`medchain-node start`, and the node must answer /health and be placed by the hub.

    python packaging/bundle/smoke_bundle.py --bundle path/to/medchain-node        # an unpacked bundle
    python packaging/bundle/smoke_bundle.py --source                              # this checkout, no bundle

Only the standard library is used here, so any Python can run it (CI runs it with the bundle's own Python, so
that nothing on the runner is needed). Everything MedChain does runs in the bundle, through its launcher:
the directory is the bundle's own `directory` package (run by the bundle's Python), the keys come from the
bundle's scripts/pki.py, and the hospital is enrolled and started with `medchain-node enroll` and
`medchain-node start`. It also checks that the bundle's Python loads no shared library from outside the
bundle or the operating system (a library from Homebrew or a system Python would not be on a hospital's
computer). On Windows the Visual C++ runtime (msvcp140, vcruntime140, vcomp140) must be the bundle's own copy,
not the operating system's: a clean PC may not have it.

With --source it runs the same steps with this checkout's `python -m node.native` (the unit tests do).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parents[2]
ADMIN = "smoke-admin-token"
CODE_TIMEOUT = 120  # seconds for the node to come up and be placed (a cold first start imports torch)

# where an operating system's own shared libraries live: anything else loaded must be inside the bundle
SYSTEM_LIBS = ("/usr/lib/", "/System/", "/lib/", "/lib64/", "/usr/lib64/", "/usr/libexec/", "/Library/Apple/",
               "/private/var/db/", "/usr/share/")


VC_RUNTIME = re.compile(r"^(msvcp140|vcruntime140|vcomp140|concrt140)", re.I)


def foreign_paths(paths: list[str], bundle: str, windows: bool = False, windir: str = r"C:\Windows",
                  defender: str = r"C:\ProgramData\Microsoft\Windows Defender\Platform") -> list[str]:
    """The loaded libraries that are neither in the bundle nor the operating system's. On Windows the operating
    system is the Windows folder plus Windows Defender's platform folder (it injects MpOAV.dll into every process);
    the Visual C++ runtime counts as foreign unless it is in the bundle, even from the Windows folder."""
    if windows:
        root, system, av = PureWindowsPath(bundle), PureWindowsPath(windir), PureWindowsPath(defender)
        out = []
        for p in paths:
            path = PureWindowsPath(p.removeprefix("\\\\?\\"))
            if path.is_relative_to(root):
                continue
            if path.is_relative_to(system) and not VC_RUNTIME.match(path.name):
                continue
            if path.is_relative_to(av):
                continue
            out.append(p)
        return out
    roots = (str(Path(bundle).resolve()), bundle)
    return [p for p in paths if not p.startswith(roots) and not p.startswith(SYSTEM_LIBS)
            and not p.endswith("/python3")]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def say(text: str) -> None:
    print(f"[smoke] {text}", flush=True)


def https(url: str, data: dict | None = None, token: str | None = None, ca: Path | None = None) -> dict:
    ctx = ssl.create_default_context(cafile=str(ca)) if ca else ssl._create_unverified_context()
    if ca:
        ctx.check_hostname = False  # the hub's certificate names its addresses; the CA is what counts here
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 method="POST" if data is not None else "GET",
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    with urllib.request.urlopen(req, timeout=10, context=ctx) as r:
        return json.load(r)


def wait_for(what: str, check, timeout: float, proc: subprocess.Popen | None = None, log: Path | None = None):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            raise SystemExit(f"{what}: the process exited ({proc.returncode})\n{tail(log)}")
        try:
            result = check()
            if result:
                return result
        except Exception as exc:  # noqa: BLE001 - anything means "not yet"
            last = exc
        time.sleep(1)
    raise SystemExit(f"{what}: not within {timeout:g}s (last: {last})\n{tail(log)}")


def tail(log: Path | None, lines: int = 40) -> str:
    if not log or not log.is_file():
        return ""
    return "--- " + str(log) + "\n" + "".join(log.read_text(errors="replace").splitlines(True)[-lines:])


def foreign_libraries(python: list[str], bundle: Path) -> list[str]:
    """Shared libraries the bundle's Python loads, for the node's heavy imports, from neither the bundle nor the
    operating system. Linux reads /proc/self/maps, macOS asks dyld, Windows asks psapi for the process's modules."""
    probe = r"""
import json, sys, ctypes
import torch, xgboost, onnxruntime, sklearn.ensemble, numpy, cryptography.hazmat.bindings._rust, node.main, directory.app
xgboost.XGBClassifier  # loads libxgboost and its OpenMP runtime
paths = set()
if sys.platform.startswith("linux"):
    for line in open("/proc/self/maps"):
        part = line.split()
        if len(part) >= 6 and ".so" in part[-1]:
            paths.add(part[-1])
elif sys.platform == "darwin":
    dyld = ctypes.CDLL(None)
    dyld._dyld_get_image_name.restype = ctypes.c_char_p
    for i in range(dyld._dyld_image_count()):
        paths.add(dyld._dyld_get_image_name(i).decode())
elif sys.platform == "win32":
    import os
    from ctypes import wintypes
    kernel, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.EnumProcessModulesEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.HMODULE), wintypes.DWORD,
                                           ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
    psapi.GetModuleFileNameExW.argtypes = [wintypes.HANDLE, wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    proc = kernel.GetCurrentProcess()
    modules = (wintypes.HMODULE * 4096)()
    needed = wintypes.DWORD()
    if not psapi.EnumProcessModulesEx(proc, modules, ctypes.sizeof(modules), ctypes.byref(needed), 3):
        raise SystemExit("EnumProcessModulesEx failed")
    for i in range(needed.value // ctypes.sizeof(wintypes.HMODULE)):
        buf = ctypes.create_unicode_buffer(1024)
        if psapi.GetModuleFileNameExW(proc, modules[i], buf, 1024):
            paths.add(os.path.realpath(buf.value))
print(json.dumps(sorted(paths)))
"""
    out = subprocess.run([*python, "-c", probe], capture_output=True, text=True, timeout=300)
    if out.returncode != 0:
        raise SystemExit(f"the bundle's libraries do not load:\n{out.stdout}\n{out.stderr}")
    loaded = json.loads(out.stdout.strip().splitlines()[-1])
    if os.name == "nt":
        return foreign_paths(loaded, os.path.realpath(bundle), windows=True,
                             windir=os.path.realpath(os.environ.get("SystemRoot", r"C:\Windows")),
                             defender=os.path.realpath(os.path.join(
                                 os.environ.get("ProgramData", r"C:\ProgramData"), "Microsoft", "Windows Defender",
                                 "Platform")))
    return foreign_paths(loaded, str(bundle))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    how = ap.add_mutually_exclusive_group(required=True)
    how.add_argument("--bundle", type=Path, help="an unpacked bundle folder (the one holding medchain-node)")
    how.add_argument("--source", action="store_true", help="this checkout's python -m node.native instead")
    ap.add_argument("--work", type=Path, help="where to put the hub and the kit (default: a temporary folder)")
    ap.add_argument("--timeout", type=float, default=CODE_TIMEOUT)
    args = ap.parse_args(argv)

    if args.bundle:
        bundle = args.bundle.resolve()
        windows = os.name == "nt"
        launcher = [str(bundle / ("medchain-node.cmd" if windows else "medchain-node"))]
        python = [str(bundle / "runtime" / ("python.exe" if windows else "bin/python3")), "-I"]
        app = bundle / "app"
        info = json.loads(subprocess.run([*launcher, "version", "--json"], capture_output=True, text=True,
                                         check=True).stdout)
        say(f"bundle {info['version']} for {info['target']}, Python {info['python_version']} at {info['python']}")
        if not Path(info["python"]).resolve().is_relative_to(bundle):
            raise SystemExit(f"the launcher runs a Python outside the bundle: {info['python']}")
        foreign = foreign_libraries(python, bundle)
        if foreign:
            raise SystemExit("the bundle loads libraries from outside itself (a hospital's computer will not have "
                             "them):\n  " + "\n  ".join(foreign))
        say("every library it loads is its own or the operating system's")
    else:
        bundle = None
        launcher = [sys.executable, "-m", "node.native"]
        python = [sys.executable]
        app = ROOT

    work = Path(args.work or tempfile.mkdtemp(prefix="medchain-smoke-")).resolve()
    work.mkdir(parents=True, exist_ok=True)
    hub_dir, kit = work / "hub", work / "kit"
    procs: list[subprocess.Popen] = []
    try:
        # -- the hub: keys from the bundle's scripts/pki.py, then its directory, taking join codes --------------
        hub_dir.mkdir(exist_ok=True)
        pki = hub_dir / "pki"
        subprocess.run([*python, str(app / "scripts" / "pki.py"), "--out", str(pki),
                        "--directory", "directory:127.0.0.1,localhost", "--service", "observer:127.0.0.1,localhost"],
                       check=True, cwd=work, stdout=subprocess.DEVNULL)
        dport = free_port()
        (hub_dir / "admin_token").write_text(ADMIN + "\n")
        (hub_dir / "node_control_key").write_text("smoke-node-control-key\n")
        cfg = hub_dir / "directory.yaml"
        cfg.write_text(f"""port: {dport}
host: 127.0.0.1
signing_key: {pki / 'directory' / 'signing.key'}
hospitals_file: {pki / 'directory' / 'hospitals.yaml'}
db_path: {hub_dir / 'directory.sqlite'}
tls: {{cert: {pki / 'directory' / 'tls.crt'}, key: {pki / 'directory' / 'tls.key'}, ca: {pki / 'ca.crt'}}}
admin_token_file: {hub_dir / 'admin_token'}
enrollment:
  ca_cert: {pki / 'ca.crt'}
  ca_key: {pki / 'ca.key'}
  observer_cert: {pki / 'observer' / 'tls.crt'}
  observer_port: {free_port()}
  demo_data: true
  slices_dir: {ROOT / 'data' / 'slices'}
  node_template: {ROOT / 'config' / 'hospital-a.yaml'}
""".replace("\\", "/"))
        hub_log = hub_dir / "directory.log"
        env = {**os.environ, "DIRECTORY_CONFIG": str(cfg)}
        with open(hub_log, "w") as out:
            procs.append(subprocess.Popen([*python, "-m", "directory"], env=env, cwd=app, stdout=out,
                                          stderr=subprocess.STDOUT))
        hub = f"https://127.0.0.1:{dport}"
        wait_for("the hub's /health", lambda: https(f"{hub}/health").get("service") == "directory", 60, procs[0],
                 hub_log)
        say(f"hub up at {hub}")
        code = https(f"{hub}/admin/join-codes", {"created_by": "smoke", "ttl_minutes": 30}, token=ADMIN,
                     ca=pki / "ca.crt")["code"]

        # -- the hospital: enroll with the code, start, /health, placed ----------------------------------------
        node_port = free_port()
        enroll_env = {**os.environ, "MEDCHAIN_JOIN_CODE": code, "MEDCHAIN_DISPLAY_NAME": "Smoke Test Hospital"}
        subprocess.run([*launcher, "enroll", "--kit", str(kit), "--hub", f"127.0.0.1:{dport}", "--advertise",
                        "127.0.0.1", "--port", str(node_port)], check=True, env=enroll_env)
        node_id = next(line.split("=", 1)[1] for line in (kit / ".env").read_text().splitlines()
                       if line.startswith("NODE_ID="))
        say(f"enrolled as {node_id}")
        log = kit / "logs" / "node.log"
        procs.append(subprocess.Popen([*launcher, "start", "--kit", str(kit), "--log", str(log)],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        health = wait_for("the node's /health", lambda: https(f"https://127.0.0.1:{node_port}/health"),
                          args.timeout, procs[-1], log)
        if health.get("node_id") != node_id:
            raise SystemExit(f"/health names {health.get('node_id')}, not {node_id}")
        if bundle is not None and health.get("image_version") != info["version"]:
            raise SystemExit(f"/health reports version {health.get('image_version')}, the bundle is {info['version']}")
        say(f"/health: {health}")
        wait_for("the hub to place the hospital",
                 lambda: subprocess.run([*launcher, "registered", "--kit", str(kit)], capture_output=True,
                                        timeout=30).returncode == 0, args.timeout, procs[-1], log)
        say("placed by the hub")
        if subprocess.run([*launcher, "running", "--kit", str(kit)], capture_output=True).returncode != 0:
            raise SystemExit("`medchain-node running` says it is not running")
        stop = subprocess.run([*launcher, "stop", "--kit", str(kit)], capture_output=True, text=True, timeout=60)
        if stop.returncode != 0:
            raise SystemExit(f"`medchain-node stop` failed: {stop.stdout}{stop.stderr}")
        procs[-1].wait(timeout=30)
        if subprocess.run([*launcher, "running", "--kit", str(kit)], capture_output=True).returncode == 0:
            raise SystemExit("still running after `medchain-node stop`")
        say("stopped; smoke test passed")
        return 0
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.wait(timeout=30)
        if not args.work:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
