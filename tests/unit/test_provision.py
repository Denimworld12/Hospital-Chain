"""scripts/provision.py: one self-contained kit per hospital plus the directory's, all on TLS."""

import hashlib
import os
import subprocess
import shutil
import zipfile
from pathlib import Path

import pytest
import yaml
from cryptography import x509

import provision
from node.config import load_config
from node.security import load_public_key, load_signing_key, public_key_b64

ROOT = Path(__file__).resolve().parents[2]

PEERS = ("hospital-a=100.101.1.10:8001,"
         "hospital-b=hospital-b.tail1234.ts.net:8002,"
         "hospital-c=https://hospital-c.example.org:9443")
DIRECTORY = "100.101.1.99:8100"
SECRET = "kit-test-secret"


def run(tmp_path, *extra):
    return provision.main(["--peers", PEERS, "--directory", DIRECTORY, "--out", str(tmp_path),
                           *extra])


def sans(crt: Path) -> set[str]:
    ext = x509.load_pem_x509_certificate(crt.read_bytes()).extensions.get_extension_for_class(x509.SubjectAlternativeName)
    return {str(v) for v in ext.value.get_values_for_type(x509.DNSName)} | {
        str(v) for v in ext.value.get_values_for_type(x509.IPAddress)}


def kit_config(kit: Path, monkeypatch):
    """The config the kit's node loads inside deploy/node.yml: its `.env` plus the file's container paths."""
    env = provision.container_env(provision.read_env((kit / ".env").read_text()))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return load_config(kit / "config" / "node.yaml")


