"""Join-code enrollment (node/enroll.py, directory/enroll.py) over real HTTPS, end to end.

A hospital enrolls with a one-time code instead of a kit: it makes its own keys, the
directory issues its certificate and node id, and the kit it writes runs as a node that
registers and joins the chain like any provisioned one.
"""

import hashlib
import time

import httpx
import pytest

import pki
from chain_harness import (ROOT, DirectoryServer, NodeServer, RecordingDatabase, directory_configs, free_ports,
                           wait_until)
from node import control, enroll, wire
from node.pinning import cert_file_pin
from node.trainer import LocalTrainer

ADMIN = "test-admin-token"
CONTROL_KEY = "test-node-control-key"


def write_hub_secrets(folder):
    """The hub's two secrets, as the directory makes them: its admin token, and the key the nodes' control tokens
    are derived from (a directory that finds the admin token without that key takes it for one from an earlier
    release, which sent it to every node, and replaces it)."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "admin_token").write_text(ADMIN + "\n")
    (folder / "node_control_key").write_text(CONTROL_KEY + "\n")


class HubDatabase(RecordingDatabase):
    def __init__(self):
        super().__init__()
        self.keys: dict[str, dict] = {}
        self.removed: list[str] = []

    def member_removed(self, *, node_id):
        self.removed.append(node_id)

    def hospital_forgotten(self, *, node_id):
        self.keys[node_id] = {**self.keys.get(node_id, {}), "observer_token_sha256": None, "enrolled": False}

    def hospital_key(self, **kw):
        self.keys[kw["node_id"]] = {**self.keys.get(kw["node_id"], {}),
                                    **{k: v for k, v in kw.items() if v is not None}}


class Hub:
    """A directory that takes join codes, beside one kit hospital (hospital-a)."""

    def __init__(self, tmp_path, monkeypatch, demo_data: bool = True):
        self.tmp = tmp_path
        self.dir_cfg, self.cfgs = directory_configs(tmp_path, ["hospital-a"], rho=5.0)
        self.pki = tmp_path / "pki"
        pki.ensure_identity(self.pki, "observer", ["127.0.0.1", "localhost"], credential=False)
        self.dir_cfg.write_text(self.dir_cfg.read_text() + f"""admin_token_file: {tmp_path / 'hub' / 'admin_token'}
enrollment:
  ca_cert: {self.pki / 'ca.crt'}
  ca_key: {self.pki / 'ca.key'}
  observer_cert: {self.pki / 'observer' / 'tls.crt'}
  observer_port: 8200
  demo_data: {'true' if demo_data else 'false'}
  slices_dir: {ROOT / 'data' / 'slices'}
  node_template: {ROOT / 'config' / 'hospital-a.yaml'}
""")
        write_hub_secrets(tmp_path / "hub")
        self.db = HubDatabase()
        self.directory = DirectoryServer(self.dir_cfg, database=self.db).start()
        self.hub = f"127.0.0.1:{self.directory.cfg.port}"
        self.nodes: list[NodeServer] = []

    def admin(self, method: str, path: str, token: str = ADMIN, **kw) -> httpx.Response:
        return httpx.request(method, f"{self.directory.url}{path}", headers={"Authorization": f"Bearer {token}"},
                             verify=str(self.pki / "ca.crt"), timeout=10, **kw)

    def code(self, **kw) -> str:
        r = self.admin("POST", "/admin/join-codes", json={"created_by": "admin", **kw})
        assert r.status_code == 200, r.text
        return r.json()["code"]

    def stop(self):
        for s in [*self.nodes, self.directory]:
            s.stop(abrupt=True)


@pytest.fixture
def hub(tmp_path, monkeypatch):
    h = Hub(tmp_path, monkeypatch)
    yield h
    h.stop()


def kit_env(monkeypatch, kit):
    """Run an enrolled kit outside Docker: deploy/node.yml's container paths, mapped onto the kit (like make node-native)."""
    env = {k: v for k, v in (line.split("=", 1) for line in (kit / ".env").read_text().splitlines()
                             if line and not line.startswith("#"))}
    node_id = env["NODE_ID"]
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    for k, v in {"NODE_CONFIG": kit / "config" / "node.yaml", "DATA_PATH": kit / "data",
                 "TLS_CERT": kit / "pki" / node_id / "tls.crt", "TLS_KEY": kit / "pki" / node_id / "tls.key",
                 "TLS_CA": kit / "pki" / "ca.crt", "SIGNING_KEY": kit / "pki" / node_id / "signing.key",
                 "DIRECTORY_CREDENTIAL_FILE": kit / "pki" / node_id / "credential",
                 "DIRECTORY_PUBLIC_KEY": f"file:{kit / 'pki' / 'directory' / 'signing.pub'}",
                 "DIRECTORY_TLS_PIN": f"file:{kit / 'pki' / 'directory' / 'tls.crt'}",
                 "OBSERVER_URL": ""}.items():
        monkeypatch.setenv(k, str(v))
    return node_id


