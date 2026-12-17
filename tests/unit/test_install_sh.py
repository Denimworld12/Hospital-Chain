"""deploy/install/install.sh, run for real with docker, tailscale, curl and df stubbed on PATH."""

import os
import shutil
import subprocess
import textwrap

import pytest

from chain_harness import ROOT

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

STUBS = {
    "docker": """\
        echo "docker $*" >>"$STUB_LOG"
        # `docker compose exec -T` forwards its stdin to the container, as the real one does: under `curl | bash`
        # that stdin is the rest of the script, so a call without </dev/null swallows it
        case " $* " in *" exec "*) cat >/dev/null; echo "${REGISTER_LINE:-registration}"; exit "${REGISTER_EXIT:-0}" ;; esac
        case " $* " in *" down "*) exit "${DOWN_EXIT:-0}" ;; esac
        # `compose ps --status running -q node`: the container's id while it runs (NODE_RUNNING=0: it stopped)
        case " $* " in *" ps "*) cat >/dev/null; [ "${NODE_RUNNING:-1}" = 1 ] && echo 3f9a0c1d2e; exit 0 ;; esac
        case " $* " in *" logs "*) cat >/dev/null; printf 'node-1  | starting hospital\\nnode-1  | config error: NODE_PORT is not a number\\n'; exit 0 ;; esac
        case "$1" in
          run)
            kit=$(printf '%s\\n' "$@" | sed -n 's/:\\/kit$//p')
            [ "${ENROLL_EXIT:-0}" = 0 ] && printf 'NODE_ID=%s\\nNODE_PORT=8000\\n' "$ENROLLED_ID" >"$kit/.env"
            exit "${ENROLL_EXIT:-0}" ;;
        esac
        exit 0""",
    "tailscale": """\
        case "$1" in
          ip) echo 100.101.1.7 ;;
          status) echo '{"Self": {"DNSName": "friend-laptop.tail1234.ts.net."}}' ;;
        esac""",
    # the hub's /health; HUB_HEALTH replaces it (an older hub says nothing about join codes)
    "curl": """if [ -n "$HUB_HEALTH" ]; then echo "$HUB_HEALTH"; else echo '{"service": "directory"}'; fi""",
    "df": """printf 'Filesystem 1024-blocks Used Available Capacity Mounted\\n/dev/x 1 1 99999999 1%% /\\n'""",
}


def run_installer(tmp_path, piped=False, stub_curl=True, **env):
    """stub_curl=False: the real curl asks a real (stub) hub's /health, at MEDCHAIN_HUB."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, body in STUBS.items():
        if name == "curl" and not stub_curl:
            continue
        (bin_dir / name).write_text("#!/usr/bin/env bash\n" + textwrap.dedent(body) + "\n")
        (bin_dir / name).chmod(0o755)
    log = tmp_path / "calls.log"
    full = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path), "STUB_LOG": str(log),
            "MEDCHAIN_DIR": str(tmp_path / "MedChain"), "MEDCHAIN_HUB": "100.101.1.99",
            "ENROLLED_ID": "st-marys-3f9a", **env}
    script = ROOT / "deploy/install/install.sh"
    # piped: as `curl -fsSL .../install.sh | bash` runs it, bash reading the script from its stdin
    how = {"args": ["bash"], "input": script.read_text()} if piped else {"args": ["bash", str(script)], "stdin": subprocess.DEVNULL}
    r = subprocess.run(**how, env=full, start_new_session=True, capture_output=True, text=True, timeout=60)
    return r, log.read_text() if log.exists() else ""


def test_an_unattended_install_enrolls_and_starts_the_hospital(tmp_path):
    r, calls = run_installer(tmp_path, MEDCHAIN_DISPLAY_NAME="St Mary's", MEDCHAIN_JOIN_CODE="ABCD-EFGH-JKMN-PQRS-TVWX")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "running hospital st-marys-3f9a" in r.stdout
    assert [c.split()[1] for c in calls.splitlines()].count("run") == 1
    assert any(c.startswith("docker compose") and c.rstrip().endswith("up -d") for c in calls.splitlines())
    assert "ABCD-EFGH" not in r.stdout + r.stderr, "it never prints the join code"


def test_piped_into_bash_it_runs_to_the_end_and_prints_the_commands(tmp_path):
    """`curl ... | bash`: no command it runs may read bash's stdin, or the rest of the script is lost and it stops silently."""
    r, calls = run_installer(tmp_path, piped=True, MEDCHAIN_DISPLAY_NAME="St Mary's",
                             MEDCHAIN_JOIN_CODE="ABCD-EFGH-JKMN-PQRS-TVWX")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "node.registered" in calls
    assert "Done. This computer is running hospital st-marys-3f9a" in r.stdout, r.stdout + r.stderr
    for command in ("Watch it:", "Leave:", "Stop:"):
        assert command in r.stdout
    # Leave takes the hospital out and then stops it (a leave is kept; a node left running has nothing to do)
    leave = next(line for line in r.stdout.splitlines() if "Leave:" in line)
    assert "exec node python -m node.leave && docker compose" in leave and leave.endswith(" down"), leave


