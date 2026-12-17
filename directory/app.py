"""MedChain directory service: decides chain membership. Never sees model weights, never runs training.

What it does, and only this:

    POST /register   a hospital proves who it is (its own pre-shared credential) and
                     says where it can be reached, which key signs its updates and which
                     key its TLS certificate carries (its pin, node/pinning.py; it must
                     connect with that very certificate). A hospital already in the
                     chain gets the current document back; a new one is placed in the
                     chain and every member is told.
    POST /leave      planned departure: the hospital is taken out and its two neighbours
                     are told to bridge to each other. The leave is kept: a hospital that left
                     is refused (409) when it registers again, until it registers with
                     `rejoin: true`, which only its own operator's explicit rejoin sends.
    GET  /membership the current signed membership document.
    POST /enroll     a new hospital joins the network with a one-time join code instead of a
                     kit: it gets its certificate, pins and node id (directory/enroll.py).
    /admin/join-codes  create, list and revoke join codes; for the dashboard's admin page, with
                     the hub's admin token (`admin_token_file`, made on first start).
    POST /admin/members/{id}/remove
                     the organiser takes a hospital out on its behalf (a laptop that is off or
                     gone): the same bridge as /leave. An enrolled hospital is forgotten too, which
                     frees its display name; a kit hospital is kept out: it is refused (403) when it
                     registers again, even after a restart, until the organiser re-admits it.
    POST /admin/members/{id}/readmit
                     the organiser lets a removed kit hospital back: its node's next registration
                     (it keeps retrying) places it in the chain again.
    POST /admin/members/{id}/leave
                     the organiser asks a running hospital to leave: relayed to that node's own
                     POST /membership/leave with the directory's pinned certificate (a node takes
                     that call only from itself or from the directory). Kept like any leave: the
                     hospital stays out until its own operator rejoins; the organiser cannot undo it.

A registration's answer also carries the SHA-256 of that hospital's own control token: the
dashboard's credential on that one node, which it then accepts on /round/*, /assess* and
/model. Each node's token is derived from the hub's node control key (`node_control_key_file`,
node/control.py), so the token one hospital sees in the dashboard's calls opens no other
hospital, and it is never the hub's admin token: that one stays between the dashboard and
this directory, which accepts nothing else on /admin/*. Nodes never get a token itself, and
an enrolled hospital never gets the network's shared secret.

So it does coordinate membership: it decides where a new hospital goes and tells
the existing hospitals who to connect to. Placement: while no run is in progress,
hospitals sit in the order its `hospitals` list gives; during a run a new hospital
is only ever appended at the end, because inserting one mid-chain would flip the
head/tail role of every hospital after it. Every change is scheduled for a round
boundary a few rounds (`margin_rounds`) ahead of the round the members report on their
public GET /status, so all members switch on the same round. That status is unauthenticated,
so it is only a hint (`boundary`): a malformed answer is dropped, a round past the run's
length is not believed, and the median member's round is used, never the furthest one, so
one hospital cannot push a change out of reach. A hospital that leaves or is removed is not
asked: its neighbours alone decide when it goes.

It is a single point of failure for joins and leaves, not for training: nothing in
a node's round loop calls it, so if it goes down the hospitals already in the chain
keep training. Its storage (directory/store.py, SQLite) is separate from the
Postgres the dashboard reads. Every document it issues is signed with its Ed25519
key, so nodes can pass documents to each other and nobody can forge one.

Who may register: the kit hospitals in `hospitals_file` (scripts/provision.py; with the hash of each one's own
observer token, which goes to `hospital_keys` when it registers) and the
hospitals that enrolled with a join code (its store). An enrolled hospital must register
with the keys it enrolled with. With DATABASE_URL set, every enrollment attempt and join-code
change also goes to the dashboard's audit log, and each hospital's keys on record go to
Postgres (`hospital_keys`), where the observer checks per-hospital tokens and signatures.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from collections import Counter
from collections.abc import Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from statistics import median_high, median_low

import httpx
import yaml
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

from node import control, pinning, security
from node.db import Database, NullDatabase
from node.discovery import push_membership
from node.membership import Member, Membership
from node.writer import DbWriter

from .enroll import Enroller, EnrollmentConfig, EnrollmentError
from .store import Store

log = logging.getLogger("medchain.directory")

ACTIVE = ("running", "paused")
MIN_CHAIN = 2


@dataclass(frozen=True)
class DirectoryConfig:
    port: int
    signing_key: str
    hospitals_file: str  # YAML list, in placement order: [{id, credential_sha256}, ...]
    db_path: str
    host: str = "0.0.0.0"
    margin_rounds: int = 3
    tls_cert: str | None = None
    tls_key: str | None = None
    ca: str | None = None  # verifies the nodes' certificates when it calls them
    admin_token_file: str | None = None  # the dashboard's admin API token (created on first start)
    # the key each node's control token is derived from (created on first start); default: node_control_key
    # beside admin_token_file
    node_control_key_file: str | None = None
    enrollment: EnrollmentConfig | None = None  # join codes (directory/enroll.py); needs `tls:` and the CA key


def load_config(path: str | os.PathLike | None = None) -> DirectoryConfig:
    path = Path(path or os.environ.get("DIRECTORY_CONFIG", ""))
    if not path.is_file():
        raise FileNotFoundError(f"directory config not found: {path!s} (set DIRECTORY_CONFIG)")
    raw = yaml.safe_load(path.read_text()) or {}
    missing = [k for k in ("port", "signing_key", "hospitals_file", "db_path") if k not in raw]
    if missing:
        raise ValueError(f"{path}: missing required keys {missing}")
    tls = raw.get("tls") or {}
    return DirectoryConfig(port=int(raw["port"]), signing_key=str(raw["signing_key"]),
                           hospitals_file=str(raw["hospitals_file"]), db_path=str(raw["db_path"]),
                           host=str(raw.get("host", "0.0.0.0")), margin_rounds=int(raw.get("margin_rounds", 3)),
                           tls_cert=tls.get("cert"), tls_key=tls.get("key"), ca=tls.get("ca"),
                           admin_token_file=raw.get("admin_token_file"),
                           node_control_key_file=raw.get("node_control_key_file"),
                           enrollment=EnrollmentConfig.from_yaml(raw.get("enrollment")))


def _count(value) -> int | None:
    """A non-negative JSON integer, else None (a bool, a string or a float is not a round)."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


