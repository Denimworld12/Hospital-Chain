"""The free-hosting settings for the demo hub agree with each other and with what docs/DEMO_HUB_HOSTING.md states.

render.yaml (Render's Blueprint), the Koyeb settings written into the hosting page (its command line and its
Deploy to Koyeb link), deploy/demo-hub.yml (what `make demo-hub` runs) and the keep-alive workflow: the free plan,
the port, the health check, the command and the demo hub's settings must be the same everywhere.
"""

import json
import os
import re
import socket
import shlex
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DOC = (ROOT / "docs" / "DEMO_HUB_HOSTING.md").read_text()
RENDER = yaml.safe_load((ROOT / "render.yaml").read_text())
COMPOSE = yaml.safe_load((ROOT / "deploy" / "demo-hub.yml").read_text())["services"]["demo-hub"]
KEEPALIVE = yaml.safe_load((ROOT / ".github" / "workflows" / "demo-hub-keepalive.yml").read_text())

PORT = "8080"
HEALTH = "/healthz"
DOCKERFILE = "dashboard/Dockerfile"
COMMAND = "node server/demo-hub.js"
# the private ranges a host's own proxy connects from (docs/DEMO_HUB_HOSTING.md, "Will it fit?")
PROXIES = "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,100.64.0.0/10,fc00::/7"
# set by hand once the public address is known; the rest have a fixed value
LATER = {"DEMO_ALLOWED_ORIGIN"}


def compose_defaults():
    """deploy/demo-hub.yml's settings as `make demo-hub` runs them: "${NAME:-default}" read as its default."""
    out = {}
    for key, value in COMPOSE["environment"].items():
        m = re.fullmatch(r"\$\{(\w+):-(.*)\}", str(value))
        assert m and m[1] == key, f"{key}: {value!r} is not ${{{key}:-default}}"
        out[key] = m[2]
    return out


def expected_env():
    """The environment both hosts get: demo-hub.yml's settings, the port, and the hosts' proxies."""
    env = {k: v for k, v in compose_defaults().items() if k not in LATER}
    assert env.pop("DEMO_TRUSTED_PROXIES") == "", "demo-hub.yml trusts no proxy by default"
    return {**env, "PORT": PORT, "DEMO_TRUSTED_PROXIES": PROXIES}


def render_service():
    services = RENDER["services"]
    assert len(services) == 1, "one service: the demo hub"
    return services[0]


def test_render_blueprint_is_one_free_docker_web_service():
    svc = render_service()
    assert svc["type"] == "web"
    assert svc["runtime"] == "docker"
    assert svc["plan"] == "free", "only the free plan: without it Render picks a paid one"
    assert svc["region"] == "frankfurt"
    assert not {"disk", "numInstances", "scaling", "preDeployCommand"} & svc.keys(), "nothing the free plan lacks"
    assert set(RENDER) == {"services"}, "no databases, key-value stores or other paid resources"


def test_render_builds_the_demo_hub_from_the_repository():
    svc = render_service()
    assert Path(svc["dockerfilePath"]) == Path(DOCKERFILE) and (ROOT / DOCKERFILE).is_file()
    assert svc["dockerContext"] == ".", "the Dockerfile copies assets/, design/ and docs/figures/: the repository root"
    assert svc["dockerCommand"] == COMMAND == " ".join(COMPOSE["command"])
    assert svc["healthCheckPath"] == HEALTH


def test_render_environment_is_demo_hub_yml_plus_port_and_proxies():
    env = {e["key"]: e["value"] for e in render_service()["envVars"]}
    assert all(isinstance(v, str) for v in env.values()), "quoted: Render takes environment values as text"
    assert env == expected_env()


HUB = ROOT / "dashboard" / "server" / "demo-hub.js"
needs_hub = pytest.mark.skipif(
    shutil.which("node") is None or not (ROOT / "dashboard" / "node_modules" / "ws").is_dir(),
    reason="needs node and the dashboard's installed dependencies",
)


