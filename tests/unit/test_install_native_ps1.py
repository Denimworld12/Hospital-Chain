"""deploy/install/install-native.ps1, run for real by PowerShell against a stand-in bundle (fake_bundle.py), with
tailscale stubbed on PATH and the hub a stub serving /health over HTTPS (stub_hub.py).

PowerShell 7 (pwsh) by default; MEDCHAIN_TEST_POWERSHELL picks another, such as `powershell` for Windows PowerShell
5.1 in CI. The bundle is given as a downloaded .zip with SHA256SUMS beside it (MEDCHAIN_BUNDLE), so nothing is
downloaded. MEDCHAIN_SERVICE=none keeps it out of the real Startup folder, except in the one test that checks the
shortcut on Windows.
"""

import os
import subprocess
import sys

import fake_bundle
import pytest
import test_install_ps1 as ps1

pytestmark = ps1.pytestmark

INSTALLER = ps1.ROOT / "deploy" / "install" / "install-native.ps1"
CODE = ps1.CODE
UNATTENDED = {"MEDCHAIN_DISPLAY_NAME": "St Mary's", "MEDCHAIN_JOIN_CODE": CODE}

hub = ps1.hub
stub_hub = ps1.stub_hub


def run_installer(tmp_path, hub, *, how=("-File", str(INSTALLER)), bundle="zip", tamper=False, **env):
    extra = {"MEDCHAIN_SERVICE": "none", "MEDCHAIN_VERSION": fake_bundle.VERSION,
             "MEDCHAIN_RELEASES": "https://releases.invalid", "PROCESSOR_ARCHITECTURE": "AMD64"}
    if bundle == "zip":
        extra["MEDCHAIN_BUNDLE"] = str(fake_bundle.archive(tmp_path / "downloads", "windows-x64", bash=ps1.BASH
                                                           if sys.platform == "win32" else None, tamper=tamper))
    full = ps1.stub_env(tmp_path, hub, {**extra, **env})
    full.pop("PROCESSOR_ARCHITEW6432", None)
    r = subprocess.run([ps1.POWERSHELL, "-NoProfile", "-NonInteractive", *how], env=full, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=120)
    return r, fake_bundle.calls(tmp_path / "calls.log")


def verbs(argvs):
    return [a[0] for a in argvs]


def kit(tmp_path):
    return str(tmp_path / "MedChain")


def wait_for_start(tmp_path, timeout=10.0):
    """Start-Process does not wait: the stand-in records its `start` a moment later."""
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        argvs = fake_bundle.calls(tmp_path / "calls.log")
        if "start" in verbs(argvs):
            return argvs
        time.sleep(0.2)
    return fake_bundle.calls(tmp_path / "calls.log")


def test_an_unattended_install_unpacks_enrolls_and_starts_it(tmp_path, hub):
    r, argvs = run_installer(tmp_path, hub, **UNATTENDED)
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert "The download matches the release's checksum" in out
    program = tmp_path / "MedChain" / "p" / fake_bundle.VERSION / "medchain-node"
    assert (program / "app" / "BUNDLE.json").is_file()
    enroll = next(a for a in argvs if a[0] == "enroll")
    assert enroll[enroll.index("--kit") + 1] == kit(tmp_path)
    assert enroll[enroll.index("--advertise") + 1] == "100.101.1.7"
    assert enroll[enroll.index("--also") + 1] == "friend-laptop.tail1234.ts.net"
    assert CODE not in " ".join(" ".join(a) for a in argvs) and CODE not in out
    assert f"code:{CODE}" in (tmp_path / "calls.log.env").read_text()
    assert "Done. This laptop is running hospital st-marys-3f9a" in out
    assert any(a[:3] == ["start", "--kit", kit(tmp_path)] for a in wait_for_start(tmp_path)), "it was started"
    for command in ("Watch it:", "Leave:", "Stop:"):
        assert command in out
    assert "Docker" not in out