def test_codes_are_normalized_and_only_their_hash_identifies_them():
    code = enroll.new_code()
    assert len(code) == 24 and code.count("-") == 4
    messy = " " + code.lower().replace("-", " ") + " "
    assert enroll.normalize_code(messy) == code.replace("-", "")
    assert enroll.code_id(messy) == code[:4] and enroll.code_key(messy) == enroll.code_key(code)
    for bad in ("ABCD-EFGH", code[:-1] + "0", code[:-1] + "O"):
        with pytest.raises(ValueError):
            enroll.normalize_code(bad)
    body = {"a": 1, "b": "x"}
    tag = enroll.mac(enroll.code_key(code), "response", body)
    assert enroll.check_mac(enroll.code_key(code), "response", body, tag)
    assert not enroll.check_mac(enroll.code_key(code), "response", {**body, "b": "y"}, tag), "a changed answer"
    assert not enroll.check_mac(enroll.code_key(code), "request", body, tag), "the other direction"
    assert not enroll.check_mac(enroll.code_key(enroll.new_code()), "response", body, tag), "another code"


def test_a_hospital_enrolls_with_a_join_code_and_joins_the_chain(hub, tmp_path, monkeypatch):
    code = hub.code(data_slice="hospital-d.csv")
    stored = hub.directory.store.code(enroll.code_id(code))
    assert stored[1] == enroll.code_key(code) and code not in str(stored), "only the code's hash is stored"
    (port,) = free_ports(1)
    kit = tmp_path / "kit"
    assert enroll.main(["--hub", hub.hub, "--name", "  St  Mary's   Leeds ", "--code", code, "--advertise", "127.0.0.1",
                        "--port", str(port), "--out", str(kit), "--host-name", "ALEX-LAPTOP",
                        "--host-os", "Microsoft Windows 11 Home  10.0.22631", "--tailscale-device", "alex-laptop"]) == 0
    env = (kit / ".env").read_text()
    assert "MEDCHAIN_HOST_NAME=ALEX-LAPTOP\n" in env and "MEDCHAIN_HOST_OS=Microsoft Windows 11 Home 10.0.22631\n" in env
    assert "MEDCHAIN_HOST_BOOTED_AT" not in env
    hub.nodes.append(NodeServer(hub.cfgs["hospital-a"]).start())  # a kit hospital, before the kit's env is set

    node_id = kit_env(monkeypatch, kit)
    record = hub.directory.store.enrolled()[0]
    assert (record["node_id"], record["display_name"], record["data_slice"]) == (node_id, "St Mary's Leeds",
                                                                                  "hospital-d.csv")
    assert node_id.startswith("st-mary-s-leeds-") and len(node_id) == len("st-mary-s-leeds-") + 4
    # its own keys: the hub has only the public halves and hashes
    assert record["tls_pin"] == cert_file_pin(kit / "pki" / node_id / "tls.crt")
    assert record["signing_public_key"] == (kit / "pki" / node_id / "signing.pub").read_text().strip()
    credential = (kit / "pki" / node_id / "credential").read_text().strip()
    assert record["credential_sha256"] == hashlib.sha256(credential.encode()).hexdigest()
    token = (kit / "pki" / "observer" / "token").read_text().strip()
    assert record["observer_token_sha256"] == hashlib.sha256(token.encode()).hexdigest()
    assert hub.db.keys[node_id]["observer_token_sha256"] == record["observer_token_sha256"]
    # the kit pins what the hub has, and is laid out like a provisioned one
    assert cert_file_pin(kit / "pki" / "directory" / "tls.crt") == cert_file_pin(hub.pki / "directory" / "tls.crt")
    assert (kit / "pki" / "observer" / "tls.crt").read_text() == (hub.pki / "observer" / "tls.crt").read_text()
    assert (kit / "data" / f"{node_id}.csv").read_text() == (ROOT / "data" / "slices" / "hospital-d.csv").read_text()
    assert (kit / "deploy" / "node.yml").is_file()
    # it never gets the network's shared secret: its peers know it by its pinned certificate
    assert "SHARED_SECRET" not in (kit / ".env").read_text() and not (kit / "pki" / "network").exists()
    wait_until(lambda: hub.db.events("enrolled"), 5, "the enrollment in the audit log")

    # it runs as a node: registers with its credential and keys, and joins the kit hospital's chain; registering
    # writes its own observer token's hash again, so a lost /enroll write (or a reset Postgres) heals itself
    hub.db.keys.pop(node_id)
    node = NodeServer(kit / "config" / "node.yaml").start()
    hub.nodes.append(node)
    wait_until(lambda: node.status()["chain"] == ["hospital-a", node_id], 20, "both hospitals in the chain")
    wait_until(lambda: hub.db.keys.get(node_id, {}).get("observer_token_sha256") == record["observer_token_sha256"],
               5, "the token hash re-synced at registration")
    assert hub.db.keys[node_id]["enrolled"] is True
    assert node.status()["display_name"] == "St Mary's Leeds"
    assert node.status()["patients"] == 62  # hospital-d.csv
    # registering taught it the dashboard's credential on this node (its own control token), as a hash only
    # (the directory's push can put it in the chain before its registration answer, which carries the hash, lands)
    own = control.token(CONTROL_KEY, node_id)

    def model_with_own():
        return httpx.get(f"{node.url}/model", headers={wire.H_ADMIN: own}, verify=node.verify, timeout=10)

    wait_until(lambda: model_with_own().status_code == 200, 10, "the node to learn the dashboard's credential")
    model = model_with_own()
    assert model.status_code == 200 and model.json()["node_id"] == node_id, model.text
    for other in ("nope", ADMIN, control.token(CONTROL_KEY, "hospital-a")):
        assert httpx.get(f"{node.url}/model", headers={wire.H_ADMIN: other}, verify=node.verify,
                         timeout=10).status_code == 401
    kept = (kit / "data" / "admin_token.sha256").read_text().strip()
    assert kept == hashlib.sha256(own.encode()).hexdigest()
    assert not {own, ADMIN, CONTROL_KEY} & {p.read_text(errors="ignore").strip() for p in kit.rglob("*") if p.is_file()}

    # running it again changes nothing
    assert enroll.main(["--hub", hub.hub, "--name", "x", "--code", code, "--advertise", "127.0.0.1",
                        "--out", str(kit)]) == 0
    assert len(hub.directory.store.enrolled()) == 1


