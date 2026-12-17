"""deploy/install/install-native.sh, run for real against a stand-in bundle (fake_bundle.py), with tailscale, curl,
uname and the service managers (systemctl, launchctl) stubbed on PATH.

By default the stubs make this computer a Linux x64 with systemd; FAKE_OS=Darwin and FAKE_ARCH=arm64 make it a Mac.
"""

import os
import shutil
import subprocess
import textwrap

import fake_bundle
import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

INSTALLER = ROOT / "deploy/install/install-native.sh"
CODE = "ABCD-EFGH-JKMN-PQRS-TVWX"
UNATTENDED = {"MEDCHAIN_DISPLAY_NAME": "St Mary's", "MEDCHAIN_JOIN_CODE": CODE}

STUBS = {
    "tailscale": """\
        case "$1" in
          ip) echo 100.101.1.7 ;;
          status) echo '{"Self": {"DNSName": "friend-laptop.tail1234.ts.net."}}' ;;
        esac""",
    # the hub's /health, or a release file from FAKE_RELEASE (curl ... -o OUT URL)
    "curl": """\
        out=""; url=""; prev=""
        for a in "$@"; do
          [ "$prev" = -o ] && out=$a
          case "$a" in http*) url=$a ;; esac
          prev=$a
        done
        echo "curl $*" >>"$STUB_LOG.curl"
        case "$url" in
          */health) if [ -n "${HUB_HEALTH:-}" ]; then echo "$HUB_HEALTH"; else echo '{"service": "directory"}'; fi; exit 0 ;;
        esac
        file="$FAKE_RELEASE/${url#https://releases.invalid/}"
        [ -f "$file" ] || exit 22
        cp "$file" "$out\"""",
    "df": """printf 'Filesystem 1024-blocks Used Available Capacity Mounted\\n/dev/x 1 1 99999999 1%% /\\n'""",
    "uname": """\
        case "${1:-}" in
          -s|"") echo "${FAKE_OS:-Linux}" ;;
          -m) echo "${FAKE_ARCH:-x86_64}" ;;
          -r) echo 6.1.0-test ;;
        esac""",
    "getconf": """echo "glibc ${FAKE_GLIBC:-2.35}\"""",
    "sw_vers": """\
        case "$1" in
          -productVersion) echo "${FAKE_MACOS:-15.1}" ;;
          -productName) echo macOS ;;
        esac""",
    "sysctl": """\
        case "$*" in
          *proc_translated*) echo 0 ;;
          *kern.boottime*) echo '{ sec = 1712345678, usec = 0 } Thu Jan  1 00:00:00 2026' ;;
        esac""",
    # a service manager starting the node writes its first log line, as `medchain-node start` does (NODE_STARTS:
    # how many times it has started by the end, as a service manager restarting a crashing one would)
    "systemctl": """\
        echo "systemctl $*" >>"$STUB_LOG.services"
        case "$*" in
          *restart*) for _ in $(seq 1 "${NODE_STARTS:-1}"); do echo "x medchain-node starting hospital" >>"$MEDCHAIN_DIR/logs/node.log"; done ;;
        esac
        exit "${SYSTEMCTL_EXIT:-0}\"""",
    "launchctl": """\
        echo "launchctl $*" >>"$STUB_LOG.services"
        case "$1" in
          bootstrap) for _ in $(seq 1 "${NODE_STARTS:-1}"); do echo "x medchain-node starting hospital" >>"$MEDCHAIN_DIR/logs/node.log"; done ;;
        esac
        exit 0""",
    "sleep": "exit 0",
    # a node the Docker installer left running for this kit: `compose ps -q` names its container until `down`
    "docker": """\
        echo "docker $*" >>"$STUB_LOG.docker"
        case "$*" in
          info) [ "${DOCKER_DOWN:-0}" = 1 ] && exit 1; exit 0 ;;
          *"ps -q"*) [ "${DOCKER_RUNNING:-0}" = 1 ] && echo abc123; exit 0 ;;
        esac
        exit 0""",
}