class UnclearRun(ValueError):
    """The members disagree on which run is in progress, and nothing the directory knows itself settles it."""


def boundary(reports: Iterable, margin_rounds: int) -> tuple[str | None, int | None]:
    """The run in progress and the round a change should take effect at, from members' GET /status answers.

    Every answer is untrusted: one that is not a well-formed active run (a run id, and a current round within its
    total rounds) is ignored. The run is the one more than half the answers report; on a tie UnclearRun is raised
    rather than taking one member's word for it (the directory's own latest document is no tie-break: its run is
    usually a past one, and a member can name it). The run's length is the median member's total, and the round is
    the upper median of the rounds within that length, so a minority that lies cannot move the boundary out of
    reach, nor (when a removal leaves only two reports) pull it into the past. (None, None) when no member
    reports an active run.

    Known limit: with an even number of answers, half of them colluding win the upper median, so they can push a
    change past the run's end: in any chain of three or fewer hospitals that is a single member (a removal leaves
    two answers), and removing one of five hospitals leaves four answers, two of which suffice. Every later change
    in that run then waits behind it, since changes take effect in epoch order. A bound independent of member
    claims (rounds the directory observes itself) is follow-up work, together with k-of-n run control."""
    runs = []
    for s in reports:
        if not isinstance(s, dict) or s.get("run_state") not in ACTIVE:
            continue
        run_id, now, total = s.get("run_id"), _count(s.get("current_round")), _count(s.get("total_rounds"))
        if isinstance(run_id, str) and run_id and now is not None and total and now <= total:
            runs.append((run_id, now, total))
    if not runs:
        return None, None
    counts = Counter(r for r, _, _ in runs).most_common()
    leaders = [r for r, n in counts if n == counts[0][1]]
    if len(leaders) > 1:
        raise UnclearRun(f"the members disagree on which run is in progress ({', '.join(sorted(leaders))})")
    run_id = leaders[0]
    total = median_low(t for r, _, t in runs if r == run_id)
    # nonempty: the member whose total is the median reports a round within it
    return run_id, median_high(n for r, n, _ in runs if r == run_id and n <= total) + margin_rounds


def credential_hash(credential: str) -> str:
    return hashlib.sha256(credential.encode()).hexdigest()