def test_a_download_that_does_not_match_the_checksum_is_never_run(tmp_path, hub):
    r, argvs = run_installer(tmp_path, hub, tamper=True, **UNATTENDED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "does not match the release's checksum" in r.stdout + r.stderr
    assert argvs == []
    assert not (tmp_path / "MedChain").exists(), "nothing is left behind"


def test_a_release_without_a_program_says_so(tmp_path, hub):
    r, argvs = run_installer(tmp_path, hub, bundle=None, **UNATTENDED)
    assert r.returncode == 1, r.stdout + r.stderr
    out = r.stdout + r.stderr
    assert "Could not download the MedChain program" in out and "Docker installer (install.ps1)" in out
    assert argvs == []


@pytest.mark.parametrize("env, says", [
    ({"MEDCHAIN_DISPLAY_NAME": "St Mary's"}, "No join code given"),
    ({"MEDCHAIN_DISPLAY_NAME": "St Mary's", "MEDCHAIN_JOIN_CODE": "ABCD-EFGH"}, "That is not a join code"),
    ({"MEDCHAIN_DISPLAY_NAME": "S", "MEDCHAIN_JOIN_CODE": CODE}, "2 to 60 characters"),
])
def test_a_bad_name_or_code_fails_before_the_program_is_unpacked(tmp_path, hub, env, says):
    r, argvs = run_installer(tmp_path, hub, **env)
    assert r.returncode == 1 and says in r.stdout + r.stderr, r.stdout + r.stderr
    assert argvs == [] and not (tmp_path / "MedChain").exists()


def test_an_arm_laptop_is_told_to_use_the_docker_installer(tmp_path, hub):
    r, argvs = run_installer(tmp_path, hub, PROCESSOR_ARCHITECTURE="ARM64", **UNATTENDED)
    assert r.returncode == 1 and "install.ps1" in r.stdout + r.stderr
    assert argvs == []


NOT_YET = "not registered yet (directory unreachable: [Errno 111] Connection refused)"


def test_a_hospital_the_hub_never_placed_exits_started_not_connected(tmp_path, hub):
    r, argvs = run_installer(tmp_path, hub, REGISTER_EXIT="1", REGISTER_LINE=NOT_YET, **UNATTENDED)
    out = r.stdout + r.stderr
    assert r.returncode == 2, out
    assert "Started, but not connected yet: the hub has not placed hospital st-marys-3f9a" in out
    assert f"The hospital says: {NOT_YET}" in out and "Done" not in out


def test_a_hospital_whose_program_stopped_fails_with_its_last_log_lines(tmp_path, hub):
    r, argvs = run_installer(tmp_path, hub, REGISTER_EXIT="1", NODE_RUNNING="0", **UNATTENDED)
    out = r.stdout + r.stderr
    assert r.returncode == 1, out
    assert "its program is not running" in out and "config error: NODE_PORT is not a number" in out


def test_a_refused_laptop_is_stopped(tmp_path, hub):
    r, argvs = run_installer(tmp_path, hub, REGISTER_EXIT="3",
                             REGISTER_LINE="the hub refuses this hospital: removed by the organiser", **UNATTENDED)
    out = r.stdout + r.stderr
    assert r.returncode == 1 and "the hub refuses its keys (removed by the organiser)" in out
    assert "has been stopped" in out
    assert verbs(argvs)[-1] == "stop" or "stop" in verbs(argvs)


def test_a_rerun_keeps_the_keys_and_the_program(tmp_path, hub):
    r, _ = run_installer(tmp_path, hub, **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    r, argvs = run_installer(tmp_path, hub, bundle=None, MEDCHAIN_PORT="18023")
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert "already enrolled (st-marys-3f9a)" in out and "is already on this laptop" in out
    env = dict(line.split("=", 1) for line in (tmp_path / "MedChain" / ".env").read_text().splitlines())
    assert (env["NODE_PORT"], env["ADVERTISE_ADDR"]) == ("18023", "100.101.1.7:18023")
    assert verbs(argvs).count("enroll") == 1, "no new enrollment"


def test_started_not_connected_in_an_open_window_sets_lastexitcode_2(tmp_path, hub):
    env = {"MEDCHAIN_SERVICE": "none", "MEDCHAIN_VERSION": fake_bundle.VERSION, "PROCESSOR_ARCHITECTURE": "AMD64",
           "MEDCHAIN_BUNDLE": str(fake_bundle.archive(tmp_path / "downloads", "windows-x64",
                                                      bash=ps1.BASH if sys.platform == "win32" else None)),
           "REGISTER_EXIT": "1", **UNATTENDED}
    r = subprocess.run([ps1.POWERSHELL, "-NoProfile", "-NoExit", "-Command",
                        f"Get-Content -Raw '{INSTALLER}' | Invoke-Expression; Write-Host \"still open, LASTEXITCODE=$LASTEXITCODE\""],
                       env=ps1.stub_env(tmp_path, hub, env), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       timeout=120)
    assert "still open, LASTEXITCODE=2" in r.stdout, r.stdout + r.stderr


@pytest.mark.skipif(sys.platform != "win32", reason="the Startup folder and its shortcut are Windows only")
def test_on_windows_it_starts_again_at_sign_in_from_the_startup_folder(tmp_path, hub):
    startup = subprocess.run([ps1.POWERSHELL, "-NoProfile", "-Command", "[Environment]::GetFolderPath('Startup')"],
                             capture_output=True, text=True).stdout.strip()
    link = os.path.join(startup, "MedChain hospital.lnk")
    try:
        r, _ = run_installer(tmp_path, hub, MEDCHAIN_SERVICE="auto", **UNATTENDED)
        assert r.returncode == 0, r.stdout + r.stderr
        assert os.path.isfile(link) and "starts by itself when you sign in" in r.stdout
    finally:
        if os.path.exists(link):
            os.remove(link)


def installed_release(tmp_path, name="v0.0.1"):
    return fake_bundle.write_tree(tmp_path / "MedChain" / "p" / name, bash=ps1.BASH if sys.platform == "win32" else None,
                                  windows=True)


def test_a_new_program_that_does_not_run_leaves_the_previous_one_in_place(tmp_path, hub):
    old = installed_release(tmp_path)
    r, argvs = run_installer(tmp_path, hub, VERSION_EXIT="1", **UNATTENDED)
    out = r.stdout + r.stderr
    assert r.returncode == 1, out
    assert "does not run on this laptop" in out and "previous program is still in place" in out
    assert (old / "medchain-node.cmd").is_file()
    assert "enroll" not in verbs(argvs) and not (tmp_path / "MedChain" / "p" / fake_bundle.VERSION).exists()


def test_a_new_program_that_stops_puts_the_hospital_back_on_the_previous_one(tmp_path, hub):
    old = installed_release(tmp_path)
    r, argvs = run_installer(tmp_path, hub, REGISTER_EXIT="1", NODE_RUNNING="0", **UNATTENDED)
    out = r.stdout + r.stderr
    assert r.returncode == 1, out
    assert "back on its previous program (v0.0.1)" in out
    assert (old / "medchain-node.cmd").is_file(), "the previous program is kept"
    assert not (tmp_path / "MedChain" / "p" / fake_bundle.VERSION).exists(), "the failed one is removed"
    assert len(wait_for_starts(tmp_path, 2)) == 2, "it was started again, on the previous program"


def test_a_new_program_that_runs_replaces_the_previous_one_only_after_it_is_running(tmp_path, hub):
    old = installed_release(tmp_path)
    r, _ = run_installer(tmp_path, hub, **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not old.parent.exists()


def test_a_hospital_left_running_in_docker_is_stopped_before_the_native_one_starts(tmp_path, hub):
    kit = tmp_path / "MedChain"
    (kit / "deploy").mkdir(parents=True)
    (kit / "deploy" / "node.yml").write_text("services: {}\n")
    r, argvs = run_installer(tmp_path, hub, **UNATTENDED)
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert "runs the hospital in Docker: stopping that one" in out
    assert any(a[:1] == ["compose"] and "down" in a for a in argvs)


def test_a_docker_kit_with_docker_not_running_gets_a_hint_to_stop_it_later(tmp_path, hub):
    kit = tmp_path / "MedChain"
    (kit / "deploy").mkdir(parents=True)
    (kit / "deploy" / "node.yml").write_text("services: {}\n")
    r, _ = run_installer(tmp_path, hub, DOCKER_DOWN="1", **UNATTENDED)
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert "Docker is not running" in out and " down" in out


def test_an_http_release_address_is_refused(tmp_path, hub):
    r, argvs = run_installer(tmp_path, hub, bundle=None, MEDCHAIN_RELEASES="http://releases.invalid", **UNATTENDED)
    assert r.returncode == 1 and "only over https" in r.stdout + r.stderr, r.stdout + r.stderr
    assert argvs == []


def long_paths_enabled():
    if sys.platform != "win32":
        return False
    out = subprocess.run(["reg", "query", r"HKLM\SYSTEM\CurrentControlSet\Control\FileSystem", "/v",
                          "LongPathsEnabled"], capture_output=True, text=True).stdout
    return out.split()[-1:] == ["0x1"]


@pytest.mark.skipif(sys.platform != "win32", reason="the MAX_PATH refusal applies on Windows only")
def test_a_folder_too_long_for_windows_paths_is_refused_before_anything_is_unpacked(tmp_path, hub):
    if long_paths_enabled():
        # CI's Windows job turns long paths off and sets this, so the refusal is proven there, not skipped
        if os.environ.get("MEDCHAIN_TEST_REQUIRE_SHORT_PATHS"):
            pytest.fail("Windows long paths are on here: this test cannot prove the refusal (turn LongPathsEnabled off)")
        pytest.skip("Windows long paths are on here, so no folder is too long")
    long_dir = tmp_path / ("a" * 60) / ("b" * 60)
    # the folder alone fits, but the program's longest file under it would not: only the refusal stops the unpack
    assert len(str(long_dir)) < 259
    r, argvs = run_installer(tmp_path, hub, MEDCHAIN_DIR=str(long_dir), **UNATTENDED)
    out = r.stdout + r.stderr
    assert r.returncode == 1 and "too long a folder" in out and "shorter folder" in out, out
    assert argvs == [] and not list((long_dir / "p").glob("*")), "nothing is unpacked"


def wait_for_starts(tmp_path, count, timeout=10.0):
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        starts = [a for a in fake_bundle.calls(tmp_path / "calls.log") if a[0] == "start"]
        if len(starts) >= count:
            return starts
        time.sleep(0.2)
    return [a for a in fake_bundle.calls(tmp_path / "calls.log") if a[0] == "start"]


def test_a_rerun_whose_env_has_no_port_falls_back_to_8000(tmp_path, hub):
    kit = tmp_path / "MedChain"
    (kit / "pki" / "st-marys-3f9a").mkdir(parents=True)
    (kit / "pki" / "st-marys-3f9a" / "tls.crt").write_text("cert")
    (kit / ".env").write_text("NODE_ID=st-marys-3f9a\n")
    r, _ = run_installer(tmp_path, hub)
    assert r.returncode == 0, r.stdout + r.stderr
    env = dict(line.split("=", 1) for line in (kit / ".env").read_text().splitlines())
    assert env["NODE_PORT"] == "8000" and env["ADVERTISE_ADDR"].endswith(":8000")
