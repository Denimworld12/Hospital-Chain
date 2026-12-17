"""`medchain-node`: run a hospital node from its kit folder without Docker (the native bundles, packaging/bundle/).

    medchain-node enroll  --kit DIR --hub HOST[:PORT] --advertise ADDR [--also NAME] [--port N]
    medchain-node start   --kit DIR [--log FILE]   # run the node in the foreground (a service manager runs this)
    medchain-node running --kit DIR                # exit 0 while the node of DIR runs, 1 when it does not
    medchain-node stop    --kit DIR                # stop it
    medchain-node registered --kit DIR             # has the hub placed it? (exit codes of node.registered)
    medchain-node health  --kit DIR                # its /health, on this computer
    medchain-node logs    --kit DIR [-n 20] [-f]   # its log (DIR/logs/node.log)
    medchain-node leave   --kit DIR                # leave the chain at the next round boundary
    medchain-node data    validate FILE [--mapping M] [--json]   # check a data export (node/data.py)
    medchain-node version [--json]

The bundle's launcher (`medchain-node`, `medchain-node.cmd` on Windows) runs this module with the bundle's
own Python in isolated mode (`-I`): nothing from a Python on the computer, nor any PYTHON* variable, is used.

A kit folder is the same one `python -m node.enroll` writes for Docker (`.env`, `pki/`, `data/`, `config/`):
where deploy/node.yml mounts its folders at /pki, /data and /config in the container, this points the node at
them in place (as `make node-native` does), so the same kit runs either way. `start` holds a lock on
DIR/node.lock while the node runs, which is how `running` and a second `start` tell whether it runs, and
writes its process id to DIR/node.pid for `stop`.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parents[1]  # the bundle's app/ (or a repository checkout)
BUNDLE_INFO = APP / "BUNDLE.json"  # written by packaging/bundle/build_bundle.py; absent in a checkout
LOG_LIMIT = 10 * 1024 * 1024  # node.log is moved to node.log.1 at start once it is larger than this
NOT_RUNNING = 1

# the container paths deploy/node.yml mounts the kit's folders at
CONTAINER_DIRS = {"/pki": "pki", "/data": "data", "/config": "config"}


def bundle_info() -> dict:
    try:
        return json.loads(BUNDLE_INFO.read_text())
    except (OSError, ValueError):
        return {}


def bundle_version() -> str | None:
    return bundle_info().get("version")


def read_env_file(path: Path) -> dict[str, str]:
    """A kit's .env as Docker Compose reads it: KEY=VALUE lines, # comments, optional surrounding quotes."""
    out: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip().removeprefix("export ").strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        out[key] = value
    return out


def host_path(kit: Path, value: str) -> str:
    """A value naming a container path (/pki/..., /data, /config/...) as the kit's own folder on this computer."""
    for mount, folder in CONTAINER_DIRS.items():
        if value == mount or value.startswith(mount + "/"):
            return str(kit / folder / value[len(mount):].lstrip("/"))
    if value.startswith("file:/"):
        return "file:" + host_path(kit, value[len("file:"):])
    return value