def get_health(port, env, tmp_path):
    """Start the real hub with `env`, GET the health path on `port`, return (status, body)."""
    base = {k: v for k, v in os.environ.items() if k != "PORT"}
    env = {**base, **env, "DASHBOARD_DIST": str(tmp_path)}
    proc = subprocess.Popen(["node", str(HUB)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        deadline = time.time() + 20
        while True:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{HEALTH}", timeout=2) as resp:
                    return resp.status, json.load(resp)
            except OSError:
                assert proc.poll() is None and time.time() < deadline, "the hub did not start"
                time.sleep(0.2)
    finally:
        proc.terminate()
        proc.wait(timeout=10)


@needs_hub
def test_the_hub_answers_the_health_check_on_the_port_it_is_given(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert get_health(port, {"PORT": str(port)}, tmp_path) == (200, {"status": "ok", "demo_hub": True})


@needs_hub
def test_the_hub_listens_on_the_documented_port_when_port_is_unset(tmp_path):
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", int(PORT))) == 0:
            pytest.skip(f"port {PORT} is in use")  # may skip on a busy machine; CI has the port free
    assert get_health(PORT, {}, tmp_path) == (200, {"status": "ok", "demo_hub": True})


def koyeb_cli():
    """The `koyeb apps init ...` command on the hosting page, as (flag, value) pairs."""
    blocks = re.findall(r"```sh\n(.*?)```", DOC, re.S)
    cmd = [b for b in blocks if "koyeb apps init" in b]
    assert len(cmd) == 1, "one Koyeb command on the hosting page"
    words = shlex.split(cmd[0].replace("\\\n", " "))
    assert words[:4] == ["koyeb", "apps", "init", "medchain-demo-hub"]
    rest = words[4:]
    assert len(rest) % 2 == 0, f"every flag has a value: {rest}"
    return list(zip(rest[::2], rest[1::2]))


def test_koyeb_command_line_matches():
    pairs = koyeb_cli()
    flags = dict(pairs)
    assert flags["--instance-type"] == "free"
    assert flags["--regions"] in {"fra", "was"}, "the free instance runs in Frankfurt or Washington, D.C. only"
    assert flags["--git-builder"] == "docker"
    assert flags["--git-docker-dockerfile"] == DOCKERFILE
    assert "--git-workdir" not in flags, "the build context is the whole repository"
    assert f'{flags["--git-docker-command"]} {flags["--git-docker-args"]}' == COMMAND
    assert flags["--ports"] == f"{PORT}:http"
    assert flags["--routes"] == f"/:{PORT}"
    assert flags["--checks"] == f"{PORT}:http:{HEALTH}"
    env = dict(v.split("=", 1) for f, v in pairs if f == "--env")
    assert env == expected_env()


def test_deploy_to_koyeb_link_matches():
    links = re.findall(r"<(https://app\.koyeb\.com/deploy\?[^>]+)>", DOC)
    assert len(links) == 1, "one Deploy to Koyeb link on the hosting page"
    params = parse_qsl(urlsplit(links[0]).query, keep_blank_values=True)
    q = dict(params)
    assert q["type"] == "git" and q["builder"] == "dockerfile"
    assert q["instance_type"] == "free"
    assert q["region"] == dict(koyeb_cli())["--regions"], "region=fra, as in Koyeb's button examples"
    assert q["dockerfile"] == DOCKERFILE
    assert f'{q["command"]} {q["args"]}' == COMMAND
    assert q["ports"] == f"{PORT};http;/"
    env = {k[4:-1]: v for k, v in params if k.startswith("env[")}
    assert env == expected_env()


def test_hosting_page_says_koyeb_is_not_guaranteed_free():
    """Koyeb's pricing FAQ: signing up selects Pro and charges a pro-rated Pro fee when the card is entered."""
    assert "when signing up, the selected plan is Pro" in DOC
    assert "Koyeb is not guaranteed to be free" in DOC
    assert "Starter plan (no monthly fee)" not in DOC and "Nothing here costs money" not in DOC
    assert DOC.index("**Use Render.**") < DOC.index("## Koyeb, step by step")


def test_hosting_page_environment_table_matches():
    table = dict(re.findall(r"^\| `(\w+)` \| `([^`]*)` \|$", DOC, re.M))
    assert table == {k: v for k, v in expected_env().items() if k != "PORT"}


def keepalive_step():
    on = KEEPALIVE.get("on", KEEPALIVE.get(True))  # PyYAML reads a bare `on:` key as True
    (job,) = KEEPALIVE["jobs"].values()
    (step,) = job["steps"]
    return on, job, step


def test_keepalive_runs_every_ten_minutes_reading_a_variable():
    on, job, step = keepalive_step()
    (schedule,) = on["schedule"]
    minute, *rest = schedule["cron"].split()
    assert rest == ["*", "*", "*", "*"]
    m = re.fullmatch(r"(\d+)-59/(\d+)", minute)
    assert m and int(m[1]) < 10 and int(m[2]) == 10, "every 10 minutes: inside Render's 15 idle minutes"
    assert "workflow_dispatch" in on
    assert KEEPALIVE["permissions"] == {}
    assert job["timeout-minutes"] <= 5
    assert job["if"] == "${{ !github.event.repository.private }}", "free runners only: public repositories"
    assert step["env"] == {"DEMO_HUB_URL": "${{ vars.DEMO_HUB_URL }}"}


def run_keepalive(tmp_path, url):
    """The keep-alive step's script with a stub curl that records what it was asked to fetch."""
    _, _, step = keepalive_step()
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "curl.log"
    (bindir / "curl").write_text(f'#!/bin/sh\nprintf "%s|" "$@" >> "{log}"\necho >> "{log}"\necho "HTTP 200 in 0.1s"\n')
    (bindir / "curl").chmod(0o755)
    env = {"PATH": f"{bindir}:/usr/bin:/bin"}
    if url is not None:
        env["DEMO_HUB_URL"] = url
    r = subprocess.run(["bash", "-e", "-c", step["run"]], env=env, capture_output=True, text=True, timeout=30)
    return r, (log.read_text() if log.exists() else "")


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
@pytest.mark.parametrize("url", [None, ""])
def test_keepalive_does_nothing_and_succeeds_while_the_variable_is_unset(tmp_path, url):
    r, curl = run_keepalive(tmp_path, url)
    assert r.returncode == 0, r.stderr
    assert curl == "", "no request before the hub is deployed"
    assert "nothing to ping" in r.stdout


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_keepalive_gets_healthz_once(tmp_path):
    r, curl = run_keepalive(tmp_path, "https://medchain-demo-hub.onrender.com/")
    assert r.returncode == 0, r.stderr
    (call,) = curl.splitlines()
    assert call.split("|")[-2] == f"https://medchain-demo-hub.onrender.com{HEALTH}"
    args = call.split("|")
    assert "--max-time" in args
    assert not any(a.startswith("--retry") for a in args), "one request, no retries"


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_keepalive_refuses_a_plain_http_address(tmp_path):
    r, curl = run_keepalive(tmp_path, "http://medchain-demo-hub.onrender.com")
    assert r.returncode == 1 and curl == ""
