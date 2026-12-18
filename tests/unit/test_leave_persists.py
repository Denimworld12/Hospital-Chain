"""A hospital that leaves stays out (usability review U5).

The review reproduced it in the TLS harness: hospital C left, then its node process restarted
(what Docker does after a reboot, a Docker Desktop restart or an installer re-run) and C was back
in the chain, without anybody being asked. A leave is now kept on both sides: in the node's state
dir (`<node_id>.left.json`, node/left.py) and in the directory's store. Only an explicit rejoin
(`python -m node.leave --rejoin`, then a restart) brings the hospital back.
"""

import time
from types import SimpleNamespace

import httpx
import pytest

from chain_harness import NodeServer, wait_until
from node import leave as leave_cli, left, registered
from test_membership import HOSPITALS, Network

ABC = HOSPITALS[:3]


@pytest.fixture
def net(tmp_path):
    n = Network(tmp_path)
    yield n
    n.stop()


def restart(net, name):
    net.nodes[name].stop(abrupt=True)
    net.nodes[name] = NodeServer(net.cfgs[name]).start()
    return net.nodes[name]


def directory_chain(net):
    return list(net.directory.store.latest().chain)


def registrations(net, node_id):
    return [e for e in net.directory.store.events(1000) if e["event"] in ("registered", "joined")
            and e["node_id"] == node_id]


def test_a_hospital_that_left_stays_out_after_its_node_restarts(net):
    """The review's reproduction: leave, then restart the node."""
    net.up(*ABC)
    c = net.nodes["hospital-c"]
    out = c.leave()
    assert out.status_code == 200, out.text
    assert directory_chain(net) == ["hospital-a", "hospital-b"]
    wait_until(lambda: not c.status()["in_chain"], 20, "c is out")
    assert left.read(c.cfg)["left"] is True, "the leave is kept in the node's state dir"
    before = len(registrations(net, "hospital-c"))
    events_before = len(net.directory.store.events(10000))

    c = restart(net, "hospital-c")
    time.sleep(1.5)  # a node that registered would be back in the chain by now
    st = c.status()
    assert st["registration"]["state"] == "left" and "left the network" in st["registration"]["detail"]
    assert not st["in_chain"]
    assert directory_chain(net) == ["hospital-a", "hospital-b"], "the restart did not put c back"
    assert len(registrations(net, "hospital-c")) == before, "c did not even ask the directory"
    # not even a refused attempt: the node itself kept c out (the directory's 409 is only the backstop, for a node
    # that lost its file, or a directory that lost its record)
    every = net.directory.store.events(10000)  # newest first
    new = every[:len(every) - events_before]
    assert not [e for e in new if e["node_id"] == "hospital-c"], new
    assert [e["detail"]["why"] for e in c.db.events("left_stays_out")] == ["left before this start"]


def test_the_directory_refuses_a_hospital_that_left_until_it_asks_to_rejoin(net, monkeypatch):
    """A node that lost its state dir (a fresh folder, a wiped volume) is still not re-admitted automatically."""
    net.up(*ABC)
    c = net.nodes["hospital-c"]
    assert c.leave().status_code == 200
    left.path(c.cfg).unlink()  # the node forgot that it left

    c = restart(net, "hospital-c")
    wait_until(lambda: c.status()["registration"]["state"] == "left", 20, "the directory's refusal")
    assert "left the network" in c.status()["registration"]["detail"]
    assert directory_chain(net) == ["hospital-a", "hospital-b"]
    assert left.read(c.cfg)["left"] is True, "the node writes the directory's answer down"
    assert any(e["event"] == "rejoin_refused" for e in net.directory.store.events(1000))
    # the install scripts' check says so instead of "not registered yet"
    monkeypatch.setenv("NODE_CONFIG", str(net.cfgs["hospital-c"]))
    code, line = registered.check()
    assert code == registered.LEFT and "left the network" in line, line

    # an explicit rejoin, by its own operator: `python -m node.leave --rejoin`, then a restart
    assert leave_cli.main(["--rejoin"]) == 0
    c = restart(net, "hospital-c")
    wait_until(lambda: c.status()["in_chain"], 20, "c rejoined")
    assert directory_chain(net) == ABC
    # the node clears the request when the directory's answer reaches it, which can be just after in_chain flips
    wait_until(lambda: left.read(c.cfg) is None, 20, "the rejoin request is used up")
    assert registered.check()[0] == 0
    # and a plain restart from now on keeps it in, as before
    c = restart(net, "hospital-c")
    wait_until(lambda: c.status()["registration"]["state"] == "registered", 20, "c re-registered")
    assert directory_chain(net) == ABC