def kit_environment(kit: Path) -> dict[str, str]:
    """The node's settings for a kit run natively: its .env, with the kit's own folders where deploy/node.yml
    names the container's (these win over .env, as the compose file's `environment:` does)."""
    kit = kit.resolve()
    env_file = kit / ".env"
    if not env_file.is_file():
        raise SystemExit(f"no {env_file}: this folder is not an enrolled hospital (run the installer, or "
                         "`medchain-node enroll`)")
    env = {k: host_path(kit, v) for k, v in read_env_file(env_file).items()}
    node_id = env.get("NODE_ID")
    if not node_id:
        raise SystemExit(f"{env_file} names no NODE_ID")
    pki = kit / "pki"
    env.update({
        "NODE_CONFIG": str(kit / "config" / "node.yaml"),
        "DATA_PATH": str(kit / "data"),
        "TLS_CERT": str(pki / node_id / "tls.crt"),
        "TLS_KEY": str(pki / node_id / "tls.key"),
        "TLS_CA": str(pki / "ca.crt"),
        "SIGNING_KEY": str(pki / node_id / "signing.key"),
        "DIRECTORY_CREDENTIAL_FILE": str(pki / node_id / "credential"),
        "DIRECTORY_PUBLIC_KEY": f"file:{pki / 'directory' / 'signing.pub'}",
        "DIRECTORY_TLS_PIN": f"file:{pki / 'directory' / 'tls.crt'}",
        "OBSERVER_TOKEN_FILE": str(pki / "observer" / "token"),
        "OBSERVER_TLS_PIN": f"file:{pki / 'observer' / 'tls.crt'}",
    })
    # /health reports the program that really runs: this bundle's release, not the one the kit was enrolled with
    if bundle_version():
        env["IMAGE_VERSION"] = bundle_version()
    return env


def use_kit(kit: Path) -> None:
    os.environ.update(kit_environment(kit))


# -- is it running? (a lock the running node holds) ------------------------------------------------


def _lock(handle) -> bool:
    """Take the lock on an open file without waiting; False when another process holds it."""
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def is_running(kit: Path) -> bool:
    lock = kit / "node.lock"
    if not lock.exists():
        return False
    with open(lock, "a+b") as handle:
        if _lock(handle):
            return False  # nobody holds it (closing the file lets it go again)
    return True


def _pid(kit: Path) -> int | None:
    try:
        return int((kit / "node.pid").read_text().strip())
    except (OSError, ValueError):
        return None


# -- commands ------------------------------------------------------------------------------------


def _open_log(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.stat().st_size > LOG_LIMIT:
            os.replace(path, path.with_name(path.name + ".1"))
    except OSError:
        pass
    return open(path, "a", buffering=1, encoding="utf-8", errors="replace")


def cmd_start(args) -> int:
    kit = args.kit.resolve()
    use_kit(kit)
    handle = open(kit / "node.lock", "a+b")  # held (and locked) for as long as this process lives
    if not _lock(handle):
        print(f"the hospital in {kit} is already running (process {_pid(kit)})", file=sys.stderr)
        return 1
    if args.log:
        # everything the node and uvicorn say, and any traceback, goes to the log: a service manager (or pythonw on
        # Windows, which has no console at all) has nowhere else to put it
        log = _open_log(args.log.resolve())
        sys.stdout = sys.stderr = log
    (kit / "node.pid").write_text(f"{os.getpid()}\n")
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} medchain-node {bundle_version() or 'dev'} starting hospital "
          f"{os.environ['NODE_ID']} from {kit}", flush=True)
    from .__main__ import main as run_node

    try:
        run_node()
    finally:
        try:
            if _pid(kit) == os.getpid():
                (kit / "node.pid").unlink()
        except OSError:
            pass
    return 0


def cmd_running(args) -> int:
    kit = args.kit.resolve()
    if is_running(kit):
        print(f"running (process {_pid(kit)})")
        return 0
    print("not running")
    return NOT_RUNNING


def cmd_stop(args) -> int:
    kit = args.kit.resolve()
    pid = _pid(kit)
    if not is_running(kit) or pid is None:
        print("not running")
        return 0
    # as `docker stop` does: ask (SIGTERM: uvicorn shuts down cleanly; on Windows this already ends the process),
    # then, if it is still busy after the grace period (an unreachable observer keeps its writer retrying), end it
    os.kill(pid, signal.SIGTERM)
    if _wait_stopped(kit, args.wait):
        print(f"stopped (process {pid})")
        return 0
    os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    if _wait_stopped(kit, 10):
        print(f"stopped (process {pid}, ended after {args.wait:g}s)")
        return 0
    print(f"process {pid} did not stop", file=sys.stderr)
    return 1


