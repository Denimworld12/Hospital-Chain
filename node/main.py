"""MedChain hospital node (FastAPI).

Endpoints
    GET  /health          liveness
    GET  /status          identity, neighbours, current run state
    POST /round/start     start (or join) a training run; floods to neighbours
    POST /round/pause     pause at the next round boundary; floods
    POST /round/resume    resume a paused run; floods
    POST /round/stop      end the run now (the organiser's Stop, e.g. while the run waits for a hospital
                          that has gone); floods
    POST /update          receive a neighbour's update (the engine's packet bytes; a body longer than the
                          engine's largest packet is refused unread (413), a malformed or out-of-range one
                          before it is buffered (400))
    GET  /snapshot        ADMM engines: my full theta_hat for a restarted/drifted/new neighbour
    GET  /metrics         this node's per-round metrics for the current/last run
    GET  /model           this node's model status: run, round, residual, convergence and its score on its
                          own held-out patients (numbers only); with ?weights=true, the weights themselves,
                          and only once a run has finished at consensus and the organiser released it
    POST /model/release   the organiser's end-of-run signal for one run (control token; see is_final)
    GET  /membership      my current (and scheduled) membership documents, as the directory signed them
    POST /membership      take a directory-signed membership document (from the directory or a peer)
    POST /membership/rejoin
                          a restarted neighbour asks to rejoin from its saved chain while the directory
                          is down; accepted only for an unchanged chain epoch and its pinned TLS key
    POST /membership/leave
                          planned departure: ask the directory to take me out of the chain at the next
                          round boundary, and tell my neighbours so they bridge to each other. The leave
                          is kept (node/left.py): after a restart the node does not register again
    POST /assess, /assess/pdf, /assess/ecg, /assess/ecg/pdf
                          per-patient risk assessment (node/assess/routes.py)

Identity comes from the environment and the optional YAML named by $NODE_CONFIG
(node/settings.py). With a `directory:` block the node registers at start (POST
<directory>/register with its own credential) and its chain comes from the directory's
signed documents; training never waits for the directory, so a directory outage only
blocks joins and leaves. Telemetry is pushed to the observer service (node/writer.py).

Who may call what
    peers         /update, /snapshot, GET /membership, /membership/rejoin: with TLS, only a chain member
                  whose client certificate carries the key on record for it (require_caller); without TLS
                  (development, static demos), the shared secret
    /round/*      the dashboard, with this node's own control token (X-MedChain-Admin, node/control.py;
                  never the hub's admin token. The node holds only its SHA-256, from the directory or its
                  config, and the token opens no other node and not the directory), or a neighbour forwarding the flood, with its
                  pinned certificate (without TLS: the shared secret). The shared secret alone no longer
                  starts or stops runs on a TLS network, and a caller with no certificate cannot. Known
                  limit until k-of-n run control: a current or scheduled neighbour presenting its own
                  pinned certificate can still call /round/stop, /pause and /resume on this node, which
                  floods them on.
    /assess*, GET /model, POST /model/release
                  the dashboard, with this node's control token (without TLS: also the shared secret)
    /membership/leave
                  only this node itself: a loopback call that presents this node's own certificate
                  (`python -m node.leave`; without TLS, the shared secret), or the directory relaying
                  the organiser's request with its pinned certificate. Another hospital cannot take
                  this one out.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import logging
import os
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

import httpx
import numpy as np
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sklearn.metrics import roc_auc_score

from . import discovery, left, pinning, proof, rejoin, security, wire
from .assess.routes import Assessor, build_router as build_assess_router
from .config import NodeConfig, load_config
from .db import Database, NullDatabase
from .engine import NeighborUpdate
from .engines import build_engine, build_runner
from .membership import Membership, parse_log_head
from .runner import Runner, new_run_id
from .trainer import FEATURE_NAMES, LocalTrainer
from .writer import DbWriter, ObserverSink, token_not_accepted_yet

log = logging.getLogger("medchain.node")

PROOF_INTERVAL_S = float(os.environ.get("PROOF_INTERVAL_S", "10"))
# how often a registered node checks whether a membership epoch has taken it out of the chain (in memory, cheap)
DROPPED_POLL_S = 2.0


class StartRequest(BaseModel):
    run_id: str | None = None
    rounds: int | None = Field(default=None, ge=1, le=500)
    origin: str | None = None
    initiated_by: str | None = None
    # a start the organiser forced past stale chain members (the dashboard's "Start anyway"): who, and which
    forced_by: str | None = Field(default=None, max_length=200)
    forced_past: list[dict] | None = Field(default=None, max_length=500)


class ReleaseRequest(BaseModel):
    run_id: str = Field(min_length=1, max_length=128)


class RejoinRequest(BaseModel):
    node_id: str
    epoch: int
    digest: str | None = None  # digest of its saved document for that epoch (absent from nodes before L0)


class ControlRequest(BaseModel):
    op_id: str | None = None
    origin: str | None = None


async def read_capped(request: Request, limit: int) -> bytes | None:
    """The request body, or None as soon as it is known to be longer than `limit` (never buffered past it)."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        return None
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def observer_sink(cfg: NodeConfig) -> ObserverSink:
    timeout = httpx.Timeout(cfg.http.read_timeout_s, connect=cfg.http.connect_timeout_s)
    if cfg.tls:  # the observer is pinned like the directory: its key comes from the kit
        pins = [("observer", "the observer", cfg.observer.url, cfg.observer.tls_pin)]
        client = pinning.pinned_sync_client(cfg.tls.ca, cfg.tls.cert, cfg.tls.key,
                                            lambda host, port: pinning.pins_at(host, port, pins), timeout)
    else:
        client = httpx.Client(timeout=timeout)
    return ObserverSink(cfg.observer.url, cfg.observer.token, cfg.node_id, client)