def test_another_hospitals_credential_cannot_rejoin_a_hospital_that_left(net):
    net.up(*ABC)
    assert net.nodes["hospital-c"].leave().status_code == 200
    cred_b = net.nodes["hospital-b"].cfg.directory.credential
    r = httpx.post(f"{net.directory.url}/register", json={"node_id": "hospital-c", "url": "https://127.0.0.1:1",
                                                          "rejoin": True},
                   headers={"Authorization": f"Bearer {cred_b}"}, verify=net.directory.verify)
    assert r.status_code == 401
    assert directory_chain(net) == ["hospital-a", "hospital-b"]


def test_the_leave_command_waits_until_the_hospital_is_out(net, monkeypatch, capsys):
    """`python -m node.leave` returns once the chain no longer has this hospital, so the printed
    `... && docker compose ... down` stops a node that has nothing left to do; a second Leave is not an error."""
    net.up(*ABC)
    monkeypatch.setenv("NODE_CONFIG", str(net.cfgs["hospital-c"]))
    assert leave_cli.main([]) == 0
    assert not net.nodes["hospital-c"].status()["in_chain"]
    out = capsys.readouterr().out
    assert "left the network" in out
    # a command an installer's hospital can run: it has no Python of its own (Docker), or the native Leave command
    assert "run --rm node python -m node.leave --rejoin" in out and "Leave command with --rejoin added" in out
    assert "run `python -m node.leave --rejoin` in this hospital's node" not in out
    assert leave_cli.main([]) == 0, "already left: Leave again still lets the stop run"
    assert directory_chain(net) == ["hospital-a", "hospital-b"]


def test_the_leave_command_mid_run_returns_only_once_the_boundary_has_passed(net, monkeypatch, capsys):
    """During a run the leave lands a few rounds ahead: the command waits for it, so the `down` after it never stops
    a hospital its neighbours still train with."""
    net.up(*ABC)
    net.start("hospital-a")
    b = net.nodes["hospital-b"]
    wait_until(lambda: b.runner.current_round >= 3, 60, "round 3")
    monkeypatch.setenv("NODE_CONFIG", str(net.cfgs["hospital-b"]))
    assert leave_cli.main([]) == 0
    at = net.directory.store.latest().effective_round
    assert at is not None and at > 3, "the leave was scheduled for a round boundary ahead"
    st = b.status()
    assert not st["in_chain"] and not st["pending_epochs"] and st["run_state"] == "left", st
    assert max(m["round_num"] for m in b.db.metrics) == at - 1, "b trained up to the boundary before the command returned"
    out = capsys.readouterr().out
    assert f"training on until round {at}" in out and "stays out" in out and "--rejoin" in out


@pytest.mark.parametrize("damaged", ["", "{", "[]", '{"left": "yes"}', '{"rejoin": true}'])
def test_a_damaged_left_file_still_counts_as_a_leave(tmp_path, damaged):
    """Fail closed: a hospital that withdrew never comes back because its record got damaged."""
    cfg = SimpleNamespace(state_dir=str(tmp_path), node_id="hospital-c")
    left.path(cfg).write_text(damaged)
    assert left.has_left(cfg) and not left.wants_rejoin(cfg)
    left.clear(cfg)
    assert left.read(cfg) is None and not left.has_left(cfg)