def test_a_join_code_works_once_and_every_refusal_is_audited(hub):
    code = hub.code()
    enroll.request_enrollment(hub.hub, "Hospital One", code, ["127.0.0.1"], enroll.Keys.generate())
    with pytest.raises(enroll.EnrollError, match="has been used"):
        enroll.request_enrollment(hub.hub, "Hospital Two", code, ["127.0.0.1"], enroll.Keys.generate())

    revoked = hub.code()
    assert hub.admin("POST", f"/admin/join-codes/{enroll.code_id(revoked)}/revoke", json={}).status_code == 200
    with pytest.raises(enroll.EnrollError, match="has been revoked"):
        enroll.request_enrollment(hub.hub, "Hospital Three", revoked, ["127.0.0.1"], enroll.Keys.generate())

    expired = hub.code(ttl_minutes=1)
    with hub.directory.store._lock:
        hub.directory.store._conn.execute("UPDATE join_codes SET expires_at = ? WHERE code_id = ?",
                                          (time.time() - 1, enroll.code_id(expired)))
    with pytest.raises(enroll.EnrollError, match="has expired"):
        enroll.request_enrollment(hub.hub, "Hospital Four", expired, ["127.0.0.1"], enroll.Keys.generate())

    with pytest.raises(enroll.EnrollError, match="unknown join code"):
        enroll.request_enrollment(hub.hub, "Hospital Five", enroll.new_code(), ["127.0.0.1"], enroll.Keys.generate())

    # the right id with the wrong secret: refused, and five of those revoke the code
    target = hub.code()
    wrong = target[:5] + ("B" if target[5] != "B" else "C") + target[6:]
    for i in range(5):
        with pytest.raises(enroll.EnrollError, match="join code is wrong"):
            enroll.request_enrollment(hub.hub, "Guesser", wrong, ["127.0.0.1"], enroll.Keys.generate())
    with pytest.raises(enroll.EnrollError, match="has been revoked"):
        enroll.request_enrollment(hub.hub, "Hospital Six", target, ["127.0.0.1"], enroll.Keys.generate())

    states = {c["code_id"]: c["state"] for c in hub.admin("GET", "/admin/join-codes").json()["codes"]}
    assert states[enroll.code_id(code)] == "used" and states[enroll.code_id(target)] == "revoked"
    wait_until(lambda: len(hub.db.events("enroll_rejected")) == 10, 5, "every refusal in the audit log")
    assert {a["detail"]["display_name"] for a in hub.db.events("enroll_rejected")} >= {"Hospital Two", "Guesser"}
    assert len(hub.db.events("join_code_created")) == 4 and len(hub.db.events("join_code_revoked")) == 1


def test_the_admin_api_needs_the_hubs_admin_token(hub):
    assert hub.admin("POST", "/admin/join-codes", token="nope", json={}).status_code == 401
    assert httpx.get(f"{hub.directory.url}/admin/join-codes", verify=str(hub.pki / "ca.crt")).status_code == 401
    listing = hub.admin("GET", "/admin/join-codes").json()
    assert "hospital-a.csv" in listing["slices"] and listing["ttl_minutes"] == 240  # 4 hours: the first download
    # the install scripts read how long a code lasts from the hub's public /health, before asking for one
    health = httpx.get(f"{hub.directory.url}/health", verify=str(hub.pki / "ca.crt")).json()
    assert health == {"status": "ok", "service": "directory", "code_ttl_minutes": 240}
    assert hub.admin("POST", "/admin/join-codes", json={"data_slice": "../config/directory.yaml"}).status_code == 400