def test_kit_has_every_file_with_the_real_addresses_and_only_its_own_keys(tmp_path, monkeypatch):
    assert run(tmp_path, "--hospital", "hospital-b", "--zip") == 0
    kit = tmp_path / "hospital-b"
    for rel in ("README.md", ".env", "deploy/node.yml", "config/node.yaml", "data/hospital-b.csv",
                "pki/ca.crt", "pki/directory/signing.pub", "pki/hospital-b/tls.crt", "pki/hospital-b/tls.key",
                "pki/hospital-b/signing.key", "pki/hospital-b/credential",
                "pki/observer/tls.crt", "pki/observer/token"):
        assert (kit / rel).is_file(), rel
    # the one-file deployment, not a compose file of its own, and no build context: the image is published
    assert sorted(p.name for p in kit.iterdir()) == [".env", "README.md", "config", "data", "deploy", "pki"]
    assert (kit / "deploy/node.yml").read_bytes() == (ROOT / "deploy/node.yml").read_bytes()
    assert [p.name for p in (kit / "data").iterdir()] == ["hospital-b.csv"], "only its own slice"
    assert not (tmp_path / "hospital-a").exists() and not (tmp_path / "directory").exists()
    # no other party's private key, and not the CA key or the directory's signing key
    assert sorted(p.name for p in (kit / "pki").iterdir()) == ["ca.crt", "directory", "hospital-b", "observer"]
    # the directory's public halves only: its document key, and its certificate (this kit pins its TLS key)
    assert sorted(p.name for p in (kit / "pki" / "directory").iterdir()) == ["signing.pub", "tls.crt"]
    # the observer's certificate (pinned) and its ingest token, not its private key
    assert sorted(p.name for p in (kit / "pki" / "observer").iterdir()) == ["tls.crt", "token"]
    assert (kit / "data" / "hospital-b.csv").read_bytes() == (ROOT / "data/slices/hospital-b.csv").read_bytes()

    # `.env` is laid out like deploy/node.env.example: the same variables, a Tailscale and a hotspot block
    env = provision.read_env((kit / ".env").read_text())
    assert set(env) == set(provision.read_env((ROOT / "deploy/node.env.example").read_text()))
    assert env["NODE_ID"] == "hospital-b" and env["NODE_PORT"] == "8002"
    assert env["ADVERTISE_ADDR"] == "hospital-b.tail1234.ts.net:8002"
    assert env["IMAGE_VERSION"] == provision.IMAGE_VERSION and "MEDCHAIN_IMAGE" not in env
    text = (kit / ".env").read_text()
    assert "Tailscale" in text and "#DIRECTORY_URL=https://HUB-HOTSPOT-IP:8100" in text
    assert "#ADVERTISE_ADDR=THIS-LAPTOPS-HOTSPOT-IP:8002" in text

    cfg = kit_config(kit, monkeypatch)
    assert cfg.node_id == "hospital-b" and cfg.display_name == "Hospital B"
    assert cfg.advertise_url == "https://hospital-b.tail1234.ts.net:8002"
    assert cfg.port == 8002 and cfg.host == "0.0.0.0"
    assert cfg.chain == () and cfg.neighbours == (), "the directory places the hospital"
    assert cfg.directory.url == "https://100.101.1.99:8100"
    assert cfg.directory.credential_ref == "file:/pki/hospital-b/credential"
    assert cfg.directory.tls_pin_ref == "file:/pki/directory/tls.crt"
    assert cfg.tls.ca == "/pki/ca.crt" and cfg.signing_key == "/pki/hospital-b/signing.key"
    assert cfg.shared_secret == "" and cfg.data_slice == "/data/hospital-b.csv", "no network secret: TLS pins peers"
    assert cfg.checkpoint_dir == "/data/checkpoints" and cfg.state_dir == "/data"
    assert cfg.image_version == provision.IMAGE_VERSION
    # telemetry is pushed to the observer on the hub (the directory's host by default), pinned, with its token
    assert cfg.observer.url == "https://100.101.1.99:8200"
    assert cfg.observer.token_ref == "file:/pki/observer/token"
    assert cfg.observer.tls_pin_ref == "file:/pki/observer/tls.crt"
    assert {"100.101.1.99", "localhost"} <= sans(kit / "pki/observer/tls.crt")
    repo = load_config(ROOT / "config" / "hospital-b.yaml")
    assert (cfg.engine, cfg.rho, cfg.bits, cfg.training) == (repo.engine, repo.rho, repo.bits, repo.training)
    assert cfg.timing.round_timeout_s == 15, "a real network gets a longer round timeout"
    # config/node.yaml carries the engine only: nothing about where the node runs or its keys
    engine = yaml.safe_load((kit / "config/node.yaml").read_text())
    assert not set(engine) & {"node_id", "port", "advertise_url", "directory", "tls", "shared_secret", "data_slice"}
    # its certificate is for the address its peers use; its signing key pair matches
    assert {"hospital-b.tail1234.ts.net", "localhost", "127.0.0.1"} <= sans(kit / "pki/hospital-b/tls.crt")
    key = load_signing_key(kit / "pki/hospital-b/signing.key")
    assert public_key_b64(key) == public_key_b64(load_public_key(kit / "pki/hospital-b/signing.pub"))

    readme = (kit / "README.md").read_text()
    assert "docker compose --project-directory . -f deploy/node.yml up -d" in readme
    assert "exec node python scripts/preflight.py" in readme and "exec node python -m node.leave" in readme
    assert "X-MedChain-Secret" not in readme and "SHARED_SECRET" not in (kit / ".env").read_text()
    for text in ("https://100.101.1.99:8100", "https://100.101.1.99:8200", "docs/MULTI_LAPTOP.md"):
        assert text in readme
    with zipfile.ZipFile(tmp_path / "hospital-b.zip") as z:
        assert {"hospital-b/README.md", "hospital-b/.env", "hospital-b/deploy/node.yml",
                "hospital-b/pki/hospital-b/signing.key"} <= set(z.namelist())