@pytest.mark.parametrize("minutes, says", [(240, "for 4 hours after"), (60, "for 1 hour after"),
                                           (90, "for 90 minutes after"), (None, "for a limited time after")])
def test_it_says_how_long_a_join_code_lasts_as_the_hub_says(tmp_path, minutes, says):
    """The hub's /health gives its join codes' lifetime; the installer says that, not a number of its own."""
    health = '{"status": "ok", "service": "directory"' + (f', "code_ttl_minutes": {minutes}' if minutes else "") + "}"
    r, _ = run_installer(tmp_path, HUB_HEALTH=health, MEDCHAIN_DISPLAY_NAME="St Mary's",
                         MEDCHAIN_JOIN_CODE="ABCD-EFGH-JKMN-PQRS-TVWX")
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"join code (it works once, {says} they make it)" in r.stdout, r.stdout
    assert "30 minutes" not in r.stdout


def test_an_unattended_install_reports_why_enrollment_failed(tmp_path):
    r, calls = run_installer(tmp_path, MEDCHAIN_DISPLAY_NAME="St Mary's", MEDCHAIN_JOIN_CODE="ABCD-EFGH-JKMN-PQRS-TVWX",
                             ENROLL_EXIT="1")
    assert r.returncode == 1
    assert "Enrollment failed" in r.stderr and "No free name" not in r.stderr
    assert not any(c.startswith("docker compose") and "up -d" in c for c in calls.splitlines())
    assert not (tmp_path / "MedChain").exists(), "the empty folder it made is gone again"


def test_an_unattended_install_with_a_taken_name_stops_instead_of_asking(tmp_path):
    r, calls = run_installer(tmp_path, MEDCHAIN_DISPLAY_NAME="St Mary's", MEDCHAIN_JOIN_CODE="ABCD-EFGH-JKMN-PQRS-TVWX",
                             ENROLL_EXIT="3")
    assert r.returncode == 1
    assert "That name is taken" in r.stderr and "MEDCHAIN_DISPLAY_NAME" in r.stderr
    assert [c.split()[1] for c in calls.splitlines()].count("run") == 1


