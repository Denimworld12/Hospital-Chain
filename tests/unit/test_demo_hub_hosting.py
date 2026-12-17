"""The free-hosting settings for the demo hub agree with each other and with what docs/DEMO_HUB_HOSTING.md states.

render.yaml (Render's Blueprint), the Koyeb settings written into the hosting page (its command line and its
Deploy to Koyeb link), deploy/demo-hub.yml (what `make demo-hub` runs) and the keep-alive workflow: the free plan,
the port, the health check, the command and the demo hub's settings must be the same everywhere.
"""

import re
import shlex
import shutil
import subprocess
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


def test_the_port_and_health_check_are_what_the_hub_serves():
    assert COMPOSE["ports"][0].endswith(f":{PORT}"), "deploy/demo-hub.yml publishes the container's 8080"
    dockerfile = (ROOT / DOCKERFILE).read_text()
    assert f"EXPOSE {PORT}" in dockerfile
    hub = (ROOT / "dashboard" / "server" / "demo-hub.js").read_text()
    assert f'url.pathname === "{HEALTH}"' in hub
    assert f'positiveInt("PORT", env.PORT, {PORT})' in hub


def koyeb_cli():
    """The `koyeb app init ...` command on the hosting page, as (flag, value) pairs."""
    blocks = re.findall(r"```sh\n(.*?)```", DOC, re.S)
    cmd = [b for b in blocks if "koyeb app init" in b]
    assert len(cmd) == 1, "one Koyeb command on the hosting page"
    words = shlex.split(cmd[0].replace("\\\n", " "))
    assert words[:4] == ["koyeb", "app", "init", "medchain-demo-hub"]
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
    assert q["regions"] == dict(koyeb_cli())["--regions"]
    assert q["dockerfile"] == DOCKERFILE
    assert f'{q["command"]} {q["args"]}' == COMMAND
    assert q["ports"] == f"{PORT};http;/"
    env = {k[4:-1]: v for k, v in params if k.startswith("env[")}
    assert env == expected_env()


def test_hosting_page_states_these_settings():
    assert f"`{PORT}` (environment variable `PORT={PORT}`)" in DOC
    assert f"HTTP `GET {HEALTH}` on port {PORT}" in DOC
    assert "| Plan | free (Render `free`; Koyeb `free`) |" in DOC
    assert "| Region | Frankfurt (Render `frankfurt`; Koyeb `fra`) |" in DOC
    assert f"`{COMMAND}`" in DOC and f"`{DOCKERFILE}`" in DOC
    table = dict(re.findall(r"^\| `(\w+)` \| `([^`]*)` \|$", DOC, re.M))
    assert table == {k: v for k, v in expected_env().items() if k != "PORT"}
    # the log line the page tells the owner to look for is the one the hub prints
    hub = (ROOT / "dashboard" / "server" / "demo-hub.js").read_text()
    assert "viewers count by the address in X-Forwarded-For from 10.0.0.0/8,..." in DOC
    assert "the address in X-Forwarded-For from ${env.DEMO_TRUSTED_PROXIES" in hub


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
    assert step["run"].count("curl ") == 1 and "--retry" not in step["run"], "one request, no retries"
    assert "--max-time" in step["run"]
    assert "DEMO_HUB_URL" in DOC and "demo-hub-keepalive.yml" in DOC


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
    assert "--max-time" in call.split("|")


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_keepalive_refuses_a_plain_http_address(tmp_path):
    r, curl = run_keepalive(tmp_path, "http://medchain-demo-hub.onrender.com")
    assert r.returncode == 1 and curl == ""
