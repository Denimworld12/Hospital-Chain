"""Has this hospital left the network? A leave is kept, so a restart never puts it back.

`<state_dir>/<node_id>.left.json` (in a kit, `data/<node id>.left.json`) holds one of:

    {"left": true, "left_at": <unix time>, ...}   this hospital left: on start the node does not register
                                                   with the directory, and stays idle
    {"left": false, "rejoin": true, ...}           its operator asked to come back (`python -m node.leave
                                                   --rejoin`): the next start registers once with `rejoin`,
                                                   which the directory requires of a hospital that left, and
                                                   the file is removed when that succeeds

No file: the node registers as it always did. A file that cannot be read is taken as a leave: a
hospital that withdrew must not come back because of a damaged file. The directory keeps its own
record of the leave too (directory/store.py), so a node that lost this file is still refused until
it asks to rejoin.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from .config import NodeConfig

log = logging.getLogger("medchain.left")

REJOIN_HOW = ("to come back, ask to rejoin, then start it again: with Docker, `docker compose --project-directory "
              "<its folder> -f <its folder>/deploy/node.yml run --rm node python -m node.leave --rejoin` (running "
              "the install command again prints it in full); with the native install, the installer's Leave "
              "command with --rejoin added")


def path(cfg: NodeConfig) -> Path:
    return Path(cfg.state_dir) / f"{cfg.node_id}.left.json"


def read(cfg: NodeConfig) -> dict | None:
    """The record (None: this hospital never left, or came back)."""
    p = path(cfg)
    if not p.exists():
        return None
    try:
        rec = json.loads(p.read_text())
        if isinstance(rec, dict) and isinstance(rec.get("left"), bool):
            return rec
        reason = "not a leave record"
    except (OSError, ValueError) as exc:
        reason = str(exc)
    log.warning("cannot read %s (%s): treating this hospital as having left", p, reason)
    return {"left": True, "left_at": None, "unreadable": reason}


def has_left(cfg: NodeConfig) -> bool:
    rec = read(cfg)
    return bool(rec and rec["left"])


def wants_rejoin(cfg: NodeConfig) -> bool:
    rec = read(cfg)
    return bool(rec and not rec["left"] and rec.get("rejoin"))


def _write(cfg: NodeConfig, rec: dict) -> None:
    p = path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec) + "\n")
    os.replace(tmp, p)


def record_left(cfg: NodeConfig, **detail) -> None:
    _write(cfg, {"left": True, "left_at": time.time(), **detail})


def request_rejoin(cfg: NodeConfig) -> None:
    _write(cfg, {"left": False, "rejoin": True, "requested_at": time.time()})


def clear(cfg: NodeConfig) -> None:
    path(cfg).unlink(missing_ok=True)


def when(ts) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts)) if isinstance(ts, (int, float)) else "an unknown date"


def describe(cfg: NodeConfig, rec: dict) -> str:
    """One plain line for the log, /status and the install scripts. A leave the organiser asked for from the
    dashboard (relayed by the directory) is kept the same way as the hospital's own."""
    return (f"{cfg.node_id} left the network on {when(rec.get('left_at'))} (by its own Leave, or one the organiser "
            f"asked for) and stays out, also after a restart; {REJOIN_HOW}")
