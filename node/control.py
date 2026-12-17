"""Each hospital's own control token: the dashboard's credential on that one node.

The dashboard calls a node's /round/*, /assess* and GET /model with `X-MedChain-Admin`. What it
sends there is never the hub's admin token (the directory's admin credential, which mints join
codes and removes hospitals): a node's operator can log every header its node receives, so
whatever the dashboard sends a node is known to that hospital.

Instead each node gets its own token, HMAC-SHA256 of its node id under the hub's node control key
(`/hub/node_control_key`, made by the directory on first start, read by the dashboard). A node
holds only its token's SHA-256, learned when it registers with the directory. So the token a
hospital sees opens that hospital's node and nothing else: not another node, and not the directory.

dashboard/server/control.js derives the same tokens; both test the same vector.

    python -m node.control <node id> [--key /hub/node_control_key]   # prints that node's token
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
from pathlib import Path

CONTEXT = b"medchain-node-control-v1:"
DEFAULT_KEY_FILE = "/hub/node_control_key"


def token(key: str, node_id: str) -> str:
    """`node_id`'s control token under the hub's node control key (the key file's text)."""
    mac = hmac.new(key.encode(), CONTEXT + node_id.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def token_sha256(key: str, node_id: str) -> str:
    """What `node_id` holds: the SHA-256 of its token, as its node checks X-MedChain-Admin."""
    return hashlib.sha256(token(key, node_id).encode()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m node.control", description="Print one node's control token.")
    ap.add_argument("node_id")
    ap.add_argument("--key", default=DEFAULT_KEY_FILE, help=f"the hub's node control key (default {DEFAULT_KEY_FILE})")
    args = ap.parse_args(argv)
    print(token(Path(args.key).read_text().strip(), args.node_id))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
