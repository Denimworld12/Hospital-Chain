"""node/native.py: the native bundle's `medchain-node`, which runs a hospital from its kit folder without Docker.

The end-to-end test runs packaging/bundle/smoke_bundle.py from this checkout (`--source`): a real directory taking
join codes, `medchain-node enroll`, `start`, /health, placement by the hub, `running` and `stop`, the same steps CI
runs on every bundle (.github/workflows/bundles.yml).
"""

import subprocess
import sys
import time

import pytest

from chain_harness import ROOT
from node import enroll, native


def make_kit(tmp_path, env: str) -> None:
    (tmp_path / ".env").write_text(env)


def test_a_kit_runs_natively_with_its_own_folders_where_docker_mounts_them(tmp_path):
    make_kit(tmp_path, "# a comment\nNODE_ID=st-marys-3f9a\nNODE_PORT=8000\nADVERTISE_ADDR=100.101.1.7:8000\n"
                       'MEDCHAIN_HOST_OS="macOS 15.1"\nSHARED_SECRET_FILE=/pki/shared_secret\n'
                       "DIRECTORY_PUBLIC_KEY=file:/pki/directory/signing.pub\nIMAGE_VERSION=v1.1.0\n")
    env = native.kit_environment(tmp_path)
    kit = tmp_path.resolve()
    assert env["NODE_ID"] == "st-marys-3f9a" and env["ADVERTISE_ADDR"] == "100.101.1.7:8000"
    assert env["MEDCHAIN_HOST_OS"] == "macOS 15.1", "quotes are taken off, as Docker Compose does"
    assert env["NODE_CONFIG"] == str(kit / "config" / "node.yaml")
    assert env["DATA_PATH"] == str(kit / "data")
    assert env["TLS_CERT"] == str(kit / "pki" / "st-marys-3f9a" / "tls.crt")
    assert env["DIRECTORY_CREDENTIAL_FILE"] == str(kit / "pki" / "st-marys-3f9a" / "credential")
    assert env["DIRECTORY_TLS_PIN"] == f"file:{kit / 'pki' / 'directory' / 'tls.crt'}"
    assert env["SHARED_SECRET_FILE"] == str(kit / "pki" / "shared_secret"), "a container path in .env is mapped"
    assert env["DIRECTORY_PUBLIC_KEY"] == f"file:{kit / 'pki' / 'directory' / 'signing.pub'}"


@pytest.mark.parametrize("value, expect", [
    ("/pki/x/tls.crt", "pki/x/tls.crt"), ("/data", "data"), ("/data/checkpoints", "data/checkpoints"),
    ("/config/node.yaml", "config/node.yaml"), ("file:/pki/observer/tls.crt", "file:{kit}/pki/observer/tls.crt"),
    ("/database/x", None), ("100.101.1.7:8000", None), ("https://100.101.1.99:8100", None),
])
def test_only_container_paths_become_kit_paths(tmp_path, value, expect):
    got = native.host_path(tmp_path, value)
    if expect is None:
        assert got == value
    elif expect.startswith("file:"):
        assert got == expect.format(kit=tmp_path)
    else:
        assert got == str(tmp_path / expect)


def test_a_folder_that_is_not_a_kit_is_refused_in_words(tmp_path):
    with pytest.raises(SystemExit, match="not an enrolled hospital"):
        native.kit_environment(tmp_path)
    make_kit(tmp_path, "NODE_PORT=8000\n")
    with pytest.raises(SystemExit, match="names no NODE_ID"):
        native.kit_environment(tmp_path)


def test_the_bundle_reports_its_own_version_to_health(tmp_path, monkeypatch):
    info = tmp_path / "BUNDLE.json"
    info.write_text('{"version": "v1.2.0", "target": "linux-x64"}')
    monkeypatch.setattr(native, "BUNDLE_INFO", info)
    make_kit(tmp_path, "NODE_ID=a\nIMAGE_VERSION=v1.1.0\n")
    assert native.kit_environment(tmp_path)["IMAGE_VERSION"] == "v1.2.0", "the program that runs, not the kit's"


HOLD = """
import sys, time
sys.path.insert(0, {root!r})
from node import native
handle = open({lock!r}, "a+b")
assert native._lock(handle)
print("locked", flush=True)
time.sleep(60)
"""