def test_an_enrolled_hospital_must_register_with_the_keys_it_enrolled_with(hub, tmp_path, monkeypatch):
    kit = tmp_path / "kit"
    (port,) = free_ports(1)
    assert enroll.main(["--hub", hub.hub, "--name", "Rekeyed", "--code", hub.code(), "--advertise", "127.0.0.1",
                        "--port", str(port), "--out", str(kit)]) == 0
    node_id = kit_env(monkeypatch, kit)
    # someone with the credential but another signing key
    pki.ensure_identity(tmp_path / "other", "x", ["127.0.0.1"], credential=False)
    monkeypatch.setenv("SIGNING_KEY", str(tmp_path / "other" / "x" / "signing.key"))
    node = NodeServer(kit / "config" / "node.yaml").start()
    hub.nodes.append(node)
    wait_until(lambda: any(e["event"] == "auth_failed" and e["node_id"] == node_id
                           for e in hub.directory.store.events()), 10, "the registration refused")
    assert not node.status()["in_chain"]


def test_the_hub_must_prove_it_issued_the_code(hub, monkeypatch):
    """An answer that does not carry the code's HMAC (someone else answering at the hub's address) is refused."""
    real = enroll.post_enroll

    def tampered(host, port, body, timeout):
        status, answer, pin = real(host, port, body, timeout)
        answer["observer"]["port"] = 9999
        return status, answer, pin

    monkeypatch.setattr(enroll, "post_enroll", tampered)
    with pytest.raises(enroll.EnrollError, match="not from the hub"):
        enroll.request_enrollment(hub.hub, "Hospital", hub.code(), ["127.0.0.1"], enroll.Keys.generate())


def test_display_names_are_free_text_but_never_shared_and_ids_stay_stable(hub, tmp_path, monkeypatch):
    from directory.enroll import name_key, slug

    assert slug("  Hôpital Saint-Éloi (Paris) ") == "hopital-saint-eloi-p"
    assert slug("医院") == "hospital" and name_key("St  MARY'S") == name_key("st mary's")
    hub.nodes.append(NodeServer(hub.cfgs["hospital-a"]).start())  # no display_name in its config: "hospital-a"
    wait_until(lambda: hub.nodes[0].status()["in_chain"], 20, "hospital-a registered")

    code = hub.code()
    # the error quotes the name the other hospital goes by, not the one typed
    with pytest.raises(enroll.EnrollError, match=r"\(hospital-a\) is already called 'hospital-a'"):
        enroll.request_enrollment(hub.hub, "HOSPITAL-A", code, ["127.0.0.1"], enroll.Keys.generate())
    first = enroll.request_enrollment(hub.hub, "Leeds General", code, ["127.0.0.1"], enroll.Keys.generate())
    with pytest.raises(enroll.EnrollError, match=r"already called 'Leeds General'"):
        enroll.request_enrollment(hub.hub, "LEEDS general", hub.code(), ["127.0.0.1"], enroll.Keys.generate())
    second = enroll.request_enrollment(hub.hub, "Leeds General 2", hub.code(), ["127.0.0.1"], enroll.Keys.generate())
    assert first["node_id"] != second["node_id"] and first["node_id"].startswith("leeds-general-")

    # the name it enrolled with is the one the chain shows, whatever its node's config says
    kit = tmp_path / "kit"
    (port,) = free_ports(1)
    assert enroll.main(["--hub", hub.hub, "--name", "Royal Infirmary", "--code", hub.code(), "--advertise",
                        "127.0.0.1", "--port", str(port), "--out", str(kit)]) == 0
    node_id = kit_env(monkeypatch, kit)
    config = kit / "config" / "node.yaml"
    config.write_text(config.read_text().replace("display_name: Royal Infirmary", "display_name: hospital-a"))
    node = NodeServer(config).start()
    hub.nodes.append(node)
    wait_until(lambda: node_id in hub.nodes[0].status()["chain"], 20, "the enrolled node in the chain")
    assert hub.directory.store.latest().members[node_id].display_name == "Royal Infirmary"
    wait_until(lambda: hub.db.keys.get(node_id, {}).get("display_name") == "Royal Infirmary", 5, "its key record")


def test_forgetting_an_abandoned_enrollment_frees_its_name(hub):
    """An install that enrolled but never started still holds its name until the organiser forgets it."""
    ghost = enroll.request_enrollment(hub.hub, "St Mary's Leeds", hub.code(), ["127.0.0.1"], enroll.Keys.generate())
    with pytest.raises(enroll.EnrollError, match="already called"):
        enroll.request_enrollment(hub.hub, "St Mary's Leeds", hub.code(), ["127.0.0.1"], enroll.Keys.generate())
    assert hub.admin("POST", f"/admin/members/{ghost['node_id']}/remove", token="nope", json={}).status_code == 401
    out = hub.admin("POST", f"/admin/members/{ghost['node_id']}/remove", json={"removed_by": "admin"}).json()
    assert (out["removed_from_chain"], out["forgotten"]) == (False, True)
    wait_until(lambda: hub.db.keys.get(ghost["node_id"], {}).get("enrolled") is False, 5, "its token revoked")
    assert hub.db.keys[ghost["node_id"]]["observer_token_sha256"] is None
    again = enroll.request_enrollment(hub.hub, "St Mary's Leeds", hub.code(), ["127.0.0.1"], enroll.Keys.generate())
    assert again["node_id"] != ghost["node_id"]
    assert hub.admin("POST", "/admin/members/no-such-hospital/remove", json={}).status_code == 404
    wait_until(lambda: hub.db.removed == [ghost["node_id"]], 5, "its nodes row out of the chain")
    # a refused removal (wrong token, unknown hospital) takes no one out of the model gate's set
    assert hub.db.removed == [ghost["node_id"]]
    wait_until(lambda: hub.db.events("member_removed"), 5, "the removal in the audit log")