def test_one_run_provisions_every_hospital_and_the_hub(tmp_path, monkeypatch):
    assert provision.main(["--peers", PEERS, "--directory", DIRECTORY, "--out", str(tmp_path),
                           "--image", "registry.example:5000/medchain-node:1"]) == 0
    ids = ("hospital-a", "hospital-b", "hospital-c")
    cfgs = {n: kit_config(tmp_path / n, monkeypatch) for n in ids}
    assert not any(c.shared_secret for c in cfgs.values()), "with TLS a kit carries no network-wide secret"
    assert cfgs["hospital-c"].port == 9443
    env = provision.read_env((tmp_path / "hospital-a/.env").read_text())
    assert (env["MEDCHAIN_IMAGE"], env["IMAGE_VERSION"]) == ("registry.example:5000/medchain-node", "1")
    creds = {n: (tmp_path / n / "pki" / n / "credential").read_text().strip() for n in ids}
    assert len(set(creds.values())) == 3, "each hospital has its own credential"
    # the directory kit: its allow-list holds only hashes, in placement order
    d = tmp_path / "directory"
    allowed = yaml.safe_load((d / "pki/directory/hospitals.yaml").read_text())
    assert [h["id"] for h in allowed] == list(ids)
    assert all(h["credential_sha256"] == hashlib.sha256(creds[h["id"]].encode()).hexdigest() for h in allowed)
    assert not any((d / "pki" / n).exists() for n in ids), "the directory gets no hospital's private keys"
    dcfg = yaml.safe_load((d / "config/directory.yaml").read_text())
    assert dcfg["port"] == 8100 and dcfg["hospitals_file"] == "/pki/directory/hospitals.yaml"
    # the hub signs join-code hospitals' certificates: its kit, and only its kit, holds the CA key
    assert dcfg["enrollment"]["ca_key"] == "/pki/ca.key" and dcfg["enrollment"]["observer_port"] == 8200
    assert (d / "pki/ca.key").read_bytes() == (tmp_path / ".pki/ca.key").read_bytes()
    assert not any((tmp_path / n / "pki/ca.key").exists() for n in ids)
    assert {"100.101.1.99", "localhost"} <= sans(d / "pki/directory/tls.crt")
    # its hub.env runs deploy/hub.yml: laid out like the example, listening on the hub's Tailscale IP
    hub = provision.read_env((d / "hub.env").read_text())
    assert set(hub) - {"MEDCHAIN_IMAGE"} == set(provision.read_env((ROOT / "deploy/hub.env.example").read_text()))
    assert hub["HUB_KIT"] == str(d.resolve()) and not any("SECRET" in k for k in hub)
    assert (hub["DIRECTORY_PORT"], hub["OBSERVER_PORT"], hub["HUB_BIND_IP"]) == ("8100", "8200", "100.101.1.99")
    assert hub["HUB_ADDRESS"] == "100.101.1.99", "the dashboard's install commands point hospitals here"
    assert "#HUB_BIND_IP=0.0.0.0" in (d / "hub.env").read_text()
    assert not list(d.glob("*.yaml")) and not (d / "source").exists(), "the hub runs deploy/hub.yml from the repo"
    # every kit trusts the same CA and the same directory key
    assert len({(tmp_path / n / "pki/ca.crt").read_bytes() for n in [*ids, "directory"]}) == 1
    assert len({(tmp_path / n / "pki/directory/signing.pub").read_bytes() for n in [*ids, "directory"]}) == 1
    # H4 (the security review): each hospital kit has an observer token of its own, never the network's (only the
    # hub kit holds that, to run the observer), and the directory learns each one's hash for the observer to check
    tokens = {n: (tmp_path / n / "pki/observer/token").read_text().strip() for n in [*ids, "directory"]}
    assert len(set(tokens.values())) == 4 and "" not in tokens.values(), "four different tokens"
    assert tokens["directory"] == (tmp_path / ".pki/observer/token").read_text().strip()
    assert all(h["observer_token_sha256"] == hashlib.sha256(tokens[h["id"]].encode()).hexdigest() for h in allowed)
    assert not any((tmp_path / n / "pki" / n / "observer-token").exists() for n in ids), "one copy, where nodes read it"
    for n in ids:
        readme = (tmp_path / n / "README.md").read_text()
        assert "observer token (`pki/observer/token`)" in readme and f"only as `{n}`" in readme
    # every kit pins one observer key; only the hub kit can run the observer
    assert len({(tmp_path / n / "pki/observer/tls.crt").read_bytes() for n in [*ids, "directory"]}) == 1
    assert (d / "pki/observer/tls.key").is_file() and not (tmp_path / "hospital-a" / "pki/observer/tls.key").exists()