def test_running_is_the_lock_the_node_holds_not_a_pid_that_may_be_stale(tmp_path):
    assert not native.is_running(tmp_path), "no lock file: not running"
    (tmp_path / "node.pid").write_text("1\n")  # a pid that exists (init), from a node long gone
    (tmp_path / "node.lock").write_text("")
    assert not native.is_running(tmp_path)
    holder = subprocess.Popen([sys.executable, "-c", HOLD.format(root=str(ROOT), lock=str(tmp_path / "node.lock"))],
                              stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "locked"
        assert native.is_running(tmp_path)
        assert native.main(["running", "--kit", str(tmp_path)]) == 0
    finally:
        holder.kill()
        holder.wait()
    deadline = time.monotonic() + 5
    while native.is_running(tmp_path) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert native.main(["running", "--kit", str(tmp_path)]) == native.NOT_RUNNING


def test_stop_ends_a_node_that_does_not_stop_by_itself(tmp_path):
    """As `docker stop`: SIGTERM, then after the grace period the process is ended (an unreachable observer keeps a
    real node's writer busy)."""
    stubborn = HOLD.replace('print("locked"', 'import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint("locked"')
    holder = subprocess.Popen([sys.executable, "-c", stubborn.format(root=str(ROOT), lock=str(tmp_path / "node.lock"))],
                              stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "locked"
        (tmp_path / "node.pid").write_text(f"{holder.pid}\n")
        assert native.main(["stop", "--kit", str(tmp_path), "--wait", "0.5"]) == 0
        holder.wait(timeout=10)
    finally:
        holder.kill()
    assert not native.is_running(tmp_path)


def test_a_native_kit_readme_shows_the_bundles_commands_not_dockers(tmp_path, monkeypatch):
    keys = enroll.Keys.generate()
    answer = {"node_id": "st-marys-3f9a", "display_name": "St Mary's", "certificate": "CERT", "ca_certificate": "CA",
              "directory": {"signing_public_key": "PUB", "tls_certificate": "DIR"},
              "observer": {"tls_certificate": "OBS", "token": "TOKEN", "port": 8200}, "engine": {"engine": "qgadmm"}}
    monkeypatch.setenv("MEDCHAIN_LAUNCHER", "/Users/x/MedChain/program/v1.2.0/medchain-node/medchain-node")
    enroll.write_kit(tmp_path / "native", answer, keys, "NODE_ID=st-marys-3f9a\n", runtime="native")
    text = (tmp_path / "native" / "README.md").read_text()
    assert "/Users/x/MedChain/program/v1.2.0/medchain-node/medchain-node leave --kit ." in text
    assert "medchain-node/medchain-node data validate data/st-marys-3f9a.csv" in text
    assert "docker" not in text.lower()
    enroll.write_kit(tmp_path / "docker", answer, keys, "NODE_ID=st-marys-3f9a\n")
    text = (tmp_path / "docker" / "README.md").read_text()
    assert "docker compose --project-directory . -f deploy/node.yml exec node python -m node.leave" in text
    assert (tmp_path / "native" / "deploy" / "node.yml").is_file(), "the same kit layout either way"


def test_data_and_enroll_pass_their_arguments_through(tmp_path, monkeypatch, capsys):
    assert native.main(["data", "schema"]) == 0
    assert "schema " in capsys.readouterr().out
    seen = {}
    monkeypatch.setattr(enroll, "main", lambda argv: seen.setdefault("argv", argv) and 0)
    native.main(["enroll", "--kit", str(tmp_path), "--hub", "100.101.1.99", "--advertise", "100.101.1.7"])
    argv = seen["argv"]
    assert argv[:4] == ["--hub", "100.101.1.99", "--advertise", "100.101.1.7"]
    assert argv[argv.index("--out") + 1] == str(tmp_path) and argv[argv.index("--runtime") + 1] == "native"


def test_the_whole_native_path_enroll_start_health_placed_stop():
    """packaging/bundle/smoke_bundle.py from source: what CI runs against each built bundle."""
    r = subprocess.run([sys.executable, str(ROOT / "packaging" / "bundle" / "smoke_bundle.py"), "--source"],
                       capture_output=True, text=True, timeout=300, cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "smoke test passed" in r.stdout