def create_app(cfg: NodeConfig | None = None, database: Database | None = None) -> FastAPI:
    cfg = cfg or load_config()
    if database is None:  # telemetry: the observer service; Postgres directly only without one (node/writer.py)
        dsn = os.environ.get("DATABASE_URL")
        database = observer_sink(cfg) if cfg.observer else Database(dsn) if dsn else NullDatabase()
    trainer = LocalTrainer(
        cfg.data_slice,
        test_fraction=cfg.training.test_fraction,
        seed=cfg.training.seed,
        learning_rate=cfg.training.learning_rate,
        local_epochs=cfg.training.local_epochs,
        mapping=cfg.data_mapping,
    )
    engine = build_engine(cfg, trainer)
    assessor = Assessor(cfg.assess.tabular_model, cfg.assess.ecg_model)
    db = DbWriter(database, audit_db=Path(cfg.state_dir) / "audit.db")
    started_at = time.time()
    state: dict = {}
    signing_key = security.load_signing_key(cfg.signing_key) if cfg.signing_key else None
    directory_key = security.parse_public_key(cfg.directory.public_key) if cfg.directory else None
    if signing_key is None:
        log.warning("%s has no signing_key: /update packets are neither signed nor verified (development only)",
                    cfg.node_id)

    directory_pin = cfg.directory.tls_pin if cfg.directory and cfg.tls else None
    own_pin = pinning.cert_file_pin(cfg.tls.cert) if cfg.tls else None

    # My control token (the dashboard's credential on this node), as its SHA-256: from my config, and from the directory
    # when I register (kept in my state dir, so a restart while the directory is down still knows it)
    admin_file = Path(cfg.state_dir) / "admin_token.sha256"

    def admin_hashes() -> list[str]:
        known = [cfg.admin_token_sha256, state.get("admin_sha")]
        return [h for h in known if h]

    def remember_admin(digest: str | None) -> None:
        if not digest or digest == state.get("admin_sha"):
            return
        state["admin_sha"] = digest
        try:
            admin_file.parent.mkdir(parents=True, exist_ok=True)
            admin_file.write_text(digest + "\n")
        except OSError as exc:
            log.warning("could not keep my control token's hash in %s: %s", admin_file, exc)

    try:
        state["admin_sha"] = admin_file.read_text().strip() or None
    except OSError:
        pass

    def expected_pins(host: str, port: int) -> list[pinning.Pin]:
        """Whose key may answer at host:port: the directory (pinned by my kit) or a member of my signed chain."""
        parties = [("directory", "the directory", cfg.directory.url, directory_pin)] if cfg.directory else []
        if cfg.observer and cfg.tls:  # the proof-of-origin messages go to the observer on this client
            parties.append(("observer", "the observer", cfg.observer.url, cfg.observer.tls_pin))
        if "runner" in state:
            parties += state["runner"].known_parties()
        return pinning.pins_at(host, port, parties)

    def require_caller(request: Request, claimed: str, member, run_id: str | None = None,
                       round_num: int | None = None) -> None:
        """Mutual pinning: the caller's client certificate must carry the key on record for the hospital it claims."""
        if not cfg.tls:
            return
        pin = pinning.Pin(claimed, (member.display_name or claimed) if member else claimed,
                          member.tls_pin if member else None)
        problem = pinning.caller_problem(pinning.peer_spki(request), pin)
        if problem:
            code, reason = problem
            db.audit(node_id=cfg.node_id, event="tls_pin_mismatch", run_id=run_id, round_num=round_num, sender=claimed,
                     receiver=cfg.node_id, detail={"path": request.url.path, "reason": reason})
            raise HTTPException(code, detail=reason)

    async def heartbeat_loop(runner: Runner) -> None:
        while True:
            db.heartbeat(cfg.node_id, runner.run_id, runner.state, runner.current_round)
            await asyncio.sleep(cfg.timing.heartbeat_interval_s)

    async def proof_loop(runner: Runner, prover: proof.Prover) -> None:
        """Signed facts about this machine, for the dashboard (node/proof.py). Never waited for by training."""
        started = time.monotonic()
        while True:
            await asyncio.sleep(PROOF_INTERVAL_S)  # the first one after registration has had a moment
            try:
                body, headers = prover.message(await proof.neighbour_rtts(runner.client, runner.neighbours))
                resp = await runner.client.post(f"{cfg.observer.url}/proof", content=body,
                                                headers={**headers, "Authorization": f"Bearer {cfg.observer.token}"})
                if token_not_accepted_yet(resp.status_code, started):  # the hub is still learning our token
                    log.debug("proof-of-origin message not accepted yet: %s %s", resp.status_code, resp.text[:200])
                elif resp.status_code != 200:
                    log.warning("observer refused my proof-of-origin message: %s %s", resp.status_code, resp.text[:200])
            except httpx.HTTPError as exc:
                log.debug("proof-of-origin message not delivered: %s", exc)

    def tell_chain_to_pause() -> None:
        """A fork was detected (membership_equivocation): pause the run on the rest of the chain too."""
        if runner().run_id is not None:
            state["alarm"] = asyncio.create_task(
                control("pause", ControlRequest(op_id=f"equivocation-{secrets.token_hex(6)}")))

    def equivocation(kind: str, epoch: int, mine: str, theirs: str, source: str) -> None:
        if runner().equivocation(kind, epoch, mine, theirs, source):
            tell_chain_to_pause()

    def take_membership(doc: Membership, via: str) -> str:
        """Verify the directory's signature, then apply or schedule the document."""
        if directory_key is None:
            raise HTTPException(409, detail=f"{cfg.node_id} has a static chain (no directory configured)")
        try:
            doc.verify(directory_key)
        except security.SignatureError as exc:
            db.audit(node_id=cfg.node_id, event="membership_rejected", detail={"via": via, "reason": str(exc)})
            raise HTTPException(403, detail=f"membership document not signed by the directory: {exc}")
        known = len(runner().equivocations)
        outcome = runner().offer_membership(doc, via)
        if outcome == "equivocation":
            if len(runner().equivocations) > known:  # a fork seen for the first time
                tell_chain_to_pause()
        elif outcome != "stale":
            log.info("membership epoch %d via %s: %s", doc.epoch, via, outcome)
        return outcome

    async def rejoin_from_saved(r: Runner) -> str:
        """The directory is down: offer my saved chain to my saved neighbours (node/rejoin.py)."""
        reason = rejoin.check_self(cfg, r.saved, r.public_key)
        if reason:
            attempt = rejoin.Attempt("unusable", reason=reason)
        else:
            attempt = await rejoin.ask_neighbours(r.client, cfg, r.saved)
        if attempt.outcome != "unreachable":
            db.audit(node_id=cfg.node_id, event=f"rejoin_{attempt.outcome}",
                     detail={"epoch": attempt.epoch, "neighbours": attempt.answers, "reason": attempt.reason})
        if attempt.outcome == "accepted":
            log.warning("directory unreachable; my neighbours accepted my saved chain (epoch %d): rejoining",
                        attempt.epoch)
            docs, r.saved = r.saved, []
            for doc in docs:
                take_membership(doc, "saved membership, accepted by my neighbours")
        elif attempt.outcome in ("refused", "unusable"):
            log.warning("cannot rejoin from my saved chain (%s); waiting for the directory",
                        attempt.reason or attempt.answers)
            r.saved = []
        return attempt.outcome

    def stay_out(rec: dict, why: str) -> None:
        """This hospital left the network (node/left.py): it does not register, and stays idle."""
        line = left.describe(cfg, rec)
        state["registration"] = {"state": "left", "detail": line}
        log.warning("%s", line)
        db.audit(node_id=cfg.node_id, event="left_stays_out", detail={"why": why, "left_at": rec.get("left_at")})

    async def stay_registered(r: Runner, come_back: bool = False) -> None:
        """Register, then keep watch: a membership epoch that takes this hospital out without it leaving (the
        organiser removed it) sends it back to registering. The directory refuses it while it is removed, and the
        retry every 15 s picks up a Re-admit without a restart (directory/app.py readmit_member)."""
        started = time.monotonic()
        while await register_with_directory(r, come_back):
            come_back = False
            if not await taken_out(r):
                return
            # at most one fresh registration every 15 s, even if one that succeeds leaves it out again
            await asyncio.sleep(max(0.0, 15.0 - (time.monotonic() - started)))
            started = time.monotonic()

    async def taken_out(r: Runner) -> bool:
        """Wait until this registered hospital is out of the chain, with no scheduled epoch placing it (its
        registration always places it: in the chain, or from a later round). False if it left on its own."""
        while True:
            await asyncio.sleep(DROPPED_POLL_S)
            if (state.get("registration") or {}).get("state") == "left":
                return False
            if r.in_chain or any(d.has(cfg.node_id) for d in r._pending):
                continue
            rec = left.read(cfg)
            if rec and rec["left"]:
                return False
            log.warning("membership epoch %d takes %s out of the chain; registering again, so a re-admit by "
                        "the organiser is picked up", r.epoch, cfg.node_id)
            db.audit(node_id=cfg.node_id, event="taken_out_of_chain", detail={"epoch": r.epoch})
            state["registration"] = {"state": "retrying", "detail": f"taken out of the chain at epoch {r.epoch}"}
            return True

    async def register_with_directory(r: Runner, come_back: bool = False) -> bool:
        """Register (retrying while the directory is unreachable), then join or rejoin the chain's run.
        False if this hospital left the network (it stays out), True once registered.

        While the directory is unreachable, a restarted node may rejoin from its saved chain if its
        neighbours vouch that the chain is unchanged; it keeps registering in the background either way.
        A directory that answers but refuses the registration is never bypassed this way.
        `come_back`: this hospital left and its operator asked to rejoin (`python -m node.leave --rejoin`)."""
        joined, doc, rejoined = False, None, False
        r.saved = rejoin.load(r.state_file, directory_key) if r.state_file and directory_key else []
        r.remember(r.saved)  # what I held before the restart: the directory must not contradict it
        delay = 1.0
        while doc is None:
            try:
                doc, joined, admin_sha = await discovery.register(r.client, cfg, r.public_key, trainer.n_patients,
                                                                  r.tls_pin, rejoin=come_back)
                remember_admin(admin_sha)
                state["registration"] = {"state": "registered", "detail": None}
                if come_back:
                    left.clear(cfg)
                    db.audit(node_id=cfg.node_id, event="rejoined_network", detail={"epoch": doc.epoch})
                break
            except discovery.DirectoryError as exc:
                if exc.status == discovery.LEFT_STATUS:  # the directory has this hospital's leave on record
                    rec = {"left": True, "left_at": None, "by": "directory", "detail": str(exc)}
                    try:
                        left.record_left(cfg, by="directory", detail=str(exc))
                        rec = left.read(cfg) or rec
                    except OSError as write_exc:
                        log.warning("could not keep the leave in %s: %s", left.path(cfg), write_exc)
                    stay_out(rec, f"the directory refused: {exc}")
                    return False
                if pinning.is_pin_error(exc):
                    db.audit(node_id=cfg.node_id, event="tls_pin_mismatch", receiver="directory",
                             detail={"reason": str(exc.__cause__ or exc)})
                log.warning("directory registration failed (%s); retrying in %.0fs", exc, delay)
                # refused (401/403): the directory does not know this hospital's credential or keys any more,
                # e.g. the organiser removed it; the install scripts tell the person instead of reporting success
                state["registration"] = {"state": "refused" if exc.status in (401, 403) else "retrying",
                                         "detail": str(exc)}
                unreachable = exc.unreachable
            if unreachable and r.saved and await rejoin_from_saved(r) == "accepted":
                rejoined = True
                if r.in_chain:
                    await r.rejoin()
            await asyncio.sleep(delay)
            delay = min(delay * 2, 15.0)
        r.saved = []
        take_membership(doc, "directory registration")
        if rejoined:
            return True
        if joined and doc.run_id and doc.effective_round and r.in_chain:
            outcome = await r.join_run(doc)
            log.info("join of run %s: %s", doc.run_id, outcome)
        elif r.in_chain:  # restarted mid-run: rejoin it (ADMM from its checkpoint, gossip with a fresh model)
            await r.rejoin()
        return True

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        timeout = httpx.Timeout(cfg.http.read_timeout_s, connect=cfg.http.connect_timeout_s)
        if cfg.tls:  # every TLS connection is pinned to the key on record for whoever we dial (node/pinning.py)
            client = pinning.pinned_client(cfg.tls.ca, cfg.tls.cert, cfg.tls.key, expected_pins, timeout)
        else:
            client = httpx.AsyncClient(timeout=timeout)
        runner = build_runner(cfg, engine, db, client, signing_key=signing_key)
        state["runner"] = app.state.runner = runner
        db.start()
        db.ensure_schema()
        nbs = [n.id for n in runner.neighbours]
        db.register_node(node_id=cfg.node_id, display_name=cfg.display_name, url=cfg.advertise_url,
                         patients=trainer.n_patients, neighbours=nbs, engine=engine.label)
        m = runner.membership
        db.membership(node_id=cfg.node_id, epoch=m.epoch, chain=list(m.chain), neighbours=nbs, in_chain=runner.in_chain,
                      membership_round=None)
        db.audit(node_id=cfg.node_id, event="node_registered",
                 detail={"engine": engine.label, "patients": trainer.n_patients,
                         "skipped_rows": trainer.n_skipped, "neighbours": nbs,
                         "directory": cfg.directory.url if cfg.directory else None, "tls": bool(cfg.tls),
                         "signed_updates": signing_key is not None})
        hb = asyncio.create_task(heartbeat_loop(runner))
        if cfg.observer and signing_key is not None:
            state["proof"] = asyncio.create_task(proof_loop(runner, proof.Prover(
                cfg.node_id, signing_key, trainer.n_patients, cfg.image_version)))
        rec = left.read(cfg) if cfg.directory else None
        if rec and rec["left"]:  # this hospital left: a restart must not put it back in the chain
            stay_out(rec, "left before this start")
        elif cfg.directory:
            state["rejoin"] = asyncio.create_task(stay_registered(runner, come_back=bool(rec and rec.get("rejoin"))))
        else:  # restarted mid-run (ADMM: a checkpoint on the volume): rejoin the run my neighbours still hold
            state["rejoin"] = asyncio.create_task(runner.rejoin())
        log.info("%s (%s) up on :%d (%s) with %d patients, neighbours=%s, engine=%s", cfg.display_name, cfg.node_id,
                 cfg.port, cfg.scheme, trainer.n_patients, nbs, engine.label)
        try:
            yield
        finally:
            hb.cancel()
            for t in (state.get("rejoin"), state.get("fetch"), state.get("proof"), state.get("alarm")):
                if t:
                    t.cancel()
            await runner.shutdown()
            await client.aclose()
            db.stop()

    app = FastAPI(title=f"MedChain node {cfg.node_id}", lifespan=lifespan)

    def runner() -> Runner:
        return state["runner"]

    def secret_ok(request: Request) -> bool:
        given = request.headers.get(wire.H_SECRET, "")
        return bool(cfg.shared_secret) and secrets.compare_digest(given.encode(), cfg.shared_secret.encode())

    def admin_ok(request: Request) -> bool:
        given = request.headers.get(wire.H_ADMIN, "")
        if not given:
            return False
        digest = hashlib.sha256(given.encode()).hexdigest()
        return any(secrets.compare_digest(digest, h) for h in admin_hashes())

    def refuse(request: Request, code: int, reason: str, event: str = "call_refused"):
        db.audit(node_id=cfg.node_id, event=event, sender=request.headers.get(wire.H_SENDER), receiver=cfg.node_id,
                 detail={"path": request.url.path, "reason": reason,
                         "client": request.client.host if request.client else None})
        raise HTTPException(code, detail=reason)

    def require_peer(request: Request) -> None:
        """Peer endpoints. With TLS each one pins the caller's client certificate itself (require_caller) and the
        shared secret grants nothing; without TLS the secret is the only check."""
        if not cfg.tls and not secret_ok(request):
            raise HTTPException(401, detail="missing or invalid shared secret")

    def require_admin(request: Request) -> None:
        """/assess* and GET /model: the dashboard, with my control token."""
        if admin_ok(request) or (not cfg.tls and secret_ok(request)):
            return
        raise HTTPException(401, detail="needs this node's control token (X-MedChain-Admin), which the dashboard holds")

    def require_control(request: Request) -> None:
        """/round/*: the dashboard (my control token), or a neighbour forwarding the flood with its pinned
        certificate. The shared secret alone no longer starts or stops anything on a TLS network. Known
        limit until k-of-n run control: an adjacent hospital with its own pinned certificate can still
        stop, pause or resume runs through this node."""
        if admin_ok(request):
            return
        if not cfg.tls:
            if secret_ok(request):
                return
            refuse(request, 401, "needs this node's control token (X-MedChain-Admin) or the shared secret")
        sender = request.headers.get(wire.H_SENDER, "")
        peer = runner().peer(sender) if sender else None
        if peer is None:
            refuse(request, 401 if not sender else 403,
                   "round control needs this node's control token (the dashboard) or a neighbour's pinned certificate"
                   if not sender else f"{sender} is not a neighbour of {cfg.node_id}")
        require_caller(request, sender, peer)

    def is_loopback(request: Request) -> bool:
        try:
            return bool(request.client) and ipaddress.ip_address(request.client.host).is_loopback
        except ValueError:
            return False

    def require_self_or_directory(request: Request) -> None:
        """/membership/leave: only this node's own operator (a loopback call presenting this node's certificate, as
        `python -m node.leave` makes; without TLS, the shared secret) or the directory, relaying the organiser's
        request with its pinned key. Another hospital's key, the shared secret alone or no certificate: refused."""
        if cfg.tls:
            presented = pinning.peer_spki(request)
            if presented and presented == own_pin and is_loopback(request):
                return
            if presented and directory_pin and not pinning.caller_problem(
                    presented, pinning.Pin("directory", "the directory", directory_pin)):
                return
        elif is_loopback(request) and secret_ok(request):
            return
        refuse(request, 403, f"only {cfg.node_id} itself (python -m node.leave on its own machine) or the directory "
                             f"can take {cfg.node_id} out of the chain", event="leave_refused")

    peer_only = [Depends(require_peer)]
    admin_only = [Depends(require_admin)]
    control_only = [Depends(require_control)]
    app.include_router(build_assess_router(cfg.node_id, cfg.display_name, assessor, admin_only))

    def peer_headers() -> dict[str, str]:
        return {wire.H_SENDER: cfg.node_id, **({wire.H_SECRET: cfg.shared_secret} if cfg.shared_secret else {})}

    async def flood(path: str, payload: dict, exclude: str | None) -> dict[str, str]:
        async def one(n):
            try:
                resp = await runner().client.post(f"{n.url}{path}", json=payload, headers=peer_headers())
                return n.id, str(resp.json().get("status", resp.status_code))
            except (httpx.HTTPError, ValueError) as exc:
                return n.id, f"unreachable ({type(exc).__name__})"

        results = await asyncio.gather(*(one(n) for n in runner().neighbours if n.id != exclude))
        return dict(results)

    @app.get("/health")
    async def health():
        # the image's version (IMAGE_VERSION, "dev" for a local build): which release a remote node runs
        return {"status": "ok", "node_id": cfg.node_id, "image_version": cfg.image_version}

    @app.get("/status")
    async def status():
        r = runner()
        return {
            "node_id": cfg.node_id,
            "display_name": cfg.display_name,
            "engine": engine.label,
            "engine_name": cfg.engine,
            "patients": trainer.n_patients,
            "skipped_rows": trainer.n_skipped,  # rows of the export the data schema could not use (a count only)
            "n_train": len(trainer.y_train),
            "n_test": len(trainer.y_test),
            "bits": getattr(engine, "bits", 64),
            "rho": cfg.rho,
            "chain": list(r.membership.chain),
            "in_chain": r.in_chain,
            "epoch": r.epoch,
            "epoch_start_round": r.epoch_start_round,
            "log_head": r.log_head,
            "equivocations": r.equivocations,
            "pending_epochs": [{"epoch": d.epoch, "effective_round": d.effective_round, "chain": list(d.chain)}
                               for d in r._pending],
            "position": r.membership.chain.index(cfg.node_id) + 1 if r.in_chain else None,
            "tls": bool(cfg.tls),
            "signed_updates": signing_key is not None,
            **({"group": engine.pos.group if r.in_chain else None, "d": engine.d, "model": engine.spec.architecture,
                "model_spec": engine.spec_hash, "model_spec_detail": engine.spec.describe(engine.n_features),
                "stop_at": r.stop_at,
                "converged_round": r.converged_round} if cfg.is_admm else {}),
            "neighbours": [{"id": n.id, "url": n.url, "last_send": r.neighbour_status.get(n.id)} for n in r.neighbours],
            # 2: GET /model carries no weights unless ?weights=true after a released run at consensus (older nodes
            # send their weights on every GET /model, so the dashboard reads only /status from them)
            "model_api": 2,
            "run_id": r.run_id,
            "run_state": r.state,
            "current_round": r.current_round,
            "total_rounds": r.total_rounds,
            "uptime_s": round(time.time() - started_at, 1),
            # R15: the run is holding for a member that stopped answering (whom, since when, when it gives up), and
            # why a run ended when it ended at the wait limit; both None otherwise (node/runner.py, Runner._hold)
            "waiting": r.waiting,
            "run_end": r.run_end,
            # with a directory: registered / retrying / refused (node/registered.py reads it for the install scripts)
            "registration": state.get("registration") or {"state": "registering" if cfg.directory else "static",
                                                          "detail": None},
            "assess": assessor.status(),
        }

    @app.get("/metrics")
    async def metrics():
        r = runner()
        return {"node_id": cfg.node_id, "engine": engine.label, "run_id": r.run_id, "run_state": r.state,
                "total_rounds": r.total_rounds, "history": [asdict(m) for m in r.history]}

    def held_out(weights) -> dict:
        """The model's score on this hospital's own held-out patients (never the patients themselves)."""
        ev = engine.evaluate()
        y = trainer.y_test
        auc = None
        if len(set(y.tolist())) > 1:
            with np.errstate(all="ignore"):
                z = (engine.scores(trainer.X_test, weights) if cfg.is_admm  # any model spec, not only the linear one
                     else trainer.X_test @ weights[:-1] + weights[-1])
                auc = float(roc_auc_score(y, z))
        return {"loss": ev.loss, "accuracy": ev.accuracy, "auc": auc, "n_test": ev.n_test}

    def at_consensus(r) -> bool:
        """This node's own run state says the run is over and agreed: completed, and (ADMM engines) consensus
        detected by this node itself. A stop a neighbour relayed is not enough (it never sets converged_round), and
        a run stopped, or ended at the round limit, agreed on nothing. The gossip baseline has no consensus test,
        so its completed run counts. Known limit (README "Forged residuals"): a hospital whose every neighbour
        forges residuals can still be made to detect consensus early, which is why this alone does not open the
        weights (see release_model)."""
        if r.state != "completed":
            return False
        return not cfg.is_admm or r.converged_round is not None

    def is_final(r) -> bool:
        """Only then may this node's weights leave it for the hub: at consensus by its own state AND released for
        this run by the organiser (POST /model/release, with this node's control token), which the dashboard
        sends only after every hospital on the run reports it finished at consensus on the same round. No peer
        message can open it."""
        return at_consensus(r) and r.run_id is not None and state.get("released_run") == r.run_id

    @app.get("/model", dependencies=admin_only)
    async def model(weights: bool = False):
        """This node's model status: the run and round, its residual and convergence, and the score of its current
        weights on its own held-out split (numbers only). The weights themselves are never served while a run is
        on: `?weights=true` returns them only once is_final (409 before that), so the hub sees the final agreed
        model and never a hospital's model in training."""
        r = runner()
        final = is_final(r)
        if weights and not final:
            why = "the organiser has not released it" if at_consensus(r) else f"run {r.run_id or '(none)'} is {r.state}"
            raise HTTPException(409, detail=f"{cfg.node_id} publishes its weights only after a run that finished at "
                                            f"consensus and was released by the organiser ({why})")
        theta = await asyncio.to_thread(engine.model_weights)
        score = await asyncio.to_thread(held_out, theta)
        last = r.history[-1] if r.history else None
        linear = not cfg.is_admm or engine.spec.architecture == "linear"
        # one weight per feature only for the linear model; an MLP's weights are not per-feature
        spec = {} if not cfg.is_admm else {"model": engine.spec.architecture, "model_spec": engine.spec_hash}
        return {"node_id": cfg.node_id, "display_name": cfg.display_name, "engine": engine.label,
                "run_id": r.run_id, "run_state": r.state, "round": last.round if last else None,
                "total_rounds": r.total_rounds, "max_residual": last.max_residual if last else None,
                "converged_round": getattr(r, "converged_round", None), "consensus": at_consensus(r), "final": final,
                **spec, "inputs": list(FEATURE_NAMES), "features": [*FEATURE_NAMES, "intercept"] if linear else [],
                **({"weights": [float(w) for w in theta]} if weights else {}),
                "patients": trainer.n_patients, "held_out": score}

    @app.post("/model/release", dependencies=admin_only)
    async def release_model(req: ReleaseRequest, request: Request):
        """The organiser's end-of-run signal for one run: with it, and only once this node is at consensus by its
        own state, `GET /model?weights=true` serves the weights. Not flooded, and no peer can send it (it needs this
        node's control token; without TLS also the shared secret)."""
        r = runner()
        if req.run_id != r.run_id or not at_consensus(r):
            raise HTTPException(409, detail=f"{cfg.node_id} is not at consensus on run {req.run_id} "
                                            f"(run {r.run_id or '(none)'} is {r.state})")
        state["released_run"] = r.run_id
        db.audit(node_id=cfg.node_id, event="model_released", run_id=r.run_id, round_num=r.current_round,
                 detail={"client": request.client.host if request.client else None})
        return {"node_id": cfg.node_id, "run_id": r.run_id, "released": True}

    @app.post("/round/start", dependencies=control_only)
    async def round_start(req: StartRequest):
        r = runner()
        run_id = req.run_id or new_run_id()
        rounds = req.rounds or cfg.training.rounds
        outcome = await r.start(run_id, rounds, req.initiated_by or req.origin or cfg.node_id)
        if outcome == "busy":
            raise HTTPException(409, detail=f"{cfg.node_id} is already in run {r.run_id} ({r.state})")
        if outcome == "not-in-chain":
            raise HTTPException(409, detail=f"{cfg.node_id} is not in the chain (epoch {r.epoch})")
        if outcome == "alone":
            raise HTTPException(409, detail=f"{cfg.node_id} is alone in the chain: a run needs another hospital to join")
        forwarded = {}
        if outcome == "started" and req.forced_past and not req.origin:
            # the node that took the forced start records it (when: the audit row's time) in its durable audit log
            db.audit(node_id=cfg.node_id, event="run_start_forced", run_id=run_id,
                     detail={"forced_by": req.forced_by, "stale": req.forced_past})
            log.warning("run %s was started by %s although %s %s stale", run_id, req.forced_by,
                        ", ".join(str(m.get("node_id")) for m in req.forced_past),
                        "was" if len(req.forced_past) == 1 else "were")
        if outcome == "started":
            # tell neighbours first so they are listening before our first /update arrives
            forwarded = await flood("/round/start", {"run_id": run_id, "rounds": rounds, "origin": cfg.node_id,
                                                     "initiated_by": req.initiated_by or cfg.node_id}, req.origin)
            r.launch()
        return {"status": outcome, "run_id": run_id, "rounds": rounds, "engine": engine.label,
                "node_id": cfg.node_id, "forwarded": forwarded}

    async def control(action: str, req: ControlRequest):
        r = runner()
        op_id = req.op_id or f"{action}-{secrets.token_hex(6)}"
        if r.seen_op(op_id):
            return {"status": "seen", "node_id": cfg.node_id}
        run_id = r.run_id
        changed = {"pause": r.pause, "resume": r.resume, "stop": r.stop}[action]()
        forwarded = await flood(f"/round/{action}", {"op_id": op_id, "origin": cfg.node_id}, req.origin)
        done = {"pause": "paused", "resume": "running", "stop": "stopped"}[action]
        return {"status": done if changed else r.state, "node_id": cfg.node_id, "run_id": run_id,
                "forwarded": forwarded}

    @app.post("/round/pause", dependencies=control_only)
    async def round_pause(req: ControlRequest | None = None):
        return await control("pause", req or ControlRequest())

    @app.post("/round/resume", dependencies=control_only)
    async def round_resume(req: ControlRequest | None = None):
        return await control("resume", req or ControlRequest())

    @app.post("/round/stop", dependencies=control_only)
    async def round_stop(req: ControlRequest | None = None):
        return await control("stop", req or ControlRequest())

    @app.post("/update", dependencies=peer_only)
    async def update(request: Request):
        h = request.headers
        sender = h.get(wire.H_SENDER)
        run_id = h.get(wire.H_RUN)
        try:
            round_num = int(h.get(wire.H_ROUND, ""))
        except ValueError:
            raise HTTPException(400, detail="missing or invalid round header")
        if not sender or not run_id:
            raise HTTPException(400, detail="missing sender or run header")
        r = runner()
        peer = r.peer(sender)
        if peer is None:
            db.audit(node_id=cfg.node_id, event="update_rejected", run_id=run_id, round_num=round_num, sender=sender,
                     receiver=cfg.node_id, detail={"reason": "sender is not a current or scheduled neighbour"})
            raise HTTPException(403, detail=f"{sender} is not a neighbour of {cfg.node_id}")
        require_caller(request, sender, peer, run_id, round_num)

        def bad_packet(authenticated: bool = bool(cfg.tls) or signing_key is not None) -> dict[str, str]:
            """A packet I refuse for what it carries. When its sender's identity is established (a TLS-pinned caller,
            or a verified signature) and the packet is for my run in progress, round round_num stops waiting for it
            (node/runner.py Runner.refused) and my answer says the refusal is final (X-MedChain-Refused: final), so
            its sender drops it too. Otherwise the answer says nothing and the sender sends it again: sender and
            receiver always agree whether that round still needs the packet."""
            if authenticated and r.refused(run_id, round_num, sender):
                return {wire.H_REFUSED: "final"}
            return {}

        dtype = h.get(wire.H_DTYPE, "float64")
        if dtype != engine.dtype:
            raise HTTPException(400, headers=bad_packet(bool(cfg.tls)), detail=f"unsupported dtype {dtype}: {cfg.node_id} runs {engine.label}")
        body = await read_capped(request, engine.max_update_bytes)
        if body is None:
            db.audit(node_id=cfg.node_id, event="update_rejected", run_id=run_id, round_num=round_num, sender=sender,
                     receiver=cfg.node_id, detail={"reason": f"body larger than {engine.max_update_bytes} bytes"})
            raise HTTPException(413, headers=bad_packet(bool(cfg.tls)), detail=f"update body is larger than {engine.max_update_bytes} bytes")
        if signing_key is not None:  # who really sent this? (a checksum alone proves nothing)
            reason = None
            if not peer.public_key:
                reason, code = "unrecognized sender: no public key on record", 403
            elif h.get(wire.H_RECEIVER) != cfg.node_id:
                reason, code = "packet is addressed to another node", 403
            else:
                try:
                    security.verify(security.parse_public_key(peer.public_key), h.get(wire.H_SIGNATURE), body, h, "update")
                except (security.SignatureError, ValueError) as exc:
                    reason, code = f"signature: {exc}", 401
            if reason:
                db.audit(node_id=cfg.node_id, event="update_rejected", run_id=run_id, round_num=round_num, sender=sender,
                         receiver=cfg.node_id, payload_bytes=len(body), detail={"reason": reason})
                raise HTTPException(code, headers=bad_packet(bool(cfg.tls)), detail=f"update from {sender} rejected: {reason}")
        head = parse_log_head(h.get(wire.H_LOG_HEAD)) if directory_key is not None else None
        mine = r.log_heads.get(head[0]) if head else None
        if head and mine is not None and mine != head[1]:  # we hold different documents for one epoch: a fork
            equivocation("a neighbour runs on another document for an epoch I hold", head[0], mine, head[1],
                         f"peer {sender}")
            db.audit(node_id=cfg.node_id, event="update_rejected", run_id=run_id, round_num=round_num, sender=sender,
                     receiver=cfg.node_id, payload_bytes=len(body), detail={"reason": "membership_equivocation"})
            raise HTTPException(409, detail=f"update from {sender} rejected: membership_equivocation at epoch "
                                            f"{head[0]} ({head[1][:16]} is not {cfg.node_id}'s {mine[:16]})")
        epoch = h.get(wire.H_EPOCH, "")
        if directory_key is not None and epoch.lstrip("-").isdigit() and int(epoch) > r.known_epoch:
            fetch_newer(peer.url, sender)
        if cfg.is_admm and h.get(wire.H_MODEL) != engine.spec_hash:  # never fold another model's weights into mine
            reason = f"model spec {h.get(wire.H_MODEL) or '(none)'} is not {cfg.node_id}'s {engine.spec_hash}"
            db.audit(node_id=cfg.node_id, event="update_rejected", run_id=run_id, round_num=round_num, sender=sender,
                     receiver=cfg.node_id, payload_bytes=len(body), detail={"reason": reason})
            raise HTTPException(409, headers=bad_packet(), detail=f"update from {sender} rejected: {reason}")
        try:
            seq = int(h[wire.H_SEQ]) if cfg.is_admm else None
        except (KeyError, ValueError):
            raise HTTPException(400, headers=bad_packet(), detail="missing or invalid sequence header")
        claimed = h.get(wire.H_CHECKSUM, "")
        actual = wire.checksum(body)
        verified = claimed == actual
        if not verified:
            db.audit(node_id=cfg.node_id, event="update_received", run_id=run_id, round_num=round_num, sender=sender,
                     receiver=cfg.node_id, payload_bytes=len(body), checksum=actual,
                     detail={"verified": False, "dtype": dtype, "engine": engine.label})
            raise HTTPException(400, headers=bad_packet(), detail="checksum mismatch")
        problem = engine.check_update(body)  # before it is buffered: a bad packet must never reach the round loop
        if problem:
            db.audit(node_id=cfg.node_id, event="update_rejected", run_id=run_id, round_num=round_num, sender=sender,
                     receiver=cfg.node_id, payload_bytes=len(body), checksum=actual, detail={"reason": problem})
            raise HTTPException(400, headers=bad_packet(), detail=f"update from {sender} rejected: {problem}")
        upd = NeighborUpdate(sender=sender, round=round_num, body=body, checksum=actual, dtype=dtype, seq=seq,
                             base=h.get(wire.H_BASE) or None, produces=h.get(wire.H_PRODUCES) or None)
        answer = await r.receive(run_id, upd, {k: h[k] for k in (wire.H_VIEW, wire.H_STOP) if h.get(k)})
        db.audit(node_id=cfg.node_id, event="update_received", run_id=run_id, round_num=round_num, sender=sender,
                 receiver=cfg.node_id, payload_bytes=len(body), checksum=actual,
                 detail={"verified": True, "signed": signing_key is not None, "dtype": dtype, "engine": engine.label,
                         **({"seq": seq, "on_time": answer["on_time"]} if cfg.is_admm else {})})
        return {"accepted": True, **answer, "node_id": cfg.node_id}

    @app.get("/snapshot", dependencies=peer_only)
    async def snapshot(requester: str, request: Request, rejoin_round: int | None = None):
        """A neighbour's one-off full resync: my theta_hat (plus its mirror and our edge's lambda). Never data."""
        if not cfg.is_admm:
            raise HTTPException(404, detail=f"{engine.label} keeps no theta_hat snapshot")
        r = runner()
        if r.peer(requester) is None:
            raise HTTPException(403, detail=f"{requester} is not a neighbour of {cfg.node_id}")
        require_caller(request, requester, r.peer(requester), r.run_id, r.current_round)
        from .qgadmm.engine import snapshot_body

        snap = await asyncio.to_thread(engine.snapshot_for, requester)
        body = snapshot_body(snap)
        if rejoin_round is not None:
            r.note_rejoin(requester, rejoin_round)
        db.audit(node_id=cfg.node_id, event="snapshot_served", run_id=r.run_id, round_num=r.current_round,
                 sender=cfg.node_id, receiver=requester, payload_bytes=len(body), checksum=wire.checksum(body),
                 detail={"seq": snap["seq"], "rejoin_round": rejoin_round, "engine": engine.label,
                         "contents": "theta_hat, my mirror of the requester, our edge's lambda (model state only)"})
        headers = r.signed_headers(body, {wire.H_SENDER: cfg.node_id, wire.H_RECEIVER: requester,
                                          wire.H_SEQ: str(snap["seq"]), wire.H_MIRROR_SEQ: str(snap["mirror_seq"]),
                                          wire.H_MODEL: engine.spec_hash,
                                          wire.H_CHECKSUM: wire.checksum(body)}, "snapshot")
        return Response(content=body, media_type="application/octet-stream", headers=headers)

    # -- membership ---------------------------------------------------------------
    def fetch_newer(url: str, sender: str) -> None:
        """A neighbour is on a newer epoch than I know of: fetch its signed documents (once at a time)."""
        if state.get("fetch") and not state["fetch"].done():
            return

        async def go():
            try:
                docs = await discovery.fetch_membership(runner().client, url, cfg.shared_secret, cfg.node_id)
            except discovery.DirectoryError as exc:
                log.warning("could not fetch membership from %s: %s", sender, exc)
                return
            for doc in docs:
                try:
                    take_membership(doc, f"documents fetched from peer {sender}")
                except HTTPException:
                    pass

        state["fetch"] = asyncio.create_task(go())

    @app.get("/membership", dependencies=peer_only)
    async def membership_get(request: Request):
        r = runner()
        if cfg.tls:  # a hospital asking for my documents must be one of my chain's members, with its own key
            sender = request.headers.get(wire.H_SENDER, "")
            if not r.member(sender):
                raise HTTPException(403, detail=f"{sender or 'the caller'} is not a member of {cfg.node_id}'s chain")
            require_caller(request, sender, r.member(sender))
        docs = [d for d in [r.membership, *r._pending] if d is not None and d.signature]
        return {"node_id": cfg.node_id, "epoch": r.epoch, "documents": [d.to_dict() for d in docs]}

    @app.post("/membership")  # no shared secret needed: only a document the directory signed is accepted
    async def membership_post(request: Request):
        try:
            doc = Membership.from_dict(await request.json())
        except ValueError as exc:
            raise HTTPException(400, detail=str(exc))
        outcome = take_membership(doc, request.headers.get(wire.H_SENDER) or "push")
        if outcome == "equivocation":
            raise HTTPException(409, detail=f"membership_equivocation: {cfg.node_id} holds another document for "
                                            f"epoch {doc.epoch} or the one before it")
        return {"status": outcome, "node_id": cfg.node_id, "epoch": runner().known_epoch}

    @app.post("/membership/rejoin", dependencies=peer_only)
    async def membership_rejoin(req: RejoinRequest, request: Request):
        """A restarted neighbour asks to rejoin from its saved chain while the directory is down (node/rejoin.py).

        Accepted only if (a) it presents my latest epoch (the chain has not changed since it went down), and
        the same document for it (its digest, when it sends one), and (b) it connects with the TLS key the
        directory has on record for it."""
        r = runner()
        if cfg.directory is None:
            raise HTTPException(409, detail=f"{cfg.node_id} has a static chain (no directory configured)")
        member = r.peer(req.node_id)
        if member is None or request.headers.get(wire.H_SENDER) != req.node_id:
            raise HTTPException(403, detail=f"{req.node_id} is not a neighbour of {cfg.node_id} in its chain")
        require_caller(request, req.node_id, member, r.run_id, r.current_round)
        if req.epoch != r.known_epoch:
            reason = (f"the chain changed while {req.node_id} was away: it presents epoch {req.epoch}, {cfg.node_id} "
                      f"is at epoch {r.known_epoch}; wait for the directory")
            db.audit(node_id=cfg.node_id, event="rejoin_refused", run_id=r.run_id, round_num=r.current_round,
                     sender=req.node_id, receiver=cfg.node_id, detail={"reason": reason, "presented": req.epoch,
                                                                        "epoch": r.known_epoch})
            raise HTTPException(409, detail=reason)
        mine = r.log_heads.get(req.epoch)
        if req.digest is not None and mine is not None and req.digest != mine:
            equivocation("a rejoining neighbour saved another document for my epoch", req.epoch, mine, req.digest,
                         f"rejoin {req.node_id}")
            reason = (f"{req.node_id} saved another document for epoch {req.epoch} than {cfg.node_id} holds "
                      f"(membership_equivocation); wait for the directory")
            db.audit(node_id=cfg.node_id, event="rejoin_refused", run_id=r.run_id, round_num=r.current_round,
                     sender=req.node_id, receiver=cfg.node_id, detail={"reason": reason, "presented": req.epoch,
                                                                        "digest": req.digest, "mine": mine})
            raise HTTPException(409, detail=reason)
        db.audit(node_id=cfg.node_id, event="rejoin_accepted", run_id=r.run_id, round_num=r.current_round,
                 sender=req.node_id, receiver=cfg.node_id, detail={"epoch": req.epoch})
        return {"status": "accepted", "node_id": cfg.node_id, "epoch": r.known_epoch}

    @app.post("/membership/leave", dependencies=[Depends(require_self_or_directory)])
    async def membership_leave():
        """Planned departure: the directory schedules the chain without me; my neighbours bridge to each other."""
        if cfg.directory is None:
            raise HTTPException(409, detail=f"{cfg.node_id} has a static chain (no directory configured)")
        r = runner()
        rec = left.read(cfg)
        leaving = not r.in_chain or any(not d.has(cfg.node_id) for d in r._pending)
        if rec and rec["left"] and leaving:  # a second Leave: out already, or on its way out
            return {"status": "already-left", "node_id": cfg.node_id, "left_at": rec.get("left_at"),
                    "detail": left.describe(cfg, rec)}
        try:
            doc = await discovery.leave(r.client, cfg)
        except discovery.DirectoryError as exc:
            raise HTTPException(502, detail=f"directory refused or unreachable: {exc}")
        # kept before anything else: from here on a restart must not register this hospital again
        try:
            left.record_left(cfg, epoch=doc.epoch, effective_round=doc.effective_round)
        except OSError as exc:  # the directory has the leave on record too, and refuses a re-registration
            log.error("could not keep the leave in %s: %s", left.path(cfg), exc)
        state["registration"] = {"state": "left", "detail": left.describe(cfg, left.read(cfg) or {})}
        neighbours = list(r.neighbours)
        outcome = take_membership(doc, "directory (leave)")
        told = {}
        for n in neighbours:  # tell my neighbours directly too, so they bridge even if the directory's push is lost
            told[n.id] = await discovery.push_membership(r.client, n.url, doc, cfg.shared_secret, cfg.node_id)
        db.audit(node_id=cfg.node_id, event="leave_requested", run_id=r.run_id, round_num=r.current_round,
                 detail={"epoch": doc.epoch, "effective_round": doc.effective_round, "chain": list(doc.chain),
                         "told_neighbours": told})
        return {"status": outcome, "node_id": cfg.node_id, "epoch": doc.epoch, "effective_round": doc.effective_round,
                "chain": list(doc.chain), "told_neighbours": told}

    return app