def test_hub_kit_inside_the_repo_is_named_relative_to_it_and_never_listens_everywhere_unasked(tmp_path, monkeypatch,
                                                                                              capsys):
    # a MagicDNS name that does not resolve here (provisioning in a container, or off the tailnet)
    monkeypatch.setattr(provision.socket, "getaddrinfo", lambda *a, **k: (_ for _ in ()).throw(OSError("no such name")))
    out = ROOT / "kits" / f"test-{tmp_path.name}"
    base = ["--peers", PEERS, "--directory", "hub.tail1234.ts.net:8100", "--out", str(out),
            "--hospital", "directory", "--pki", str(tmp_path / "pki")]
    try:
        assert provision.main(base) == 0
        text = (out / "directory/hub.env").read_text()
        hub = provision.read_env(text)
        assert hub["HUB_KIT"] == f"./kits/test-{tmp_path.name}/directory"
        assert hub["HUB_BIND_IP"] == "127.0.0.1", "a name it cannot resolve to a Tailscale IP: this laptop only"
        assert "HUB_BIND_IP=0.0.0.0\n" not in text.replace("#HUB_BIND_IP=0.0.0.0\n", "")
        err = capsys.readouterr().err
        assert "listens on this laptop only (HUB_BIND_IP=127.0.0.1)" in err and "tailscale ip -4" in err
        # a name that resolves to a Tailscale IP (MagicDNS on the organiser's laptop): that address, no warning
        monkeypatch.setattr(provision.socket, "getaddrinfo",
                            lambda *a, **k: [(2, 1, 6, "", ("192.168.1.5", 0)), (2, 1, 6, "", ("100.101.1.99", 0))])
        assert provision.main([*base, "--force"]) == 0
        assert provision.read_env((out / "directory/hub.env").read_text())["HUB_BIND_IP"] == "100.101.1.99"
        assert "warning" not in capsys.readouterr().err
        # --bind-ip wins, and every interface only when asked for in so many words
        for ip in ("100.101.1.98", "0.0.0.0"):
            assert provision.main([*base, "--force", "--bind-ip", ip]) == 0
            assert provision.read_env((out / "directory/hub.env").read_text())["HUB_BIND_IP"] == ip
            assert "warning" not in capsys.readouterr().err
    finally:
        shutil.rmtree(out, ignore_errors=True)


def test_hub_compose_refuses_to_start_without_a_bind_address():
    # deploy/hub.yml publishes the directory and the observer on HUB_BIND_IP: unset, compose stops with a message
    # instead of falling back to every interface
    if not shutil.which("docker") or subprocess.run(["docker", "compose", "version"], capture_output=True).returncode:
        pytest.skip("docker compose is not installed")
    env = {**{k: v for k, v in os.environ.items() if k != "HUB_BIND_IP"}, "HUB_KIT": str(ROOT)}
    cmd = ["docker", "compose", "--project-directory", str(ROOT), "-f", str(ROOT / "deploy/hub.yml"), "config"]
    unset = subprocess.run(cmd, env=env, capture_output=True, text=True)
    assert unset.returncode != 0
    assert "HUB_BIND_IP" in unset.stderr and "tailscale ip -4" in unset.stderr
    given = subprocess.run(cmd, env={**env, "HUB_BIND_IP": "100.64.0.7"}, capture_output=True, text=True)
    assert given.returncode == 0, given.stderr
    assert "100.64.0.7" in given.stdout and "0.0.0.0" not in given.stdout