class RegisterRequest(BaseModel):
    node_id: str
    url: str
    public_key: str | None = None
    display_name: str | None = None
    patients: int | None = None
    tls_spki_sha256: str | None = None  # the pin of the TLS certificate this registration connects with
    rejoin: bool = False  # a hospital that left asks to come back (its operator ran `python -m node.leave --rejoin`)


class LeaveRequest(BaseModel):
    node_id: str


class NewCode(BaseModel):
    created_by: str | None = None
    ttl_minutes: int | None = None
    data_slice: str | None = None


class Revoke(BaseModel):
    revoked_by: str | None = None


class Remove(BaseModel):
    removed_by: str | None = None


class Readmit(BaseModel):
    readmitted_by: str | None = None


OLD_HUB_KIT = ("re-run scripts/provision.py with the same --pki and `--hospital directory --force` (keys are kept), "
               "set IMAGE_VERSION=v1.2.0 in its hub.env, then run make hub again")


MAX_ENROLL_BYTES = 64 * 1024


def _secret_file(p: Path, *, fresh: bool = False) -> str:
    if fresh or not p.is_file():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(secrets.token_urlsafe(32) + "\n")
        p.chmod(0o600)
    return p.read_text().strip()


def hub_secrets(admin_path: str, control_path: str | None = None) -> tuple[str, str]:
    """The hub's admin token and its node control key: each made on first start, read by the dashboard from the
    same files. The admin token is the dashboard's credential here and nowhere else; the control key is what each
    node's own control token is derived from (node/control.py).

    A hub that has an admin token but no control key yet comes from a release whose dashboard sent the admin
    token itself to every hospital's node, so any of them may hold it: it is replaced, once, as the key is made."""
    admin_file = Path(admin_path)
    control_file = Path(control_path) if control_path else admin_file.with_name("node_control_key")
    leaked = admin_file.is_file() and not control_file.is_file()
    if leaked:
        log.warning("replacing the hub's admin token in %s: earlier releases sent it to every hospital's node",
                    admin_file)
    admin = _secret_file(admin_file, fresh=leaked)
    return admin, _secret_file(control_file)