def test_forgetting_an_enrolled_hospital_also_drops_its_leave(hub):
    """The directory keeps a leave until the hospital rejoins; once the organiser forgets an enrolled hospital its
    credential is dead, so its leave record goes with it (nothing is left to rejoin)."""
    gone = enroll.request_enrollment(hub.hub, "Hillside", hub.code(), ["127.0.0.1"], enroll.Keys.generate())
    hub.directory.store.mark_left(gone["node_id"], 1)
    assert hub.directory.store.departure(gone["node_id"])
    out = hub.admin("POST", f"/admin/members/{gone['node_id']}/remove", json={"removed_by": "admin"}).json()
    assert out["forgotten"]
    assert hub.directory.store.departure(gone["node_id"]) is None


def test_removing_an_enrolled_hospital_from_a_two_hospital_chain_frees_its_name(hub, tmp_path, monkeypatch):
    """The friend's laptop dies after it joined: the organiser forgets it, and the name can be enrolled again."""
    hub.nodes.append(NodeServer(hub.cfgs["hospital-a"]).start())
    kit = tmp_path / "kit"
    (port,) = free_ports(1)
    assert enroll.main(["--hub", hub.hub, "--name", "St Mary's Leeds", "--code", hub.code(), "--advertise",
                        "127.0.0.1", "--port", str(port), "--out", str(kit)]) == 0
    node_id = kit_env(monkeypatch, kit)
    friend = NodeServer(kit / "config" / "node.yaml").start()
    hub.nodes.append(friend)
    wait_until(lambda: hub.nodes[0].status()["chain"] == ["hospital-a", node_id], 20, "a two-hospital chain")
    friend.stop(abrupt=True)
    hub.nodes.remove(friend)

    out = hub.admin("POST", f"/admin/members/{node_id}/remove", json={"removed_by": "admin"})
    assert out.status_code == 200, out.text
    assert (out.json()["removed_from_chain"], out.json()["forgotten"]) == (True, True)
    wait_until(lambda: hub.nodes[0].status()["chain"] == ["hospital-a"], 20, "hospital-a left alone")
    wait_until(lambda: hub.db.keys.get(node_id, {}).get("enrolled") is False, 5, "its token revoked")
    # its observer row leaves the chain, so the dashboard's model gate stops waiting on a hospital that is gone
    wait_until(lambda: hub.db.removed == [node_id], 5, "its nodes row out of the chain")
    again = enroll.request_enrollment(hub.hub, "St Mary's Leeds", hub.code(), ["127.0.0.1"], enroll.Keys.generate())
    assert again["node_id"] != node_id
    # a kit hospital's name stays taken, from the documents, even when it is not running
    with pytest.raises(enroll.EnrollError, match=r"\(hospital-a\) is already called"):
        enroll.request_enrollment(hub.hub, "Hospital-A", hub.code(), ["127.0.0.1"], enroll.Keys.generate())


def test_what_a_hospital_sees_from_the_dashboard_opens_neither_the_directory_nor_another_node(tmp_path):
    """C1: whatever the dashboard sends a node (X-MedChain-Admin) its operator can log. That node's control token
    must open that node alone: not the directory's admin API (join codes, removals), and not another hospital. The
    hub's admin token itself, which a member could have kept from an earlier release, opens no node."""
    dir_cfg, cfgs = directory_configs(tmp_path, ["hospital-a", "hospital-b"], engine="gossip")
    dir_cfg.write_text(dir_cfg.read_text() + f"admin_token_file: {tmp_path / 'admin_token'}\n")
    write_hub_secrets(tmp_path)
    directory = DirectoryServer(dir_cfg).start()
    nodes = {n: NodeServer(cfgs[n]).start() for n in cfgs}

    def model(node: str, token: str) -> int:
        return httpx.get(f"{nodes[node].url}/model", headers={wire.H_ADMIN: token}, verify=nodes[node].verify,
                         timeout=10).status_code

    def directory_admin(token: str) -> int:
        return httpx.post(f"{directory.url}/admin/members/hospital-b/remove", json={},
                          headers={"Authorization": f"Bearer {token}"}, verify=directory.verify,
                          timeout=10).status_code

    try:
        wait_until(lambda: nodes["hospital-a"].status()["chain"] == ["hospital-a", "hospital-b"], 20, "both placed")
        seen_by_a = control.token(CONTROL_KEY, "hospital-a")  # what hospital-a's node receives from the dashboard
        assert model("hospital-a", seen_by_a) == 200
        assert model("hospital-b", seen_by_a) == 401, "hospital-a's token opens hospital-b"
        assert directory_admin(seen_by_a) == 401, "hospital-a's token is the organiser's credential"
        pause = httpx.post(f"{nodes['hospital-b'].url}/round/pause", json={}, headers={wire.H_ADMIN: seen_by_a},
                           verify=nodes["hospital-b"].verify, timeout=10)
        assert pause.status_code in (401, 403), pause.text
        for node in nodes:
            assert model(node, ADMIN) == 401, f"{node} takes the hub's admin token"
        assert model("hospital-b", control.token(CONTROL_KEY, "hospital-b")) == 200
        assert directory_admin(ADMIN) == 200  # the organiser's credential still works where it belongs
    finally:
        for n in [*nodes.values(), directory]:
            n.stop(abrupt=True)