def _wait_stopped(kit: Path, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not is_running(kit):
            return True
        time.sleep(0.2)
    return not is_running(kit)


def _local(path: str, timeout: float = 3) -> dict:
    from .config import load_config

    cfg = load_config()
    ctx = ssl._create_unverified_context()  # this computer's own node, at 127.0.0.1: nothing to pin
    with urllib.request.urlopen(f"{cfg.scheme}://127.0.0.1:{cfg.port}{path}", timeout=timeout, context=ctx) as r:
        return json.load(r)


def cmd_health(args) -> int:
    use_kit(args.kit)
    try:
        print(json.dumps(_local("/health")))
        return 0
    except (OSError, urllib.error.URLError, ValueError) as exc:
        print(f"the node is not answering ({exc})", file=sys.stderr)
        return 1


def cmd_registered(args) -> int:
    use_kit(args.kit)
    from . import registered

    return registered.main()


def cmd_leave(args) -> int:
    use_kit(args.kit)
    from . import leave

    return leave.main(["--rejoin"] if args.rejoin else [])


def cmd_logs(args) -> int:
    path = args.kit.resolve() / "logs" / "node.log"
    if not path.is_file():
        print(f"no log yet ({path})", file=sys.stderr)
        return 1
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f.readlines()[-args.lines:]:
            print(line, end="")
        while args.follow:
            line = f.readline()
            if line:
                print(line, end="", flush=True)
            else:
                time.sleep(0.5)
    return 0


def cmd_enroll(args, rest: list[str]) -> int:
    from . import enroll

    version = bundle_version()
    return enroll.main([*rest, "--out", str(args.kit), "--runtime", "native",
                        *(["--image-version", version] if version else [])])


def cmd_data(args, rest: list[str]) -> int:
    from . import data

    return data.main(rest)


def cmd_version(args) -> int:
    info = {"version": bundle_version() or "dev", "target": bundle_info().get("target"),
            "python": sys.executable, "python_version": sys.version.split()[0]}
    print(json.dumps(info) if args.json else f"medchain-node {info['version']} ({info['target'] or 'source'}, "
                                             f"Python {info['python_version']})")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="medchain-node", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    kit_help = "this hospital's folder (the installer's MedChain folder)"

    def with_kit(name: str, help: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help)
        p.add_argument("--kit", type=Path, required=True, help=kit_help)
        return p

    p = with_kit("start", "run the node in the foreground")
    p.add_argument("--log", type=Path, help="append everything it says to this file instead of the terminal")
    with_kit("running", "exit 0 while the node runs")
    p = with_kit("stop", "stop the running node")
    p.add_argument("--wait", type=float, default=10, help="seconds it gets to stop by itself before it is ended")
    with_kit("registered", "has the hub placed this hospital?")
    with_kit("health", "the node's /health")
    p = with_kit("leave", "leave the chain at the next round boundary")
    p.add_argument("--rejoin", action="store_true", help="come back after a leave: the next start registers again")
    p = with_kit("logs", "print the node's log")
    p.add_argument("-n", "--lines", type=int, default=50)
    p.add_argument("-f", "--follow", action="store_true")
    with_kit("enroll", "enroll with a join code (the arguments of python -m node.enroll, without --out)")
    sub.add_parser("data", help="check a data export (python -m node.data)", add_help=False)
    p = sub.add_parser("version", help="this bundle's version")
    p.add_argument("--json", action="store_true")

    args, rest = ap.parse_known_args(argv)
    if args.cmd == "enroll":
        return cmd_enroll(args, rest)
    if args.cmd == "data":
        return cmd_data(args, rest)
    if rest:
        ap.error(f"unrecognized arguments: {' '.join(rest)}")
    return {"start": cmd_start, "running": cmd_running, "stop": cmd_stop, "registered": cmd_registered,
            "health": cmd_health, "leave": cmd_leave, "logs": cmd_logs, "version": cmd_version}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