def test_observer_address_and_token_flags(tmp_path, monkeypatch):
    assert run(tmp_path, "--hospital", "hospital-a", "--observer", "hub.tail1234.ts.net:9200",
               "--observer-token", "tok-1") == 0
    kit = tmp_path / "hospital-a"
    cfg = kit_config(kit, monkeypatch)
    assert cfg.observer.url == "https://hub.tail1234.ts.net:9200"
    own = (kit / "pki/observer/token").read_text().strip()
    assert own and own != "tok-1", "a hospital kit gets its own token, never the network's"
    assert (tmp_path / ".pki/observer/token").read_text().strip() == "tok-1"
    assert "hub.tail1234.ts.net" in sans(kit / "pki/observer/tls.crt")
    # both are kept with the network: a later run without --observer-token reuses them
    assert run(tmp_path / "again", "--hospital", "hospital-a", "--hospital", "hospital-b",
               "--pki", str(tmp_path / ".pki")) == 0
    assert (tmp_path / ".pki/observer/token").read_text().strip() == "tok-1"
    assert (tmp_path / "again/hospital-a/pki/observer/token").read_text().strip() == own
    assert (tmp_path / "again/hospital-b/pki/observer/token").read_text().strip() not in (own, "tok-1")
    assert provision.main(["--peers", PEERS, "--directory", DIRECTORY, "--observer", "http://hub:8200",
                           "--out", str(tmp_path / "bad")]) == 2


def test_upgrading_a_network_from_before_per_hospital_tokens_replaces_the_network_token(tmp_path, capsys):
    """PR 23 review F1: re-provisioning with the same --pki kept the network token that every old kit holds."""
    pki_dir = tmp_path / ".pki"
    (pki_dir / "observer").mkdir(parents=True)
    (pki_dir / "observer" / "token").write_text("old-kits-token\n")  # as an older provision.py left it
    assert run(tmp_path, "--pki", str(pki_dir)) == 0
    new = (pki_dir / "observer" / "token").read_text().strip()
    assert new and new != "old-kits-token"
    assert (tmp_path / "directory/pki/observer/token").read_text().strip() == new, "the hub kit runs with the new one"
    assert "replaced now" in capsys.readouterr().err
    # only once: a later run (another hospital added) keeps it
    assert run(tmp_path / "again", "--hospital", "hospital-a", "--pki", str(pki_dir)) == 0
    assert (pki_dir / "observer" / "token").read_text().strip() == new
    assert "replaced now" not in capsys.readouterr().err


def test_the_node_yml_environment_and_the_example_env_load_as_a_node(monkeypatch):
    """deploy/node.yml + deploy/node.env.example, as Compose would hand them to the node (no files are read)."""
    env = provision.container_env(provision.read_env((ROOT / "deploy/node.env.example").read_text()))
    assert env["TLS_CERT"] == "/pki/hospital-b/tls.crt" and env["DATA_PATH"] == "/data"
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("NODE_CONFIG")  # the kit's config/node.yaml only adds the engine settings
    cfg = load_config()
    assert cfg.advertise_url == "https://hospital-b-laptop.tail1234.ts.net:8002" and cfg.port == 8002
    assert cfg.directory.url == "https://organiser-laptop.tail1234.ts.net:8100" and cfg.observer is not None
    with pytest.raises(ValueError, match="NODE_ID"):
        provision.interpolate("${NODE_ID:?set NODE_ID}", {})