def test_a_hub_upgraded_from_a_release_that_leaked_its_admin_token_replaces_it(tmp_path):
    """Earlier releases sent the hub's admin token to every node, so on a hub that has one but no node control key
    yet any member may hold it: the directory replaces it as it makes the key."""
    dir_cfg, _ = directory_configs(tmp_path, ["hospital-a"])
    dir_cfg.write_text(dir_cfg.read_text() + f"admin_token_file: {tmp_path / 'admin_token'}\n")
    (tmp_path / "admin_token").write_text(ADMIN + "\n")  # no node_control_key: an earlier release's hub
    directory = DirectoryServer(dir_cfg).start()
    try:
        fresh = (tmp_path / "admin_token").read_text().strip()
        key = (tmp_path / "node_control_key").read_text().strip()
        assert fresh and fresh != ADMIN and key and key != fresh

        def remove(token: str) -> int:
            return httpx.post(f"{directory.url}/admin/members/hospital-a/remove", json={},
                              headers={"Authorization": f"Bearer {token}"}, verify=directory.verify,
                              timeout=10).status_code

        assert remove(ADMIN) == 401
        assert remove(fresh) == 404  # let in: no hospital-a is running to remove
    finally:
        directory.stop(abrupt=True)
    # a restart keeps both
    directory = DirectoryServer(dir_cfg).start()
    directory.stop(abrupt=True)
    assert (tmp_path / "admin_token").read_text().strip() == fresh
    assert (tmp_path / "node_control_key").read_text().strip() == key


def test_the_organiser_removes_a_hospital_that_is_gone_and_its_neighbours_bridge(tmp_path):
    dir_cfg, cfgs = directory_configs(tmp_path, ["hospital-a", "hospital-b", "hospital-c"], engine="gossip")
    dir_cfg.write_text(dir_cfg.read_text() + f"admin_token_file: {tmp_path / 'admin_token'}\n")
    write_hub_secrets(tmp_path)
    directory = DirectoryServer(dir_cfg).start()
    nodes = {n: NodeServer(cfgs[n]).start() for n in cfgs}
    try:
        wait_until(lambda: nodes["hospital-a"].status()["chain"] == ["hospital-a", "hospital-b", "hospital-c"], 20,
                   "all three placed")
        nodes.pop("hospital-b").stop(abrupt=True)  # its laptop goes off: it can never call /leave
        r = httpx.post(f"{directory.url}/admin/members/hospital-b/remove", json={"removed_by": "admin"},
                       headers={"Authorization": f"Bearer {ADMIN}"}, verify=directory.verify, timeout=15)
        assert r.status_code == 200 and r.json()["removed_from_chain"] and not r.json()["forgotten"], r.text
        assert r.json()["told"]["hospital-b"].startswith("unreachable")
        wait_until(lambda: nodes["hospital-a"].status()["chain"] == ["hospital-a", "hospital-c"] ==
                   nodes["hospital-c"].status()["chain"], 20, "a and c bridged")
        # the organiser may leave a hospital alone in the chain: it stays up, but cannot start a run on its own
        r = httpx.post(f"{directory.url}/admin/members/hospital-c/remove", json={},
                       headers={"Authorization": f"Bearer {ADMIN}"}, verify=directory.verify, timeout=15)
        assert r.status_code == 200 and r.json()["removed_from_chain"], r.text
        wait_until(lambda: nodes["hospital-a"].status()["chain"] == ["hospital-a"], 20, "a alone")
        r = nodes["hospital-a"].post("/round/start", json={})
        assert r.status_code == 409 and "alone" in r.json()["detail"], r.text
        assert nodes["hospital-a"].status()["run_state"] == "idle"
    finally:
        for n in [*nodes.values(), directory]:
            n.stop(abrupt=True)


