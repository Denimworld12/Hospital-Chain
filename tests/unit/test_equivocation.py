"""Fork detection for the directory's membership documents (stage L0 of the ledger plan).

The scout reproduction: one directory key signed two different documents for the same
epoch 5 (chain a-b-c and chain a-evil-b); both verified, and nothing linked a document to
the one before it, so no hospital could notice. Now each document names its predecessor
(`prev`), neighbours compare the digest of the document they run on in every signed
/update (X-MedChain-Log-Head), and a mismatch raises `membership_equivocation` and pauses
the run. These tests deliver two different epoch-5 documents to different hospitals.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from chain_harness import NodeServer, wait_until
from node import rejoin, security
from node.membership import Member, Membership, log_head, parse_log_head
from test_membership import HOSPITALS, Network

ABC = HOSPITALS[:3]


def directory_key(net):
    return security.load_signing_key(net.directory.cfg.signing_key)


def fork(doc: Membership, key, reason: str, **changes) -> Membership:
    """Another document for the same epoch, signed by the same directory key."""
    return replace(doc, reason=reason, signature=None, **changes).signed_by(key)


def push(node: NodeServer, doc: Membership) -> httpx.Response:
    return httpx.post(f"{node.url}/membership", json=doc.to_dict(), timeout=5, verify=node.verify)


def alarms(node: NodeServer) -> list[dict]:
    return node.db.events("membership_equivocation")


# -- the document itself -------------------------------------------------------


def test_prev_is_part_of_the_signed_bytes_and_absent_prev_keeps_old_documents_valid():
    key = Ed25519PrivateKey.generate()
    m = {"a": Member("a", "https://a"), "b": Member("b", "https://b")}
    legacy = Membership(epoch=4, chain=("a", "b"), members=m, reason="before L0").signed_by(key)
    assert "prev" not in legacy.to_dict() and b'"prev"' not in legacy.canonical()
    assert Membership.from_dict(legacy.to_dict()) == legacy  # an old document round-trips and still verifies
    Membership.from_dict(legacy.to_dict()).verify(key.public_key())

    nxt = Membership(epoch=5, chain=("a", "b"), members=m, prev=legacy.digest()).signed_by(key)
    again = Membership.from_dict(nxt.to_dict())
    assert again.prev == legacy.digest() and again.digest() == nxt.digest()
    again.verify(key.public_key())
    with pytest.raises(security.SignatureError):  # prev cannot be swapped without the directory's signature
        replace(again, prev="0" * 64).verify(key.public_key())
    with pytest.raises(ValueError):
        Membership.from_dict({**nxt.to_dict(), "prev": "not-a-digest"})

    assert parse_log_head(log_head(5, nxt.digest())) == (5, nxt.digest())
    assert parse_log_head(None) is None and parse_log_head("5") is None and parse_log_head("x:y") is None


def test_the_directory_chains_every_document_to_the_one_before(tmp_path):
    net = Network(tmp_path)
    try:
        net.up(*HOSPITALS)
        docs = sorted(net.directory.store.recent(10), key=lambda d: d.epoch)
        assert [d.epoch for d in docs] == [1, 2, 3, 4]
        assert docs[0].prev is None
        assert all(d.prev == p.digest() for p, d in zip(docs, docs[1:]))
        wait_until(lambda: all(s.status()["log_head"] == log_head(4, docs[-1].digest()) for s in net.nodes.values()),
                   10, "every node runs on the directory's epoch-4 document")
        assert all(s.status()["equivocations"] == [] for s in net.nodes.values())
    finally:
        net.stop()


# -- the reproduction ------------------------------------------------------------


@pytest.fixture
def net(tmp_path):
    n = Network(tmp_path)
    yield n
    n.stop()


def test_two_different_epoch_5_documents_pause_the_run_with_membership_equivocation(net):
    net.up(*HOSPITALS)  # four registrations: epoch 4
    a, b, c, d = (net.nodes[h] for h in HOSPITALS)
    run_id = net.start("hospital-a")
    wait_until(lambda: all(s.runner.current_round >= 3 for s in net.nodes.values()), 60, "round 3")
    key = directory_key(net)
    four = net.directory.store.latest()
    assert four.epoch == 4
    # the directory key signs two epoch-5 documents, both linked to epoch 4 and both valid
    honest = fork(four, key, "key rotation", epoch=5, prev=four.digest(), effective_round=None, run_id=None)
    evil = fork(honest, key, "the forked history")
    for doc in (honest, evil):
        doc.verify(key.public_key())
    assert honest.digest() != evil.digest()
    # a and b are shown one history, c and d the other (same chain order, so each applies at once). The fork
    # boundary (b honest, c evil) is pushed first and at once, so neither can learn the other's document from a
    # live /update first; a and d may then already hold their side's document from b or c ("stale").
    with ThreadPoolExecutor(2) as pool:
        first = list(pool.map(lambda nd: push(*nd), ((b, honest), (c, evil))))
    assert [r.json()["status"] for r in first] == ["applied", "applied"]
    for node, doc in ((a, honest), (d, evil)):
        assert push(node, doc).json()["status"] in ("applied", "stale")
    for node, doc in ((a, honest), (b, honest), (c, evil), (d, evil)):  # each side holds its own history
        assert node.runner.log_heads[5] == doc.digest(), node.cfg.node_id

    # b and c are neighbours, so whichever of them first sees the other's document raises the alarm: from the
    # signed X-MedChain-Log-Head on an /update, or when it fetches the neighbour's newer epoch-5 document
    wait_until(lambda: alarms(b) or alarms(c), 30, "b or c notices the fork")
    sides = {"hospital-b": (b, c, honest, evil), "hospital-c": (c, b, evil, honest)}
    for node, sender, mine, theirs in (sides[n] for n in sides if alarms(net.nodes[n])):
        alarm = alarms(node)[0]
        assert alarm["run_id"] == run_id and alarm["detail"]["source"].endswith(f"peer {sender.cfg.node_id}")
        assert alarm["detail"]["epoch"] == 5
        assert (alarm["detail"]["mine"], alarm["detail"]["theirs"]) == (mine.digest(), theirs.digest())
        assert node.status()["equivocations"][0]["epoch"] == 5
        if alarm["detail"]["source"] == f"peer {sender.cfg.node_id}":  # the forked packet is never folded in
            wait_until(lambda: [u for u in node.db.events("update_rejected") if u["sender"] == sender.cfg.node_id
                                and u["detail"]["reason"] == "membership_equivocation"], 5, "the packet is refused")
    # the run is paused on every hospital: the detecting node pauses and tells the rest of the chain
    wait_until(lambda: all(s.status()["run_state"] == "paused" for s in net.nodes.values()), 20, "run paused")

    # delivering the other document to a hospital directly is refused and alarms too
    resp = push(a, evil)
    assert resp.status_code == 409 and "membership_equivocation" in resp.json()["detail"]
    wait_until(lambda: alarms(a), 5, "a's alarm is written")  # audit rows reach the db through a writer thread
    assert alarms(a)[0]["detail"]["kind"] == "two documents for one epoch"
    # and so is a later document whose history runs through the other epoch-5 document (the same fork: one alarm)
    six = fork(evil, key, "built on the fork", epoch=6, prev=evil.digest())
    resp = push(a, six)
    assert resp.status_code == 409 and len(alarms(a)) == 1
    # a fork first seen through `prev` alone is caught too: d holds the evil epoch 5, this epoch 6 names honest
    six_honest = fork(honest, key, "built on the honest history", epoch=6, prev=honest.digest())
    assert push(d, six_honest).status_code == 409
    wait_until(lambda: any(x["detail"]["theirs"] == honest.digest() for x in alarms(d)), 5, "d's alarm is written")
    alarm = next(x for x in alarms(d) if x["detail"]["theirs"] == honest.digest())
    assert alarm["detail"]["kind"] == "prev is not the document I hold for the epoch before"
    assert alarm["detail"]["epoch"] == 5 and alarm["detail"]["mine"] == evil.digest()
    assert a.status()["epoch"] == 5 and a.status()["log_head"] == log_head(5, honest.digest())


def test_rejoin_compares_the_document_hash_not_only_the_epoch(net):
    net.up(*ABC)  # epoch 3
    a, c = net.nodes["hospital-a"], net.nodes["hospital-c"]
    net.start("hospital-a")
    wait_until(lambda: net.nodes["hospital-b"].runner.current_round >= 3, 60, "round 3")
    key = directory_key(net)
    three = net.directory.store.latest()
    net.directory.stop(abrupt=True)
    b = net.nodes["hospital-b"]
    b.stop(abrupt=True)
    # b's saved epoch-3 document is a different one the same key signed: same epoch, other history
    forked = fork(three, key, "the forked history")
    rejoin.save(rejoin.state_path(b.cfg), [forked])
    net.nodes["hospital-b"] = b = NodeServer(net.cfgs["hospital-b"]).start()
    wait_until(lambda: b.db.events("rejoin_refused"), 30, "b's neighbours turn it away")
    answers = b.db.events("rejoin_refused")[0]["detail"]["neighbours"]
    assert set(answers) == {"hospital-a", "hospital-c"}
    assert all("membership_equivocation" in v for v in answers.values()), answers
    for node in (a, c):
        alarm = alarms(node)[0]
        assert alarm["detail"]["epoch"] == 3 and alarm["detail"]["theirs"] == forked.digest()
    assert not b.status()["in_chain"]
    wait_until(lambda: all(net.nodes[n].status()["run_state"] == "paused" for n in ("hospital-a", "hospital-c")),
               20, "run paused")