@pytest.mark.parametrize("env, says", [
    ({"MEDCHAIN_DISPLAY_NAME": "St Mary's"}, "No join code given"),
    ({"MEDCHAIN_DISPLAY_NAME": "St Mary's", "MEDCHAIN_JOIN_CODE": "ABCD-EFGH"}, "That is not a join code"),
    ({"MEDCHAIN_DISPLAY_NAME": "S", "MEDCHAIN_JOIN_CODE": "ABCD-EFGH-JKMN-PQRS-TVWX"}, "2 to 60 characters"),
    ({"MEDCHAIN_JOIN_CODE": "ABCD-EFGH-JKMN-PQRS-TVWX"}, "No hospital name given"),
])
def test_a_bad_name_or_code_fails_before_the_download(tmp_path, env, says):
    r, calls = run_installer(tmp_path, **env)
    assert r.returncode == 1 and says in r.stderr
    assert not any(c.split()[1] in ("pull", "run") for c in calls.splitlines()), "nothing is downloaded or enrolled"
    assert not (tmp_path / "MedChain").exists()


def test_a_rerun_with_medchain_port_moves_the_enrolled_node_without_a_new_code(tmp_path):
    kit = tmp_path / "MedChain"
    (kit / "pki" / "st-marys-3f9a").mkdir(parents=True)
    (kit / "pki" / "st-marys-3f9a" / "tls.crt").write_text("cert")
    (kit / ".env").write_text("NODE_ID=st-marys-3f9a\nNODE_PORT=8000\nADVERTISE_ADDR=100.64.0.1:8000\nSHARED_SECRET_FILE=/pki/x\n")
    r, calls = run_installer(tmp_path, MEDCHAIN_PORT="18023")
    assert r.returncode == 0, r.stdout + r.stderr
    env = dict(line.split("=", 1) for line in (kit / ".env").read_text().splitlines())
    assert (env["NODE_PORT"], env["ADVERTISE_ADDR"]) == ("18023", "100.101.1.7:18023")
    assert env["SHARED_SECRET_FILE"] == "/pki/x", "everything else is kept"
    assert " run " not in f" {calls} ", "no new enrollment"
    # without MEDCHAIN_PORT a re-run keeps the port it has
    run_installer(tmp_path)
    assert dict(line.split("=", 1) for line in (kit / ".env").read_text().splitlines())["NODE_PORT"] == "18023"



def test_a_hospital_the_organiser_removed_is_told_so_instead_of_done(tmp_path):
    """Re-running the installer after the organiser removed this laptop: the hub refuses it, so no "Done"."""
    kit = tmp_path / "MedChain"
    (kit / "pki" / "st-marys-3f9a").mkdir(parents=True)
    (kit / "pki" / "st-marys-3f9a" / "tls.crt").write_text("cert")
    (kit / ".env").write_text("NODE_ID=st-marys-3f9a\nNODE_PORT=8000\n")
    r, calls = run_installer(tmp_path, REGISTER_EXIT="3")
    assert r.returncode == 1 and "Done" not in r.stdout
    assert "organiser removed this computer" in r.stderr and "new join code" in r.stderr
    assert "has been stopped" in r.stderr and "Nothing has been changed" not in r.stderr
    assert calls.splitlines()[-1].endswith("down"), "the refused node is stopped, not left retrying"
    # the node checks in with the hub only when it starts: a re-run recreates it before asking, so a node that
    # kept running since before the removal is not reported as registered
    lines = calls.splitlines()
    up = next(i for i, c in enumerate(lines) if c.startswith("docker compose") and " up -d" in c)
    check = next(i for i, c in enumerate(lines) if "node.registered" in c)
    assert "--force-recreate" in lines[up].split() and up < check
    # a Docker hiccup while stopping it still reports the refusal
    r, _ = run_installer(tmp_path, REGISTER_EXIT="3", DOWN_EXIT="1")
    assert r.returncode == 1 and "Done" not in r.stdout
    assert "organiser removed this computer" in r.stderr
    # one that is simply slow to reach the hub is started, not connected: its own exit code, and no "Done"
    r, _ = run_installer(tmp_path, REGISTER_EXIT="1", MEDCHAIN_REGISTER_TRIES="1")
    assert r.returncode == 2 and "keeps trying" in r.stdout and "Done" not in r.stdout


NOT_YET = "not registered yet (directory unreachable: [Errno 111] Connection refused)"