def test_the_organiser_asks_a_running_hospital_to_leave_through_the_directory(tmp_path):
    """A node takes /membership/leave only from itself or from the directory: the organiser's request is relayed
    by the directory, with its pinned certificate, and needs the hub's admin token."""
    dir_cfg, cfgs = directory_configs(tmp_path, ["hospital-a", "hospital-b", "hospital-c"], engine="gossip")
    dir_cfg.write_text(dir_cfg.read_text() + f"admin_token_file: {tmp_path / 'admin_token'}\n")
    write_hub_secrets(tmp_path)
    directory = DirectoryServer(dir_cfg).start()
    nodes = {n: NodeServer(cfgs[n]).start() for n in cfgs}
    url = f"{directory.url}/admin/members/hospital-b/leave"
    try:
        wait_until(lambda: nodes["hospital-a"].status()["chain"] == ["hospital-a", "hospital-b", "hospital-c"], 20,
                   "all three placed")
        assert httpx.post(url, json={}, verify=directory.verify, timeout=15).status_code == 401
        r = httpx.post(url, json={"removed_by": "admin"}, headers={"Authorization": f"Bearer {ADMIN}"},
                       verify=directory.verify, timeout=30)
        assert r.status_code == 200 and r.json()["chain"] == ["hospital-a", "hospital-c"], r.text
        wait_until(lambda: nodes["hospital-a"].status()["chain"] == ["hospital-a", "hospital-c"] ==
                   nodes["hospital-c"].status()["chain"], 20, "a and c bridged")
        assert [e for e in directory.store.events() if e["event"] == "leave_relayed"]
        r = httpx.post(url, json={}, headers={"Authorization": f"Bearer {ADMIN}"}, verify=directory.verify, timeout=15)
        assert r.status_code == 404, "no longer in the chain"
    finally:
        for n in [*nodes.values(), directory]:
            n.stop(abrupt=True)


def test_a_hub_made_before_join_codes_says_how_to_upgrade(tmp_path):
    dir_cfg, _ = directory_configs(tmp_path, ["hospital-a"])
    dir_cfg.write_text(dir_cfg.read_text() + f"admin_token_file: {tmp_path / 'admin_token'}\n")
    write_hub_secrets(tmp_path)
    directory = DirectoryServer(dir_cfg).start()
    try:
        r = httpx.get(f"{directory.url}/admin/join-codes", headers={"Authorization": f"Bearer {ADMIN}"},
                      verify=directory.verify, timeout=10)
        assert r.status_code == 503
        assert "made before join codes" in r.json()["detail"] and "provision.py" in r.json()["detail"]
    finally:
        directory.stop(abrupt=True)


def test_a_removed_hospital_learns_it_was_removed(hub, tmp_path, monkeypatch):
    """The installer asks node.registered after starting the node: a forgotten hospital is refused, not "Done"."""
    from node import registered

    kit = tmp_path / "kit"
    (port,) = free_ports(1)
    hub.nodes.append(NodeServer(hub.cfgs["hospital-a"]).start())
    assert enroll.main(["--hub", hub.hub, "--name", "Riverside", "--code", hub.code(), "--advertise", "127.0.0.1",
                        "--port", str(port), "--out", str(kit)]) == 0
    node_id = kit_env(monkeypatch, kit)
    node = NodeServer(kit / "config" / "node.yaml").start()
    wait_until(lambda: registered.check()[0] == 0, 20, "registered")
    assert hub.admin("POST", f"/admin/members/{node_id}/remove", json={}).json()["forgotten"]
    node.stop(abrupt=True)
    node = NodeServer(kit / "config" / "node.yaml").start()  # the laptop comes back (a reboot, a re-run)
    hub.nodes.append(node)
    code, line = wait_until(lambda: (lambda c: c if c[0] == registered.REFUSED else None)(registered.check()), 20,
                            "refused")
    assert "not a hospital this directory knows" in line
    assert node.status()["registration"]["state"] == "refused"


def test_a_kit_hospitals_own_observer_token_hash_reaches_the_observer_when_it_registers(hub):
    """H4: a kit hospital has an observer token of its own (scripts/provision.py), like an enrolled one; the directory
    puts its hash from hospitals.yaml in hospital_keys, where the observer looks tokens up."""
    token = "hospital-a-own-observer-token"
    (hub.pki / "hospital-a" / pki.OBSERVER_TOKEN).write_text(token + "\n")
    pki.write_hospitals(hub.pki, "directory", ["hospital-a"])
    node = NodeServer(hub.cfgs["hospital-a"]).start()
    hub.nodes.append(node)
    want = hashlib.sha256(token.encode()).hexdigest()
    wait_until(lambda: hub.db.keys.get("hospital-a", {}).get("observer_token_sha256") == want, 20,
               "the kit hospital's token hash on record")
    assert hub.db.keys["hospital-a"]["enrolled"] is False


