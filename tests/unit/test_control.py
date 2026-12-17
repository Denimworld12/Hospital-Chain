"""Each node's control token (node/control.py): the dashboard's credential on that one node."""

import hashlib

from node import control


def test_tokens_are_per_node_and_match_the_dashboards_derivation():
    # the same vector as dashboard/server/control.test.js: both sides must derive the same tokens
    assert control.token("test-node-control-key", "hospital-a") == "SMTAa760yYOX2PxECodDo5RzOzCkQpIymh7eRt7GTSE"
    assert control.token("k", "hospital-a") != control.token("k", "hospital-b")
    assert control.token("k", "hospital-a") != control.token("k2", "hospital-a")
    t = control.token("k", "hospital-a")
    assert control.token_sha256("k", "hospital-a") == hashlib.sha256(t.encode()).hexdigest()


def test_the_cli_prints_one_nodes_token(tmp_path, capsys):
    (tmp_path / "key").write_text("test-node-control-key\n")
    assert control.main(["hospital-a", "--key", str(tmp_path / "key")]) == 0
    assert capsys.readouterr().out.strip() == "SMTAa760yYOX2PxECodDo5RzOzCkQpIymh7eRt7GTSE"