@pytest.mark.parametrize("piped", [False, True])
def test_a_hospital_the_hub_never_placed_says_why_and_exits_started_not_connected(tmp_path, piped):
    """RV-U8: the node runs but never registered. No "Done" and no exit 0; it prints node.registered's reason."""
    r, calls = run_installer(tmp_path, piped=piped, MEDCHAIN_DISPLAY_NAME="St Mary's",
                             MEDCHAIN_JOIN_CODE="ABCD-EFGH-JKMN-PQRS-TVWX", REGISTER_EXIT="1", REGISTER_LINE=NOT_YET,
                             MEDCHAIN_REGISTER_TRIES="2")
    assert r.returncode == 2, r.stdout + r.stderr
    assert "Done" not in r.stdout + r.stderr
    assert "Started, but not connected yet: the hub has not placed hospital st-marys-3f9a" in r.stdout
    assert f"The hospital says: {NOT_YET}" in r.stdout
    assert len([c for c in calls.splitlines() if "node.registered" in c]) == 2, "it asked every try"
    assert any(" ps --status running -q node" in c for c in calls.splitlines()), "it checked the container runs"
    for command in ("Watch it:", "Leave:", "Stop:"):  # it keeps trying: the commands to watch or stop it still help
        assert command in r.stdout


def test_a_hospital_whose_program_stopped_fails_with_its_last_log_lines(tmp_path):
    """RV-U8: a container that is not running (a crash on start) is a failure, shown with its logs, not "Done"."""
    r, calls = run_installer(tmp_path, MEDCHAIN_DISPLAY_NAME="St Mary's", MEDCHAIN_JOIN_CODE="ABCD-EFGH-JKMN-PQRS-TVWX",
                             REGISTER_EXIT="1", REGISTER_LINE="the node is not answering yet (connection refused)",
                             NODE_RUNNING="0", MEDCHAIN_REGISTER_TRIES="1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Done" not in r.stdout + r.stderr and "Started, but" not in r.stdout
    assert "its program is not running" in r.stderr
    assert "config error: NODE_PORT is not a number" in r.stderr, "the node's own last words are shown"
    assert any(" logs --no-color --tail 20 node" in c for c in calls.splitlines())
    assert (tmp_path / "MedChain" / ".env").exists(), "the enrolled kit is kept: a re-run needs no new code"


def test_a_placed_hospital_says_done_without_reading_its_logs(tmp_path):
    r, calls = run_installer(tmp_path, MEDCHAIN_DISPLAY_NAME="St Mary's", MEDCHAIN_JOIN_CODE="ABCD-EFGH-JKMN-PQRS-TVWX")
    assert r.returncode == 0 and "Done. This computer is running hospital st-marys-3f9a" in r.stdout
    assert "Started, but" not in r.stdout
    assert not any(" logs " in c for c in calls.splitlines())


def test_a_hospital_that_left_is_not_put_back_by_a_re_run(tmp_path):
    """Re-running the installer after a Leave: the node stays out (node/left.py), so no "Done", and it says how to
    come back instead of "not registered yet"."""
    kit = tmp_path / "MedChain"
    (kit / "pki" / "st-marys-3f9a").mkdir(parents=True)
    (kit / "pki" / "st-marys-3f9a" / "tls.crt").write_text("cert")
    (kit / ".env").write_text("NODE_ID=st-marys-3f9a\nNODE_PORT=8000\n")
    r, calls = run_installer(tmp_path, REGISTER_EXIT="4")
    assert r.returncode == 1 and "Done" not in r.stdout, r.stdout + r.stderr
    assert "This hospital left the network" in r.stderr and "python -m node.leave --rejoin" in r.stderr
    assert "has been stopped" in r.stderr and "keeps trying" not in r.stdout
    assert calls.splitlines()[-1].endswith("down"), "the node that left is stopped"