def run_installer(tmp_path, piped=False, bundle="archive", **env):
    """bundle: "archive" (MEDCHAIN_BUNDLE names a downloaded archive with SHA256SUMS beside it), "release" (it is
    downloaded from a stand-in release), or None (nothing given: a download from a release that has nothing)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, body in STUBS.items():
        (bin_dir / name).write_text("#!/usr/bin/env bash\n" + textwrap.dedent(body) + "\n")
        (bin_dir / name).chmod(0o755)
    target = env.pop("TARGET", "linux-x64")
    release = tmp_path / "release" / fake_bundle.VERSION
    extra = {}
    if bundle == "archive":
        extra["MEDCHAIN_BUNDLE"] = str(fake_bundle.archive(tmp_path / "downloads", target,
                                                           tamper=env.pop("TAMPER", False)))
    elif bundle == "release":
        fake_bundle.archive(release, target, tamper=env.pop("TAMPER", False))
    log = tmp_path / "calls.log"
    clean = {k: v for k, v in os.environ.items() if not k.startswith("MEDCHAIN_")}
    full = {**clean, "PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path), "STUB_LOG": str(log),
            "MEDCHAIN_DIR": str(tmp_path / "MedChain"), "MEDCHAIN_HUB": "100.101.1.99",
            "MEDCHAIN_VERSION": fake_bundle.VERSION, "MEDCHAIN_RELEASES": "https://releases.invalid",
            "FAKE_RELEASE": str(tmp_path / "release"), "MEDCHAIN_REGISTER_TRIES": "2", "ENROLLED_ID": "st-marys-3f9a",
            "XDG_CONFIG_HOME": str(tmp_path / ".config"), **extra, **env}
    how = ({"args": ["bash"], "input": INSTALLER.read_text()} if piped
           else {"args": ["bash", str(INSTALLER)], "stdin": subprocess.DEVNULL})
    r = subprocess.run(**how, env=full, start_new_session=True, capture_output=True, text=True, timeout=60)
    return r, fake_bundle.calls(log)


def verbs(argvs):
    return [a[0] for a in argvs]


def read(path):
    return path.read_text() if path.exists() else ""


def test_an_unattended_install_on_linux_enrolls_and_runs_it_as_a_user_service(tmp_path):
    r, argvs = run_installer(tmp_path, **UNATTENDED)
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert "Done. This computer is running hospital st-marys-3f9a" in r.stdout
    program = tmp_path / "MedChain" / "program" / fake_bundle.VERSION / "medchain-node"
    assert (program / "app" / "BUNDLE.json").is_file(), "the bundle is unpacked into the MedChain folder"
    enroll = next(a for a in argvs if a[0] == "enroll")
    assert enroll[enroll.index("--kit") + 1] == str(tmp_path / "MedChain")
    assert enroll[enroll.index("--advertise") + 1] == "100.101.1.7"
    assert enroll[enroll.index("--also") + 1] == "friend-laptop.tail1234.ts.net"
    assert CODE not in " ".join(" ".join(a) for a in argvs), "the join code is never an argument"
    assert f"code:{CODE}" in read(tmp_path / "calls.log.env"), "it reaches enroll in the environment"
    assert CODE not in out, "it never prints the join code"
    unit = (tmp_path / ".config" / "systemd" / "user" / "medchain-node.service").read_text()
    assert f'ExecStart="{program}/medchain-node" start --kit "{tmp_path}/MedChain"' in unit
    assert "Restart=always" in unit and "WantedBy=default.target" in unit
    services = read(tmp_path / "calls.log.services")
    assert "systemctl --user enable medchain-node.service" in services
    assert "systemctl --user restart medchain-node.service" in services
    assert "The download matches the release's checksum" in out
    assert "Stop:      systemctl --user stop medchain-node.service" in r.stdout
    assert f'Leave:     "{program}/medchain-node" leave --kit' in r.stdout
    assert "Docker" not in out, "nothing about Docker"


def test_on_a_mac_it_runs_as_a_launchd_agent(tmp_path):
    r, argvs = run_installer(tmp_path, TARGET="macos-arm64", FAKE_OS="Darwin", FAKE_ARCH="arm64", **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "takes the macos-arm64 MedChain program" in r.stdout
    plist = (tmp_path / "Library" / "LaunchAgents" / "org.medchain.node.plist").read_text()
    assert "<string>start</string>" in plist and "<key>RunAtLoad</key><true/>" in plist
    assert f"<string>{tmp_path}/MedChain/logs/node.log</string>" in plist
    services = read(tmp_path / "calls.log.services")
    assert "launchctl bootstrap gui/" in services and str(tmp_path / "Library/LaunchAgents/org.medchain.node.plist") in services
    assert "Stop:      launchctl bootout gui/" in r.stdout


def test_an_intel_mac_takes_the_x64_program(tmp_path):
    r, _ = run_installer(tmp_path, TARGET="macos-x64", FAKE_OS="Darwin", FAKE_ARCH="x86_64", FAKE_MACOS="13.6",
                         **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "takes the macos-x64 MedChain program" in r.stdout


@pytest.mark.parametrize("env, says", [
    ({"FAKE_OS": "Darwin", "FAKE_ARCH": "arm64", "FAKE_MACOS": "13.6"}, "needs macOS 14 or newer"),
    ({"FAKE_GLIBC": "2.17"}, "glibc 2.28 or newer"),
    ({"FAKE_ARCH": "riscv64"}, "has no MedChain program"),
    ({"FAKE_OS": "FreeBSD"}, "This installer is for macOS and Linux"),
])
def test_a_computer_the_program_does_not_run_on_is_told_so_first(tmp_path, env, says):
    r, argvs = run_installer(tmp_path, **env, **UNATTENDED)
    assert r.returncode == 1 and says in r.stderr, r.stdout + r.stderr
    assert argvs == [], "nothing is unpacked, run or enrolled"
    assert not (tmp_path / "MedChain").exists()


def test_it_downloads_the_release_file_for_this_computer_and_checks_it(tmp_path):
    r, argvs = run_installer(tmp_path, bundle="release", **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    curls = read(tmp_path / "calls.log.curl")
    assert f"https://releases.invalid/{fake_bundle.VERSION}/{fake_bundle.build_bundle.archive_name('linux-x64', fake_bundle.VERSION)}" in curls
    assert f"https://releases.invalid/{fake_bundle.VERSION}/SHA256SUMS" in curls
    assert "The download matches the release's checksum" in r.stdout
    assert not list((tmp_path / "MedChain" / "program").glob(".download*")), "the download folder is gone"


@pytest.mark.parametrize("bundle", ["archive", "release"])
def test_a_download_that_does_not_match_the_checksum_is_never_run(tmp_path, bundle):
    r, argvs = run_installer(tmp_path, bundle=bundle, TAMPER=True, **UNATTENDED)
    assert r.returncode == 1 and "does not match the release's checksum" in r.stderr, r.stdout + r.stderr
    assert argvs == [], "the program is never run"
    assert not (tmp_path / "MedChain").exists(), "nothing is left behind"


def test_a_release_without_a_program_for_this_computer_says_so(tmp_path):
    r, argvs = run_installer(tmp_path, bundle=None, **UNATTENDED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Could not download the MedChain program" in r.stderr and "Docker installer (install.sh)" in r.stderr
    assert argvs == []


def test_an_unpacked_program_folder_is_used_in_place(tmp_path):
    """The .deb puts the program at /opt/medchain-node: MEDCHAIN_BUNDLE names that folder, nothing is downloaded."""
    folder = fake_bundle.write_tree(tmp_path / "opt")
    r, argvs = run_installer(tmp_path, bundle=None, MEDCHAIN_BUNDLE=str(folder), **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"Using the MedChain program in {folder}" in r.stdout
    assert not (tmp_path / "MedChain" / "program").exists()
    assert read(tmp_path / "calls.log.curl").count("releases.invalid") == 0


@pytest.mark.parametrize("env, says", [
    ({"MEDCHAIN_DISPLAY_NAME": "St Mary's"}, "No join code given"),
    ({"MEDCHAIN_DISPLAY_NAME": "St Mary's", "MEDCHAIN_JOIN_CODE": "ABCD-EFGH"}, "That is not a join code"),
    ({"MEDCHAIN_DISPLAY_NAME": "S", "MEDCHAIN_JOIN_CODE": CODE}, "2 to 60 characters"),
    ({"MEDCHAIN_JOIN_CODE": CODE}, "No hospital name given"),
])
def test_a_bad_name_or_code_fails_before_the_download(tmp_path, env, says):
    r, argvs = run_installer(tmp_path, bundle="release", **env)
    assert r.returncode == 1 and says in r.stderr, r.stdout + r.stderr
    assert argvs == [] and "releases.invalid" not in read(tmp_path / "calls.log.curl"), "nothing is downloaded"
    assert not (tmp_path / "MedChain").exists()


def test_an_enrollment_that_fails_says_so_and_starts_nothing(tmp_path):
    r, argvs = run_installer(tmp_path, ENROLL_EXIT="2", **UNATTENDED)
    assert r.returncode == 1 and "Enrollment failed" in r.stderr
    assert "registered" not in verbs(argvs) and not read(tmp_path / "calls.log.services")


def test_a_taken_name_in_an_unattended_run_stops_instead_of_asking(tmp_path):
    r, argvs = run_installer(tmp_path, ENROLL_EXIT="3", **UNATTENDED)
    assert r.returncode == 1 and "That name is taken" in r.stderr and "MEDCHAIN_DISPLAY_NAME" in r.stderr
    assert verbs(argvs).count("enroll") == 1


NOT_YET = "not registered yet (directory unreachable: [Errno 111] Connection refused)"


def test_a_hospital_the_hub_never_placed_exits_started_not_connected(tmp_path):
    r, argvs = run_installer(tmp_path, REGISTER_EXIT="1", REGISTER_LINE=NOT_YET, **UNATTENDED)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "Started, but not connected yet: the hub has not placed hospital st-marys-3f9a" in r.stdout
    assert f"The hospital says: {NOT_YET}" in r.stdout and "Done" not in r.stdout
    assert "running" in verbs(argvs), "it checked the program runs"


@pytest.mark.parametrize("env", [{"NODE_RUNNING": "0"}, {"NODE_STARTS": "3"}], ids=["stopped", "keeps restarting"])
def test_a_hospital_whose_program_stopped_fails_with_its_last_log_lines(tmp_path, env):
    r, argvs = run_installer(tmp_path, REGISTER_EXIT="1", **env, **UNATTENDED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "its program is not running, or keeps stopping" in r.stderr and "Started, but" not in r.stdout
    assert "config error: NODE_PORT is not a number" in r.stderr, "the node's own last words are shown"
    assert ["logs", "--kit", str(tmp_path / "MedChain"), "-n", "20"] in argvs


def test_a_refused_computer_is_stopped_and_its_service_removed(tmp_path):
    r, argvs = run_installer(tmp_path, REGISTER_EXIT="3",
                             REGISTER_LINE="the hub refuses this hospital: removed by the organiser", **UNATTENDED)
    assert r.returncode == 1
    assert "the hub refuses its keys (removed by the organiser)" in r.stderr and "has been stopped" in r.stderr
    assert "systemctl --user disable --now medchain-node.service" in read(tmp_path / "calls.log.services")
    assert verbs(argvs)[-1] == "stop"


def test_a_rerun_keeps_the_keys_and_moves_the_port_without_a_new_code(tmp_path):
    kit = tmp_path / "MedChain"
    (kit / "pki" / "st-marys-3f9a").mkdir(parents=True)
    (kit / "pki" / "st-marys-3f9a" / "tls.crt").write_text("cert")
    (kit / ".env").write_text("NODE_ID=st-marys-3f9a\nNODE_PORT=8000\nADVERTISE_ADDR=100.64.0.1:8000\nX=kept\n")
    r, argvs = run_installer(tmp_path, MEDCHAIN_PORT="18023")
    assert r.returncode == 0, r.stdout + r.stderr
    env = dict(line.split("=", 1) for line in (kit / ".env").read_text().splitlines())
    assert (env["NODE_PORT"], env["ADVERTISE_ADDR"], env["X"]) == ("18023", "100.101.1.7:18023", "kept")
    assert "enroll" not in verbs(argvs), "no new enrollment"
    # run again: the program of this release is already there (nothing downloaded), and the node is restarted
    r, argvs = run_installer(tmp_path, bundle="release")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "The MedChain program v9.9.9 is already on this computer" in r.stdout
    assert "releases.invalid" not in read(tmp_path / "calls.log.curl")
    assert read(tmp_path / "calls.log.services").count("restart medchain-node.service") == 2


def test_another_release_replaces_the_old_program(tmp_path):
    old = tmp_path / "MedChain" / "program" / "v0.0.1" / "medchain-node"
    old.mkdir(parents=True)
    r, _ = run_installer(tmp_path, **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not old.parent.exists()
    assert (tmp_path / "MedChain" / "program" / fake_bundle.VERSION / "medchain-node" / "medchain-node").is_file()


def installed_release(tmp_path, name="v0.0.1"):
    return fake_bundle.write_tree(tmp_path / "MedChain" / "program" / name)


def test_a_new_program_that_does_not_run_leaves_the_previous_one_in_place(tmp_path):
    old = installed_release(tmp_path)
    r, argvs = run_installer(tmp_path, VERSION_EXIT="1", **UNATTENDED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "does not run on this computer" in r.stderr and "previous program is still in place" in r.stderr
    assert (old / "medchain-node").is_file()
    assert "enroll" not in verbs(argvs) and not (tmp_path / "MedChain" / "program" / fake_bundle.VERSION).exists()


def test_a_new_program_that_stops_puts_the_hospital_back_on_the_previous_one(tmp_path):
    old = installed_release(tmp_path)
    r, argvs = run_installer(tmp_path, REGISTER_EXIT="1", NODE_RUNNING="0", **UNATTENDED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "back on its previous program (v0.0.1)" in r.stderr
    assert (old / "medchain-node").is_file(), "the previous program is kept"
    assert not (tmp_path / "MedChain" / "program" / fake_bundle.VERSION).exists(), "the failed one is removed"
    unit = (tmp_path / ".config" / "systemd" / "user" / "medchain-node.service").read_text()
    assert f'ExecStart="{old}/medchain-node"' in unit, "the service points at the previous program again"
    assert read(tmp_path / "calls.log.services").count("restart medchain-node.service") == 2


def test_a_new_program_that_runs_replaces_the_previous_one_only_after_it_is_running(tmp_path):
    old = installed_release(tmp_path)
    r, _ = run_installer(tmp_path, **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not old.parent.exists()


def test_a_hospital_left_running_in_docker_is_stopped_before_the_native_one_starts(tmp_path):
    kit = tmp_path / "MedChain"
    (kit / "deploy").mkdir(parents=True)
    (kit / "deploy" / "node.yml").write_text("services: {}\n")
    r, argvs = run_installer(tmp_path, DOCKER_RUNNING="1", **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "runs the hospital in Docker: stopping that one" in r.stdout
    docker = read(tmp_path / "calls.log.docker")
    assert f"compose --project-directory {kit} -f {kit}/deploy/node.yml down" in docker
    assert docker.index("ps -q") < docker.index("down")


def test_no_docker_command_runs_when_no_docker_hospital_is_running(tmp_path):
    kit = tmp_path / "MedChain"
    (kit / "deploy").mkdir(parents=True)
    (kit / "deploy" / "node.yml").write_text("services: {}\n")
    r, _ = run_installer(tmp_path, **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert " down" not in read(tmp_path / "calls.log.docker")


def test_a_docker_kit_with_docker_not_running_gets_a_hint_to_stop_it_later(tmp_path):
    kit = tmp_path / "MedChain"
    (kit / "deploy").mkdir(parents=True)
    (kit / "deploy" / "node.yml").write_text("services: {}\n")
    r, _ = run_installer(tmp_path, DOCKER_DOWN="1", **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Docker is not running" in r.stdout
    assert f'compose --project-directory "{kit}" -f "{kit}/deploy/node.yml" down' in r.stdout


def test_no_docker_hint_when_docker_answers(tmp_path):
    kit = tmp_path / "MedChain"
    (kit / "deploy").mkdir(parents=True)
    (kit / "deploy" / "node.yml").write_text("services: {}\n")
    r, _ = run_installer(tmp_path, **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Docker is not running" not in r.stdout


def test_the_release_is_fetched_over_https_only(tmp_path):
    r, argvs = run_installer(tmp_path, bundle="release", **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    for line in read(tmp_path / "calls.log.curl").splitlines():
        if "releases.invalid" in line:
            assert "--proto =https" in line and "--proto-redir =https" in line


def test_an_http_release_address_is_refused(tmp_path):
    r, argvs = run_installer(tmp_path, bundle="release", MEDCHAIN_RELEASES="http://releases.invalid", **UNATTENDED)
    assert r.returncode == 1 and "only over https" in r.stderr, r.stdout + r.stderr
    assert "releases.invalid" not in read(tmp_path / "calls.log.curl") and argvs == []


def test_without_a_service_manager_it_runs_in_the_background_and_says_it_will_not_restart(tmp_path):
    r, argvs = run_installer(tmp_path, MEDCHAIN_SERVICE="none", **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert any(a[:3] == ["start", "--kit", str(tmp_path / "MedChain")] for a in argvs)
    assert "does not start by itself after a restart" in r.stdout
    assert not read(tmp_path / "calls.log.services")


def test_piped_into_bash_it_runs_to_the_end(tmp_path):
    """`curl ... | bash`: no command it runs may read bash's stdin, or the rest of the script is lost."""
    r, argvs = run_installer(tmp_path, piped=True, **UNATTENDED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Done. This computer is running hospital st-marys-3f9a" in r.stdout
    for command in ("Watch it:", "Leave:", "Stop:"):
        assert command in r.stdout
