"""`python -m node.leave`: this hospital leaves the chain at the next round boundary (planned departure).

Run inside a node's container (`docker compose exec hospital-b python -m node.leave`) or next
to its config. It calls the node's own POST /membership/leave on loopback, presenting the node's
own TLS certificate (the node accepts that call only from itself, or from the directory), which
asks the directory to take this hospital out and tells both neighbours to bridge to each other.
It then waits until the chain no longer has this hospital (the boundary is a few rounds ahead
during a run), so a `docker compose ... down` after it stops a node with nothing left to do.

The leave is kept (node/left.py): a restart does not register this hospital again, and the
directory refuses it too.

`python -m node.leave --rejoin`: its operator asks to come back. It needs no running node (in a
kit: `docker compose ... run --rm node python -m node.leave --rejoin`); the next start registers
again, telling the directory this is an explicit rejoin.
"""

from __future__ import annotations

import argparse
import json
import ssl
import sys
import time
import urllib.error
import urllib.request

from . import left, wire
from .config import load_config

WAIT_S = 600  # a boundary is a few rounds ahead; a run's rounds take seconds each


def _status(cfg, ctx) -> dict:
    with urllib.request.urlopen(f"{cfg.scheme}://127.0.0.1:{cfg.port}/status", timeout=10, context=ctx) as resp:
        return json.load(resp)


def wait_until_out(cfg, ctx, timeout: float = WAIT_S) -> bool:
    """True once this node is out of the chain, with no scheduled document still to apply."""
    deadline = time.monotonic() + timeout
    said = None
    while True:
        try:
            st = _status(cfg, ctx)
        except (OSError, ValueError):
            st = None
        if st is not None and not st.get("in_chain") and not st.get("pending_epochs"):
            return True
        if time.monotonic() > deadline:
            return False
        at = next((p.get("effective_round") for p in (st or {}).get("pending_epochs") or []), None)
        if at and at != said:
            print(f"training on until round {at}, when the chain goes on without {cfg.node_id}...", flush=True)
            said = at
        time.sleep(1)


def rejoin(cfg) -> int:
    if not left.has_left(cfg) and not left.wants_rejoin(cfg):
        print(f"{cfg.node_id} has not left the network: nothing to do")
        return 0
    left.request_rejoin(cfg)
    print(f"{cfg.node_id} will ask to rejoin the network when its node next starts: start it again now")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m node.leave", description="Leave the network (and stay out).")
    ap.add_argument("--rejoin", action="store_true", help="come back after a leave: the next start registers again")
    args = ap.parse_args(argv)
    cfg = load_config()
    if args.rejoin:
        return rejoin(cfg)
    headers = {wire.H_SENDER: cfg.node_id, **({wire.H_SECRET: cfg.shared_secret} if cfg.shared_secret else {})}
    req = urllib.request.Request(f"{cfg.scheme}://127.0.0.1:{cfg.port}/membership/leave", method="POST", data=b"",
                                 headers=headers)
    ctx = ssl._create_unverified_context()  # our own node on loopback
    if cfg.tls:  # the node takes this call only from itself: prove it with its own certificate
        ctx.load_cert_chain(cfg.tls.cert, cfg.tls.key)
    try:
        with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
            out = json.load(resp)
    except urllib.error.HTTPError as exc:
        print(f"leave refused ({exc.code}): {exc.read().decode()}", file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2))
    if not wait_until_out(cfg, ctx):
        print(f"the directory took {cfg.node_id} out, but its node has not reached the boundary yet; it stays out "
              "either way", file=sys.stderr)
    print(f"\n{cfg.node_id} left the network. What that means:\n"
          "  - the chain goes on without it: its two neighbours connect to each other directly;\n"
          "  - it stays out: a restart, a reboot or running the installer again does not put it back, and the\n"
          "    hub refuses it too;\n"
          f"  - {left.REJOIN_HOW}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