def create_app(cfg: DirectoryConfig | None = None, database: Database | None = None) -> FastAPI:
    cfg = cfg or load_config()
    key = security.load_signing_key(cfg.signing_key)
    store = Store(cfg.db_path)
    lock = asyncio.Lock()
    state: dict = {}
    dsn = os.environ.get("DATABASE_URL")
    db = DbWriter(database or (Database(dsn) if dsn else NullDatabase()))  # queued: never waited for
    admin, control_key = (hub_secrets(cfg.admin_token_file, cfg.node_control_key_file) if cfg.admin_token_file
                          else (None, None))

    def control_sha(node_id: str) -> dict:
        """What a node learns when it registers: the hash of its own control token (the dashboard's credential on
        that node alone), never a token, and never anything derived from the admin token. The field keeps its
        old name, so a node from an earlier release learns its own token's hash too."""
        return {"admin_token_sha256": control.token_sha256(control_key, node_id)} if control_key else {}

    def configured() -> list[dict]:
        """The kit hospitals, re-read on every request, so the operator can add one without a restart."""
        return list(yaml.safe_load(Path(cfg.hospitals_file).read_text()) or [])

    def hospitals() -> list[dict]:
        """Everyone who may register, in placement order: the kit hospitals, then the enrolled ones."""
        return configured() + [{"id": r["node_id"], "credential_sha256": r["credential_sha256"], "enrolled": r}
                               for r in store.enrolled()]

    def member_names() -> dict[str, str]:
        """{id: display name} of the hospitals that may still register, as the directory's documents (the current
        and earlier chains) name them; a removed enrolled hospital's name is free again."""
        ids = {str(h["id"]) for h in hospitals()}
        return {m.id: m.display_name or m.id for doc in reversed(store.recent(1000)) for m in doc.members.values()
                if m.id in ids}

    # why this hub cannot take join codes (None: it can); a hub kit made before join codes has neither the
    # `enrollment:` block nor the CA key
    if not cfg.enrollment:
        no_enrollment = f"this hub's directory kit was made before join codes: {OLD_HUB_KIT}"
    elif not cfg.tls_cert:
        no_enrollment = "this directory serves no TLS (`tls:` in its config), and join codes need it"
    elif not Path(cfg.enrollment.ca_key).is_file():
        no_enrollment = f"this hub kit has no CA key at {cfg.enrollment.ca_key}: {OLD_HUB_KIT}"
    else:
        no_enrollment = None
    if no_enrollment:
        log.warning("join codes unavailable: %s", no_enrollment)
    enroller = (None if no_enrollment else
                Enroller(cfg.enrollment, store, signing_key=key, directory_cert=cfg.tls_cert,
                         configured_ids=lambda: [str(h["id"]) for h in configured()], member_names=member_names))

    def audit(event: str, node_id: str | None, detail: dict, sender: str | None = None) -> None:
        """The directory's own log, and the dashboard's audit log."""
        store.log(event, node_id, detail)
        db.audit(node_id="directory", event=event, sender=sender or node_id, detail=detail)

    def require_admin(request: Request) -> None:
        auth = request.headers.get("Authorization", "")
        given = auth[7:] if auth.startswith("Bearer ") else ""
        if admin is None:
            raise HTTPException(503, detail="this directory has no admin API (set admin_token_file)")
        if not given or not hmac.compare_digest(given.encode(), admin.encode()):
            raise HTTPException(401, detail="the hub's admin token is required")

    def require_enrollment() -> Enroller:
        if enroller is None:
            raise HTTPException(503, detail=f"This hub cannot take join codes: {no_enrollment}.")
        return enroller

    def authenticate(request: Request, node_id: str) -> tuple[int, dict | None]:
        """The caller must hold `node_id`'s own credential. Returns its placement rank (and its enrollment)."""
        auth = request.headers.get("Authorization", "")
        given = auth[7:] if auth.startswith("Bearer ") else ""
        for rank, h in enumerate(hospitals()):
            if str(h["id"]) == node_id:
                if given and hmac.compare_digest(credential_hash(given), str(h["credential_sha256"])):
                    return rank, h.get("enrolled")
                store.log("auth_failed", node_id, {"reason": "bad credential"})
                raise HTTPException(401, detail=f"bad credential for {node_id}")
        store.log("auth_failed", node_id, {"reason": "unknown hospital"})
        raise HTTPException(403, detail=f"{node_id} is not a hospital this directory knows")

    def require_any_hospital(request: Request) -> None:
        auth = request.headers.get("Authorization", "")
        given = auth[7:] if auth.startswith("Bearer ") else ""
        if not given or not any(hmac.compare_digest(credential_hash(given), str(h["credential_sha256"]))
                                for h in hospitals()):
            raise HTTPException(401, detail="a hospital credential is required")

    def expected_pins(host: str, port: int) -> list[pinning.Pin]:
        """Whose key may answer at host:port: a member of the current or the previous chain (a leaver)."""
        parties = [(m.id, m.display_name or m.id, m.url, m.tls_pin) for doc in store.recent(2) for m in doc.members.values()]
        return pinning.pins_at(host, port, parties)

    def require_own_key(request: Request, req: RegisterRequest) -> None:
        """A hospital registers a TLS key only by proving it holds it: the connection must present that certificate."""
        if not cfg.tls_cert:
            return
        if not req.tls_spki_sha256:
            raise HTTPException(400, detail="register with tls_spki_sha256, the pin of your TLS certificate's key")
        presented = pinning.peer_spki(request)
        if presented is None:
            store.log("auth_failed", req.node_id, {"reason": "no client certificate"})
            raise HTTPException(401, detail=f"{req.node_id} must connect with its kit's TLS certificate to register")
        if presented != req.tls_spki_sha256:
            store.log("auth_failed", req.node_id, {"reason": "registered key is not the connection's certificate"})
            raise HTTPException(403, detail=f"the TLS key registered for {req.node_id} is not the key of the "
                                            "certificate this registration connected with")

    async def statuses(chain) -> dict[str, dict]:
        """Members' public GET /status (run id, round, stop) - never anything about the model. Unauthenticated:
        an unreachable member, or one whose answer is not a JSON object, is left out."""
        doc = store.latest()

        async def one(m):
            try:
                return m, (await state["client"].get(f"{doc.members[m].url}/status", timeout=3)).json()
            except (httpx.HTTPError, ValueError, KeyError):
                return m, None

        return {m: s for m, s in await asyncio.gather(*(one(m) for m in chain)) if isinstance(s, dict)}

    async def schedule(chain_before, without: str | None = None) -> tuple[str | None, int | None]:
        """The run in progress and the round boundary a change should take effect at (None, None if idle).
        `without`: the hospital being taken out, which has no say in when that happens."""
        latest = store.latest()
        try:
            run_id, at = boundary((await statuses([m for m in chain_before if m != without])).values(),
                                  cfg.margin_rounds)
        except UnclearRun as exc:  # a node retries its registration; the organiser can try again
            store.log("schedule_refused", without, {"reason": str(exc)})
            raise HTTPException(503, detail=f"{exc}: no change scheduled, try again") from exc
        if run_id is None:
            return None, None
        if latest and latest.run_id == run_id and latest.effective_round:
            at = max(at, latest.effective_round + 1)  # one change per boundary, in epoch order
        return run_id, at

    async def issue(chain, members, reason: str, run_id, at) -> tuple[Membership, dict]:
        latest = store.latest()
        doc = Membership(epoch=(latest.epoch if latest else 0) + 1, chain=tuple(chain),
                         members={m: members[m] for m in chain}, effective_round=at, run_id=run_id,
                         reason=reason, prev=latest.digest() if latest else None).signed_by(key)
        store.save(doc)
        # tell every member of the old and new chain (a leaver learns when to stop; a joiner when to start)
        told_ids = list(dict.fromkeys([*(latest.chain if latest else ()), *chain]))
        urls = {**(latest.members if latest else {}), **members}
        results = await asyncio.gather(*(push_membership(state["client"], urls[m].url, doc, "", "directory")
                                         for m in told_ids))
        told = dict(zip(told_ids, results))
        store.log("membership_issued", None, {"epoch": doc.epoch, "chain": list(chain), "reason": reason,
                                              "run_id": run_id, "effective_round": at, "told": told})
        log.info("epoch %d: %s (%s; from round %s of %s) told=%s", doc.epoch, " - ".join(chain), reason, at, run_id, told)
        return doc, told

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        timeout = httpx.Timeout(3.0, connect=1.5)
        state["client"] = (pinning.pinned_client(cfg.ca, cfg.tls_cert, cfg.tls_key, expected_pins, timeout) if cfg.ca
                           else httpx.AsyncClient(timeout=timeout))
        db.start()
        db.ensure_schema()
        log.info("directory up on :%d (%s), %d hospitals known%s", cfg.port, "https" if cfg.tls_cert else "http",
                 len(hospitals()), ", taking join codes" if enroller else "")
        try:
            yield
        finally:
            await state["client"].aclose()
            db.stop()

    app = FastAPI(title="MedChain directory", lifespan=lifespan)
    app.state.store = store

    @app.get("/health")
    async def health():
        # code_ttl_minutes: how long a new join code lasts here (the install scripts tell the person enrolling)
        return {"status": "ok", "service": "directory",
                **({"code_ttl_minutes": enroller.cfg.code_ttl_minutes} if enroller else {})}

    @app.get("/public-key")
    async def public_key():
        return {"public_key": security.public_key_b64(key)}

    @app.get("/membership")
    async def membership(request: Request):
        """The current signed document. Needs any hospital's credential (it lists addresses and keys)."""
        require_any_hospital(request)
        doc = store.latest()
        return {"membership": doc.to_dict() if doc else None}

    @app.post("/register")
    async def register(req: RegisterRequest, request: Request):
        rank, enrolled = authenticate(request, req.node_id)
        if req.public_key:
            try:
                security.parse_public_key(req.public_key)
            except ValueError as exc:
                raise HTTPException(400, detail=str(exc))
        try:
            pinning.check_pin(req.tls_spki_sha256)
        except ValueError as exc:
            raise HTTPException(400, detail=str(exc))
        require_own_key(request, req)
        if not req.url.startswith(("http://", "https://")):
            raise HTTPException(400, detail="url must be http(s)://")
        if enrolled and (req.public_key, req.tls_spki_sha256) != (enrolled["signing_public_key"], enrolled["tls_pin"]):
            store.log("auth_failed", req.node_id, {"reason": "keys differ from the ones it enrolled with"})
            raise HTTPException(403, detail=f"{req.node_id} must register with the keys it enrolled with; to change "
                                            "them, enroll again with a new join code")
        # an enrolled hospital goes by the name it enrolled with, whatever its node says
        name = enrolled["display_name"] if enrolled else req.display_name
        me = Member(req.node_id, req.url.rstrip("/"), req.public_key, name, req.tls_spki_sha256)
        # a hospital's own observer token (an enrolled one's, or a kit's from hospitals.yaml) is re-synced on every
        # registration, so a lost write or a reset Postgres never locks its telemetry out
        token_sha = (enrolled["observer_token_sha256"] if enrolled else
                     next((h.get("observer_token_sha256") for h in configured() if str(h["id"]) == req.node_id), None))
        async with lock:
            removed = store.removal(req.node_id)
            if removed:  # the organiser took it out: a restart does not undo that, and neither does the node's own rejoin
                when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(removed["removed_at"]))
                store.log("removed_refused", req.node_id, {"removed_at": removed["removed_at"]})
                raise HTTPException(403, detail=f"{req.node_id} was removed from the network by "
                                                f"{removed['removed_by'] or 'the organiser'} on {when}; it stays out until "
                                                "the organiser re-admits it (Network tab, Re-admit): ask them to")
            db.hospital_key(node_id=req.node_id, display_name=name or req.node_id,
                            signing_public_key=req.public_key, tls_pin=req.tls_spki_sha256,
                            observer_token_sha256=token_sha, enrolled=bool(enrolled))
            latest = store.latest()
            chain = list(latest.chain) if latest else []
            members = dict(latest.members) if latest else {}
            gone = store.departure(req.node_id) if req.node_id not in chain else None
            if gone and not req.rejoin:  # it chose to leave: a restart, a reboot or a re-install does not undo that
                when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(gone["left_at"]))
                audit("rejoin_refused", req.node_id, {"left_at": gone["left_at"], "epoch": gone["epoch"]})
                raise HTTPException(409, detail=f"{req.node_id} left the network on {when} and is not re-admitted "
                                                "automatically; to come back, its operator runs `python -m node.leave "
                                                "--rejoin` in its node, then starts it again")
            if gone:
                store.clear_left(req.node_id)
                audit("rejoined", req.node_id, {"left_at": gone["left_at"]})
            if req.node_id in chain:
                if members[req.node_id] == me:  # a restart: same address, same key
                    store.log("registered", req.node_id, {"epoch": latest.epoch, "change": "none"})
                    return {"membership": latest.to_dict(), "joined": False, **control_sha(req.node_id)}
                rekeyed = members[req.node_id].tls_pin != me.tls_pin
                members[req.node_id] = me  # only its address or key changed: no round boundary needed
                doc, told = await issue(chain, members, f"{req.node_id} re-registered at {me.url}"
                                        + (" with a new TLS key" if rekeyed else ""), None, None)
                return {"membership": doc.to_dict(), "joined": False, "told": told, **control_sha(req.node_id)}
            run_id, at = await schedule(chain)
            members[req.node_id] = me
            if run_id is None:  # nothing in flight: keep the configured order
                order = {str(h["id"]): i for i, h in enumerate(hospitals())}
                chain = sorted(chain + [req.node_id], key=lambda m: order.get(m, len(order)))
                where = f"position {chain.index(req.node_id) + 1} (configured order; no run in progress)"
            else:  # mid-run: append only, so nobody else's head/tail role changes
                chain = chain + [req.node_id]
                where = f"appended at position {len(chain)} (run {run_id} in progress)"
            doc, told = await issue(chain, members, f"{req.node_id} joined: {where}", run_id, at)
            store.log("joined", req.node_id, {"epoch": doc.epoch, "rank": rank, "where": where, "effective_round": at})
            return {"membership": doc.to_dict(), "joined": True, "told": told, **control_sha(req.node_id)}

    async def take_out(node_id: str, verb: str, minimum: int = MIN_CHAIN) -> tuple[Membership, dict, list[str], int | None]:
        """Schedule the chain without `node_id`; its two neighbours bridge to each other. Call holding `lock`."""
        latest = store.latest()
        if latest is None or node_id not in latest.chain:
            raise HTTPException(409, detail=f"{node_id} is not in the chain")
        chain = [m for m in latest.chain if m != node_id]
        if len(chain) < minimum:
            raise HTTPException(409, detail=f"a chain needs at least {MIN_CHAIN} hospitals")
        i = latest.chain.index(node_id)
        bridge = [latest.chain[j] for j in (i - 1, i + 1) if 0 <= j < len(latest.chain)]
        run_id, at = await schedule(latest.chain, without=node_id)
        members = {m: v for m, v in latest.members.items() if m != node_id}
        how = (f"{' and '.join(bridge)} bridge to each other" if len(bridge) == 2 else
               f"{bridge[0]} is left alone until another hospital joins" if len(chain) == 1 else
               f"{bridge[0]} becomes the chain end" if bridge else "the chain is empty")
        doc, told = await issue(chain, members, f"{node_id} {verb}: {how}", run_id, at)
        return doc, told, bridge, at

    @app.post("/leave")
    async def leave(req: LeaveRequest, request: Request):
        authenticate(request, req.node_id)
        async with lock:
            doc, told, bridge, at = await take_out(req.node_id, "left")
            store.mark_left(req.node_id, doc.epoch)  # it is not re-admitted until it asks to rejoin
            store.log("left", req.node_id, {"epoch": doc.epoch, "bridge": bridge, "effective_round": at})
            return {"membership": doc.to_dict(), "told": told}

    @app.post("/admin/members/{node_id}/remove")
    async def remove_member(node_id: str, req: Remove, request: Request):
        """The organiser takes a hospital out on its behalf: one that is off or gone cannot call /leave itself.
        An enrolled hospital is also forgotten (its credential stops working and its name is free again); a kit
        hospital stays in hospitals.yaml but is kept out: its registrations are refused, even after a restart,
        until the organiser re-admits it (/readmit). Unlike /leave, this may leave a hospital alone in the chain:
        it waits there, unable to start a run, until another one joins."""
        require_admin(request)
        async with lock:
            latest = store.latest()
            in_chain = latest is not None and node_id in latest.chain
            doc = told = None
            if in_chain:  # first: if no change can be scheduled (a 503), the hospital is not forgotten either
                doc, told, bridge, at = await take_out(node_id, f"was removed by {req.removed_by or 'the organiser'}",
                                                       minimum=0)
            forgotten = store.remove_enrolled(node_id)
            if forgotten:
                db.hospital_forgotten(node_id=node_id)
                store.clear_left(node_id)
            if not in_chain and not forgotten:
                raise HTTPException(404, detail=f"{node_id} is neither in the chain nor an enrolled hospital")
            kept_out = not forgotten  # a kit hospital: it may register again, so it is refused until re-admitted
            if kept_out:
                store.mark_removed(node_id, req.removed_by, doc.epoch)
            db.member_removed(node_id=node_id)  # the dashboard's model gate stops counting it
            db.hospital_removed(node_id=node_id, removed_by=req.removed_by, readmittable=kept_out)
            audit("member_removed", node_id, {"by": req.removed_by, "node_id": node_id, "from_chain": in_chain, "forgotten": forgotten,
                                              "kept_out": kept_out,
                                              **({"epoch": doc.epoch, "bridge": bridge, "effective_round": at}
                                                 if doc else {})}, sender=req.removed_by)
            return {"node_id": node_id, "removed_from_chain": in_chain, "forgotten": forgotten, "kept_out": kept_out,
                    "epoch": doc.epoch if doc else None, "told": told}

    @app.post("/admin/members/{node_id}/readmit")
    async def readmit_member(node_id: str, req: Readmit, request: Request):
        """The organiser lets a removed kit hospital back. Nothing is scheduled here: its node keeps retrying its
        registration, and the next one places it like any hospital that joins."""
        require_admin(request)
        async with lock:
            removed = store.removal(node_id)
            if removed is None or not store.clear_removed(node_id):
                raise HTTPException(404, detail=f"{node_id} is not a removed hospital")
            db.hospital_readmitted(node_id=node_id)
            audit("member_readmitted", node_id, {"by": req.readmitted_by, "removed_at": removed["removed_at"],
                                                 "removed_by": removed["removed_by"]}, sender=req.readmitted_by)
            return {"node_id": node_id, "readmitted": True}

    @app.post("/admin/members/{node_id}/leave")
    async def relay_leave(node_id: str, req: Remove, request: Request):
        """The organiser asks a running hospital to leave at the next round boundary: relayed to its own
        POST /membership/leave over a connection that presents the directory's certificate, so it leaves exactly
        as `python -m node.leave` would (it tells its neighbours too). Not under the lock: the node calls /leave."""
        require_admin(request)
        latest = store.latest()
        member = latest.members.get(node_id) if latest is not None and node_id in latest.chain else None
        if member is None:
            raise HTTPException(404, detail=f"{node_id} is not in the chain")
        try:
            resp = await state["client"].post(f"{member.url}/membership/leave", timeout=30)
        except httpx.HTTPError as exc:
            raise HTTPException(502, detail=f"{node_id} is unreachable ({type(exc).__name__}): use Remove instead")
        try:
            body = resp.json()
        except ValueError:
            body = {"detail": resp.text[:200]}
        audit("leave_relayed", node_id, {"by": req.removed_by, "node_id": node_id, "status": resp.status_code}, sender=req.removed_by)
        if resp.status_code != 200:
            raise HTTPException(502, detail=f"{node_id} refused the leave ({resp.status_code}): "
                                            f"{body.get('detail', body)}")
        return body

    @app.get("/events")
    async def events(request: Request, limit: int = 100):
        require_any_hospital(request)
        return {"events": store.events(limit)}

    # -- join codes -----------------------------------------------------------------------------
    @app.post("/enroll")
    async def enroll(request: Request):
        """A new hospital, with a join code (directory/enroll.py). No credential: the code is the credential."""
        e = require_enrollment()
        raw = await request.body()
        req: dict = {}
        try:
            if len(raw) > MAX_ENROLL_BYTES:
                raise EnrollmentError(413, "enrollment request too large")
            try:
                req = json.loads(raw)
            except ValueError:
                req = None
            if not isinstance(req, dict):
                req = {}
                raise EnrollmentError(400, "the enrollment request is not a JSON object")
            answer, record = e.enroll(req)
        except EnrollmentError as exc:
            audit("enroll_rejected", None, {"code_id": str(req.get("code_id", ""))[:8],
                                            "display_name": " ".join(str(req.get("display_name", "")).split())[:80],
                                            "reason": exc.detail, "client": request.client.host if request.client else None})
            raise HTTPException(exc.status, detail=exc.detail)
        audit("enrolled", record["node_id"], {"code_id": record["code_id"], "display_name": record["display_name"],
                                              "data_slice": record["data_slice"], "tls_pin": record["tls_pin"],
                                              "client": request.client.host if request.client else None})
        db.hospital_key(node_id=record["node_id"], display_name=record["display_name"],
                        signing_public_key=record["signing_public_key"], tls_pin=record["tls_pin"],
                        observer_token_sha256=record["observer_token_sha256"], enrolled=True)
        log.info("enrolled %s as %s (code %s)", record["display_name"], record["node_id"], record["code_id"])
        return answer

    @app.post("/admin/join-codes")
    async def create_code(req: NewCode, request: Request):
        require_admin(request)
        e = require_enrollment()
        try:
            out = e.create_code(req.created_by, req.ttl_minutes, req.data_slice)
        except EnrollmentError as exc:
            raise HTTPException(exc.status, detail=exc.detail)
        audit("join_code_created", None, {"code_id": out["code_id"], "expires_at": out["expires_at"],
                                          "data_slice": out["data_slice"], "by": req.created_by}, sender=req.created_by)
        return out

    @app.get("/admin/join-codes")
    async def list_codes(request: Request):
        require_admin(request)
        e = require_enrollment()
        return {"codes": [{**c, "state": e.state(c)} for c in store.codes()], "slices": e.slices(),
                "demo_data": e.cfg.demo_data,
                "ttl_minutes": e.cfg.code_ttl_minutes,
                "hospitals": [{k: r[k] for k in ("node_id", "display_name", "data_slice", "code_id", "enrolled_at")}
                              for r in store.enrolled()]}

    @app.post("/admin/join-codes/{code_id}/revoke")
    async def revoke_code(code_id: str, req: Revoke, request: Request):
        require_admin(request)
        require_enrollment()
        if not store.revoke_code(code_id, req.revoked_by):
            raise HTTPException(409, detail=f"join code {code_id} is not active (unknown, used or already revoked)")
        audit("join_code_revoked", None, {"code_id": code_id, "by": req.revoked_by}, sender=req.revoked_by)
        return {"code_id": code_id, "state": "revoked"}

    return app