def test_adding_a_hospital_later_reuses_the_network_and_admits_it(tmp_path, monkeypatch):
    assert run(tmp_path) == 0
    ca = (tmp_path / ".pki" / "ca.crt").read_bytes()
    a_key = (tmp_path / ".pki" / "hospital-a" / "signing.key").read_bytes()
    data = tmp_path / "e.csv"
    data.write_bytes((ROOT / "data/slices/hospital-e.csv").read_bytes())
    peers = PEERS + ",hospital-e=10.0.0.5:8105"
    assert provision.main(["--peers", peers, "--directory", DIRECTORY, "--hospital", "hospital-e",
                           "--data", f"hospital-e={data}", "--out", str(tmp_path)]) == 0
    assert (tmp_path / ".pki" / "ca.crt").read_bytes() == ca, "same CA"
    assert (tmp_path / ".pki" / "hospital-a" / "signing.key").read_bytes() == a_key, "nobody else is re-keyed"
    assert (tmp_path / "hospital-e" / "pki" / "ca.crt").read_bytes() == ca
    cfg = kit_config(tmp_path / "hospital-e", monkeypatch)
    assert (cfg.node_id, cfg.port, cfg.engine) == ("hospital-e", 8105, "qgadmm")
    allowed = yaml.safe_load((tmp_path / ".pki" / "directory" / "hospitals.yaml").read_text())
    assert [h["id"] for h in allowed] == ["hospital-a", "hospital-b", "hospital-c", "hospital-e"]
    # a new hospital without a repo config needs a port in its address
    assert provision.main(["--peers", PEERS + ",hospital-z=10.0.0.9", "--directory", DIRECTORY, "--hospital",
                           "hospital-z", "--data", f"hospital-z={data}", "--out", str(tmp_path / "z")]) == 2


def test_a_changed_address_gets_a_new_certificate(tmp_path):
    assert run(tmp_path, "--hospital", "hospital-a") == 0
    moved = PEERS.replace("100.101.1.10", "100.101.1.77")
    assert provision.main(["--peers", moved, "--directory", DIRECTORY, "--hospital", "hospital-a",
                           "--out", str(tmp_path), "--force"]) == 0
    assert "100.101.1.77" in sans(tmp_path / "hospital-a" / "pki/hospital-a/tls.crt")


def test_the_organisers_own_hospital_alone_is_enough_when_join_codes_add_the_rest(tmp_path, monkeypatch):
    assert provision.main(["--peers", "hospital-a=100.101.1.99:8001", "--directory", DIRECTORY,
                           "--out", str(tmp_path)]) == 0
    assert kit_config(tmp_path / "hospital-a", monkeypatch).port == 8001
    d = tmp_path / "directory"
    assert [h["id"] for h in yaml.safe_load((d / "pki/directory/hospitals.yaml").read_text())] == ["hospital-a"]
    assert yaml.safe_load((d / "config/directory.yaml").read_text())["enrollment"]["ca_key"] == "/pki/ca.key"


@pytest.mark.parametrize("peers, extra", [
    (" , ", []),                                                                   # no hospital at all
    ("hospital-a=10.0.0.1:8001,hospital-a=10.0.0.2:8001", []),                    # duplicate id
    ("hospital-a=ftp://10.0.0.1:8001,hospital-b=10.0.0.2:8002", []),              # not https
    ("hospital-a=http://10.0.0.1:8001,hospital-b=10.0.0.2:8002", []),             # plain HTTP is not allowed
    ("hospital-a=10.0.0.1:8001,directory=10.0.0.2:8002", []),                     # reserved name
    ("hospital-a=10.0.0.1:8001,hospital-b=10.0.0.2:8002", ["--hospital", "hospital-c"]),
])
def test_rejects_bad_peer_lists(tmp_path, peers, extra):
    assert provision.main(["--peers", peers, "--directory", DIRECTORY, "--out", str(tmp_path),
                           *extra]) == 2


def test_rejects_a_plain_http_directory(tmp_path):
    assert provision.main(["--peers", PEERS, "--directory", "http://10.0.0.9:8100", "--out", str(tmp_path)]) == 2


def test_refuses_to_overwrite_a_kit_unless_forced(tmp_path):
    assert run(tmp_path, "--hospital", "hospital-a") == 0
    assert run(tmp_path, "--hospital", "hospital-a") == 2
    assert run(tmp_path, "--hospital", "hospital-a", "--force") == 0