def test_a_hub_without_demo_data_hands_out_no_patient_rows(tmp_path, monkeypatch):
    """A real hub (demo_data off): the kit gets no CSV, the hospital brings its own export, and the node trains on it
    through a mapping from its own column names and codes."""
    hub = Hub(tmp_path, monkeypatch, demo_data=False)
    try:
        listing = hub.admin("GET", "/admin/join-codes").json()
        assert listing["demo_data"] is False and listing["slices"] == []
        r = hub.admin("POST", "/admin/join-codes", json={"data_slice": "hospital-a.csv"})
        assert r.status_code == 400 and "brings its own" in r.json()["detail"] and "demo_data" in r.json()["detail"]
        kit = tmp_path / "kit"
        (port,) = free_ports(1)
        assert enroll.main(["--hub", hub.hub, "--name", "Own Data", "--code", hub.code(), "--advertise", "127.0.0.1",
                            "--port", str(port), "--out", str(kit)]) == 0
        hub.nodes.append(NodeServer(hub.cfgs["hospital-a"]).start())  # a kit hospital, before the kit's env is set
        node_id = kit_env(monkeypatch, kit)
        assert list((kit / "data").iterdir()) == [] and "node.data validate" in (kit / "README.md").read_text()
        assert hub.directory.store.enrolled()[0]["data_slice"] == ""
        # the hospital's export, in its own names and codes, plus the mapping its data steward wrote
        rows = (ROOT / "data" / "slices" / "hospital-b.csv").read_text().splitlines()
        renamed = rows[0].replace("age", "AgeYears").replace("sex", "Sex") + "\n" + "\n".join(
            ",".join("M" if i == 1 and v == "1" else "F" if i == 1 else v for i, v in enumerate(line.split(",")))
            for line in rows[1:])
        (kit / "data" / f"{node_id}.csv").write_text(renamed + "\n")
        (kit / "data" / "mapping.yaml").write_text("columns: {age: AgeYears, sex: Sex}\nvalues: {sex: {M: 1, F: 0}}\n")
        monkeypatch.setenv("DATA_MAPPING", str(kit / "data" / "mapping.yaml"))
        node = NodeServer(kit / "config" / "node.yaml").start()
        hub.nodes.append(node)
        wait_until(lambda: node.status()["chain"] == ["hospital-a", node_id], 20, "both hospitals in the chain")
        assert node.status()["patients"] == 294  # every row of its own export, read through the mapping
        assert node.status()["skipped_rows"] == 0
        assert node.status()["model_spec_detail"]["schema"].startswith("uci-heart-v1:")
        # an older client reads answer["data_slice"]["name"] and ["csv"] unconditionally: the field keeps that shape
        answer = enroll.request_enrollment(hub.hub, "Old Client", hub.code(), ["127.0.0.1"], enroll.Keys.generate())
        assert answer["data_slice"] == {"name": "", "csv": ""} and enroll.slice_name(answer) is None
        old_kit_csv = tmp_path / "old.csv"
        old_kit_csv.write_text(answer["data_slice"]["csv"])  # what the older client writes
        with pytest.raises(ValueError, match="empty file"):  # and an upgraded node refuses it, naming the file
            LocalTrainer(old_kit_csv, test_fraction=0.25, seed=7, learning_rate=0.005, local_epochs=2)
    finally:
        hub.stop()


@pytest.mark.parametrize("value", ["false", "true", "no", "0", 0, 1, "off"])
def test_demo_data_must_be_an_unquoted_boolean(value):
    """The privacy switch fails closed: a quoted "false" must not read as on."""
    from directory.enroll import EnrollmentConfig
    base = {"ca_cert": "a", "ca_key": "b", "observer_cert": "c", "node_template": "d", "slices_dir": "slices"}
    with pytest.raises(ValueError, match="demo_data must be true or false"):
        EnrollmentConfig.from_yaml({**base, "demo_data": value})
    assert EnrollmentConfig.from_yaml({**base, "demo_data": False}).demo_data is False
    assert EnrollmentConfig.from_yaml({**base, "demo_data": True}).demo_data is True
    assert EnrollmentConfig.from_yaml(dict(base)).demo_data is False


def test_slices_dir_without_demo_data_warns_at_config_load(caplog):
    from directory.enroll import EnrollmentConfig
    base = {"ca_cert": "a", "ca_key": "b", "observer_cert": "c", "node_template": "d", "slices_dir": "slices"}
    with caplog.at_level("WARNING", logger="medchain.directory"):
        EnrollmentConfig.from_yaml(dict(base))
    assert "demo_data" in caplog.text and "NOT be handed out" in caplog.text
    caplog.clear()
    with caplog.at_level("WARNING", logger="medchain.directory"):
        EnrollmentConfig.from_yaml({**base, "demo_data": True})
        EnrollmentConfig.from_yaml({**base, "demo_data": False})
    assert caplog.text == ""


def test_the_least_used_slice_is_one_no_running_kit_hospital_trains_on(tmp_path):
    """The demo stack configures kit hospitals A to E and runs A, B and C: a code's default slice must be D's (or
    E's), not A's, which every slice tied with before (only enrolled hospitals' slices were counted)."""
    from directory.enroll import Enroller, EnrollmentConfig
    from directory.store import Store

    cfg = EnrollmentConfig(ca_cert="a", ca_key="b", observer_cert="c", node_template="d", demo_data=True,
                           slices_dir=str(ROOT / "data" / "slices"))
    running = {"hospital-a": "Hospital A", "hospital-b": "Hospital B", "hospital-c": "Hospital C"}
    store = Store(tmp_path / "directory.sqlite")
    enroller = Enroller(cfg, store, signing_key=None, directory_cert="",
                        configured_ids=lambda: [f"hospital-{x}" for x in "abcde"], member_names=lambda: running)
    assert enroller.pick_slice(None) == "hospital-d.csv"
    running["hospital-d"] = "Hospital D"
    assert enroller.pick_slice(None) == "hospital-e.csv"
    running["hospital-e"] = "Hospital E"
    assert enroller.pick_slice(None) == "hospital-a.csv", "every slice in use: the alphabetical first, as before"
    assert enroller.pick_slice("hospital-b.csv") == "hospital-b.csv", "a code's own slice is kept"
