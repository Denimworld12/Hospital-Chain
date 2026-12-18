"""Per-node round loop. Peer-to-peer: no central coordinator.

A run starts when any node receives POST /round/start; it floods the start to its
neighbours (who flood onward) and then every node runs its own loop:

    train locally -> POST /update to each neighbour -> wait for the neighbours'
    updates for this round -> apply them -> evaluate -> log

A run waits for a member that stops answering (R15); it never trains on without it.
A round ends only when every neighbour still in the chain has sent me its update for
the round and has taken mine. When one is late by more than `round_timeout_s`, the
run is *waiting*: the round holds, `waiting` (GET /status) names the hospital it waits
for and since when (a silent neighbour's own /status says whom it waits for in turn,
so every hospital names the one that actually dropped), an update that did not get
through is sent again every `wait_retry_s`, and nothing advances. The round finishes
by itself when that hospital answers again (or, after a restart, rejoins: an ADMM
engine from its checkpoint at the next round, the gossip baseline with a fresh model at
the held round). Three things end a wait otherwise, each recorded in the audit log:
  - the directory schedules the hospital out of the chain (the organiser's Remove, or
    its own leave): its neighbours stop waiting for it at once and go on without it
    until the boundary that bridges them (run_wait_ended, outcome "removed");
  - the organiser stops the run (POST /round/stop);
  - the run has waited `wait_limit_s` in total (2 hours by default; every wait in the
    run counts): it ends as ended_without_consensus, reason "wait limit".
A neighbour whose own run is over at the agreed stop or the round limit is not waited
for. One whose run ended any other way (its wait limit, a Stop, a failure) is waited
for like a silent member: nothing a neighbour says ends my run. A resent update whose
first answer was lost gets the same answer again (node/qgadmm/scheduler.py), and a
refused update is dropped only when the receiver says the refusal is final, so both
ends of a link always agree on what a round counted. Only the engine's serialized
weight arrays ever leave this process.

Membership (who my neighbours are) is a `Membership` document (node/membership.py):
the static chain from my config, or the directory's signed documents. A new document
never changes anything mid-round: it waits for the round boundary it names
(`effective_round`), or applies at once when no run is in flight. A hospital that is
not in the new chain leaves the run at that boundary.

Every signed document I take is remembered by epoch and digest (its hash-chain
identity, node/membership.py). Two different documents for one epoch, a document
whose `prev` is not the document I hold for the epoch before, or a neighbour whose
signed `X-MedChain-Log-Head` names a different document for an epoch I hold, mean
the directory key showed different hospitals different histories: I raise
`membership_equivocation` and pause the run rather than train on a forked chain.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from dataclasses import asdict, dataclass
from typing import Mapping

import httpx

from . import pinning, rejoin, security, wire
from .config import Neighbour, NodeConfig
from .engine import Engine, NeighborUpdate, UpdatePackage
from .membership import Member, Membership, link_key, log_head
from .writer import DbWriter

log = logging.getLogger("medchain.runner")

ACTIVE = ("running", "paused")
# a consensus engine's run that used up its round limit before its hospitals agreed (QGADMMRunner); "completed"
# means they did. The gossip baseline has no agreement test, so its runs end "completed".
ENDED_WITHOUT_CONSENSUS = "ended_without_consensus"
WAIT_LIMIT = "wait limit"  # why a run ended when it waited too long for a member (run_end.reason, /update "ended")
# how a neighbour's copy of the run can end without my run waiting for it any more: at the agreed stop round, or at
# the round limit, which every hospital reaches at the same round. Any other end there (its wait limit, a Stop, a
# failure) leaves it a member my run waits for: no neighbour can end my run by what it says (review F5); my run ends
# only at its own wait limit, or by the organiser's Stop or Remove.
DRAINED = ("completed", ENDED_WITHOUT_CONSENSUS)


class WaitLimitReached(Exception):
    """The run waited `wait_limit_s` in total for members that stopped answering, or a neighbour gave up first."""

    def __init__(self, detail: dict):
        super().__init__(detail.get("why", WAIT_LIMIT))
        self.detail = detail


@dataclass
class RoundMetrics:
    round: int
    loss: float
    accuracy: float
    train_loss: float
    neighbours_heard: int
    neighbours_expected: int
    # ADMM engines only
    max_residual: float | None = None
    degraded: bool = False


def new_run_id() -> str:
    return f"run-{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}-{secrets.token_hex(2)}"


def static_membership(cfg: NodeConfig, public_key: str | None = None, tls_pin: str | None = None) -> Membership:
    """Epoch 0: the chain written in my own config. With a directory: no chain until I have registered."""
    me = Member(cfg.node_id, cfg.advertise_url, public_key, cfg.display_name, tls_pin)
    if cfg.directory:
        return Membership(epoch=-1, chain=(), members={cfg.node_id: me}, reason="not registered with the directory yet")
    nbs = [n.id for n in cfg.neighbours]
    chain = cfg.chain or tuple(nbs[:1] + [cfg.node_id] + nbs[1:])
    members = {n.id: Member(n.id, n.url, n.public_key, tls_pin=n.tls_pin) for n in cfg.neighbours}
    members[cfg.node_id] = me
    for other in chain:  # chain members that are not my neighbours: no address needed, I never call them
        members.setdefault(other, Member(other, ""))
    return Membership(epoch=0, chain=tuple(chain), members=members, reason="static chain from the node config")


class Runner:
    INBOX_ROUNDS = 64  # rounds of neighbour updates kept buffered
    LOG_HEADS = 1024  # epochs of membership history remembered for fork detection
    # How far past my current round a packet may be and still be buffered, beyond the chain length: no honest
    # neighbour gets that far ahead while it still waits for me. Bounds what one neighbour can park here.
    AHEAD_ROUNDS = 32
    WAIT_TICK = 0.5  # seconds between checks of a held round (a packet arriving wakes it at once)
    GIVES_UP_DRIFT_S = 5.0  # a wait is reported to the hub again once its give-up time moved by more than this

    def __init__(self, cfg: NodeConfig, engine: Engine, db: DbWriter, client: httpx.AsyncClient, *,
                 signing_key=None, membership: Membership | None = None):
        self.cfg = cfg
        self.engine = engine
        self.db = db
        self.client = client
        self.signing_key = signing_key
        self.public_key = security.public_key_b64(signing_key) if signing_key is not None else None
        self.tls_pin = pinning.cert_file_pin(cfg.tls.cert) if cfg.tls else None
        self.state = "idle"
        self.run_id: str | None = None
        self.total_rounds = 0
        self.current_round = 0
        self.start_round = 1
        self.history: list[RoundMetrics] = []
        self.membership: Membership | None = None
        self._pending: list[Membership] = []
        self.saved: list[Membership] = []  # signed documents from before a restart, while neighbours vet a rejoin
        self.state_file = rejoin.state_path(cfg) if cfg.directory else None
        self.epoch_start_round: int | None = None  # round the current membership took effect in this run
        self.neighbours: tuple[Neighbour, ...] = ()
        self.neighbour_status: dict[str, str] = {}
        self._inbox: dict[tuple[str, int], dict[str, NeighborUpdate]] = {}
        self._cond = asyncio.Condition()
        self._resume = asyncio.Event()
        self._resume.set()
        self._task: asyncio.Task | None = None
        self._finished_runs: list[str] = []
        self._ended_as: dict[str, str] = {}  # finished run -> how it ended here (told to a neighbour still in it)
        self._reset_wait()
        self._seen_ops: set[str] = set()
        self.log_heads: dict[int, str] = {}  # epoch -> digest of every directory-signed document I have taken
        self.equivocations: list[dict] = []  # the forks I have detected (each raised once)
        self._set_membership(membership or static_membership(cfg, self.public_key, self.tls_pin))

    def _reset_wait(self) -> None:
        """Per-run wait state (a new run, a join, a rejoin)."""
        self._rejoined_at: dict[str, int] = {}  # gossip rejoin: neighbour -> first round I wait for its update in
        self._reported_gives_up_at = 0.0  # the give-up time the hub last saw (in the newest run_waiting row)
        self.waiting: dict | None = None  # the wait in progress: whom, since when, until when (GET /status)
        self.run_end: dict | None = None  # why the run ended, when it ended at the wait limit (GET /status)
        self._waited_s = 0.0  # seconds this run has spent waiting so far (the limit counts them all)
        self._undelivered: dict[str, tuple[int, UpdatePackage, dict[str, str] | None]] = {}  # m -> my unsent update
        self._delivery: dict[int, dict[str, tuple[bool, bool]]] = {}  # round -> m -> (participating, on_time)
        self._ended_peers: dict[str, str] = {}  # neighbour -> how its own copy of this run ended
        self._refused: set[tuple[int, str]] = set()  # (round, sender): a packet I authenticated and then refused

    # -- membership -----------------------------------------------------------
    @property
    def epoch(self) -> int:
        return self.membership.epoch if self.membership else -1

    @property
    def known_epoch(self) -> int:
        return max([self.epoch] + [d.epoch for d in self._pending])

    @property
    def in_chain(self) -> bool:
        return bool(self.membership and self.membership.has(self.cfg.node_id))

    def neighbour(self, node_id: str) -> Neighbour | None:
        return next((n for n in self.neighbours if n.id == node_id), None)

    def peer(self, node_id: str) -> Member | None:
        """A current or scheduled neighbour (the only senders whose packets I accept)."""
        for doc in [*reversed(self._pending), self.membership]:
            if doc and node_id in doc.neighbours_of(self.cfg.node_id):
                return doc.members[node_id]
        return None

    def member(self, node_id: str) -> Member | None:
        """Any member of my current or scheduled chain."""
        for doc in [*reversed(self._pending), self.membership]:
            if doc and node_id in doc.members:
                return doc.members[node_id]
        return None

    def known_parties(self) -> list[tuple[str, str, str, str | None]]:
        """(id, label, url, TLS pin) of every member of my current and scheduled chains: whom I may dial."""
        return [(m.id, m.display_name or m.id, m.url, m.tls_pin)
                for doc in [*reversed(self._pending), self.membership, *reversed(self.saved)] if doc
                for m in doc.members.values()]

    @property
    def log_head(self) -> str | None:
        """My X-MedChain-Log-Head: `<epoch>:<digest>` of the signed document I run on (None: unsigned chain)."""
        m = self.membership
        return log_head(m.epoch, m.digest()) if m and m.signature else None

    def remember(self, docs) -> None:
        """Record signed documents in my epoch -> digest history (the hash chain I compare everyone against)."""
        for d in docs:
            if d is not None and d.signature:
                self.log_heads.setdefault(d.epoch, d.digest())
        for old in sorted(self.log_heads)[:-self.LOG_HEADS]:
            del self.log_heads[old]

    def fork_in(self, doc: Membership) -> tuple[str, int, str, str] | None:
        """(kind, epoch, mine, theirs) if `doc` contradicts my history; None if it is consistent with it."""
        digest = doc.digest()
        mine = self.log_heads.get(doc.epoch)
        if mine is not None and mine != digest:
            return "two documents for one epoch", doc.epoch, mine, digest
        before = self.log_heads.get(doc.epoch - 1)
        if doc.prev is not None and before is not None and before != doc.prev:
            return "prev is not the document I hold for the epoch before", doc.epoch - 1, before, doc.prev
        return None

    def equivocation(self, kind: str, epoch: int, mine: str, theirs: str, source: str) -> bool:
        """Raise the membership_equivocation alarm (once per conflicting document) and pause my run.

        Returns True the first time this conflict is seen, so the caller can tell the rest of the chain."""
        if any(e["epoch"] == epoch and e["theirs"] == theirs for e in self.equivocations):
            return False
        detail = {"kind": kind, "epoch": epoch, "mine": mine, "theirs": theirs, "source": source,
                  "my_epoch": self.epoch}
        self.equivocations.append(detail)
        log.error("membership equivocation from %s: %s (epoch %d: mine %s, theirs %s); pausing the run", source,
                  kind, epoch, mine[:16], theirs[:16])
        self.db.audit(node_id=self.cfg.node_id, event="membership_equivocation", run_id=self.run_id,
                      round_num=self.current_round if self.active else None, detail=detail)
        self.pause()
        return True

    def _set_membership(self, doc: Membership) -> None:
        self.membership = doc
        ids = doc.neighbours_of(self.cfg.node_id)
        self.neighbours = tuple(Neighbour(m, doc.members[m].url, doc.members[m].public_key, doc.members[m].tls_pin)
                                for m in ids)
        self.neighbour_status = {m: self.neighbour_status.get(m, "unknown") for m in ids}

    def offer_membership(self, doc: Membership, source: str = "") -> str:
        """Take a (verified) membership document: apply it now, or schedule it for its round boundary.

        "equivocation" if it contradicts a signed document I already hold (the alarm is raised)."""
        fork = self.fork_in(doc) if doc.signature else None
        if fork:
            self.equivocation(*fork, source or "a membership document")
            return "equivocation"
        if doc.epoch <= self.known_epoch:
            return "stale"
        self.remember([doc])
        outcome = self._offer(doc)
        if self.state_file:  # survives a restart, for rejoining without the directory (node/rejoin.py)
            try:
                rejoin.save(self.state_file, [d for d in [self.membership, *self._pending] if d])
            except OSError as exc:
                log.warning("could not save membership to %s: %s", self.state_file, exc)
        return outcome

    def _offer(self, doc: Membership) -> str:
        only_addresses = not self._pending and self.membership is not None and doc.same_chain(self.membership)
        if not self.active or only_addresses:
            for d in [*self._pending, doc]:  # nothing is in flight (or only addresses changed): apply now
                self._apply_membership(d, None)
            self._pending = []
            return "applied"
        # mid-run, a chain change always waits for a round boundary (the next one if none is named)
        self._pending = sorted(self._pending + [doc], key=lambda d: d.epoch)
        late = (doc.run_id == self.run_id and doc.effective_round is not None
                and doc.effective_round <= self.current_round)
        if late:
            log.warning("membership epoch %d was due at round %d but I am already in round %d; applying it at "
                        "the next boundary", doc.epoch, doc.effective_round, self.current_round)
            self.db.audit(node_id=self.cfg.node_id, event="membership_late", run_id=self.run_id,
                          round_num=self.current_round, detail={"epoch": doc.epoch, "due": doc.effective_round})
        return "late" if late else "scheduled"

    def _due(self, r: int) -> list[Membership]:
        """The pending documents to apply before round r, in epoch order: none overtakes an earlier one."""
        n = 0
        for d in self._pending:
            if d.run_id == self.run_id and d.effective_round is not None and d.effective_round > r:
                break
            n += 1
        due, self._pending = self._pending[:n], self._pending[n:]
        return due

    def _apply_membership(self, doc: Membership, r: int | None) -> None:
        """Switch to `doc` at the boundary before round r (r=None: between runs)."""
        old = self.membership
        before = set(old.neighbours_of(self.cfg.node_id)) if old else set()
        self._set_membership(doc)
        after = set(doc.neighbours_of(self.cfg.node_id))
        if r is not None:
            self.epoch_start_round = r
        detail = {"epoch": doc.epoch, "chain": list(doc.chain), "reason": doc.reason,
                  "effective_round": r, "added_links": sorted(link_key(self.cfg.node_id, m) for m in after - before),
                  "removed_links": sorted(link_key(self.cfg.node_id, m) for m in before - after),
                  "in_chain": self.in_chain}
        self.db.audit(node_id=self.cfg.node_id, event="membership_changed", run_id=self.run_id if r else None,
                      round_num=r, detail=detail)
        self.db.membership(node_id=self.cfg.node_id, epoch=doc.epoch, chain=list(doc.chain),
                           neighbours=sorted(after, key=list(doc.chain).index), in_chain=self.in_chain,
                           membership_round=r)
        log.info("membership epoch %d %s: chain %s, neighbours %s (%s)", doc.epoch,
                 f"from round {r}" if r else "now", " - ".join(doc.chain), sorted(after), doc.reason)
        if not self.in_chain and old and old.has(self.cfg.node_id):
            self.db.audit(node_id=self.cfg.node_id, event="left_chain", run_id=self.run_id if r else None,
                          round_num=r, detail={"epoch": doc.epoch, "reason": doc.reason})

    def _flush_pending(self) -> None:
        for d in self._pending:
            self._apply_membership(d, None)
        self._pending = []

    # -- inbound ------------------------------------------------------------
    @property
    def active(self) -> bool:
        return self.state in ACTIVE

    async def receive(self, run_id: str, update: NeighborUpdate, meta: Mapping[str, str] | None = None) -> dict:
        """Buffer a neighbour update (`meta`: engine-specific headers; unused by the gossip baseline).

        Returns {"participating": whether this node is taking part in run_id,
        "on_time": whether the update will be counted in its round}.
        """
        if run_id in self._finished_runs:
            return {"participating": False, "on_time": False, "ended": self._ended_as.get(run_id, self.state)}
        if self._too_far_ahead(run_id, update.round):
            log.warning("dropping %s's packet for round %d of run %s: I am at round %d", update.sender,
                        update.round, run_id, self.current_round)
            return {"participating": self.active and run_id == self.run_id, "on_time": False}
        async with self._cond:
            self._inbox.setdefault((run_id, update.round), {})[update.sender] = update
            # keep the buffer bounded: drop stale rounds / other runs
            if len(self._inbox) > self.INBOX_ROUNDS:
                excess = len(self._inbox) - self.INBOX_ROUNDS
                for key in sorted(self._inbox, key=lambda k: (k[0] != self.run_id, k[1]))[:excess]:
                    self._inbox.pop(key, None)
            on_time = self._on_time(run_id, update)
            self._cond.notify_all()
        participating = self.active and run_id == self.run_id
        return {"participating": participating, "on_time": participating and on_time}

    def _too_far_ahead(self, run_id: str, round_num: int) -> bool:
        """A packet from beyond what an honest neighbour can have sent: refused, not buffered.

        Measured from my current round in the active run; otherwise (idle, or another run) from the round a
        scheduled chain change names, or round 0, so a packet for a run I am about to join still fits."""
        if run_id == self.run_id and self.active:
            base = self.current_round
        else:
            base = max([0] + [d.effective_round or 0 for d in self._pending])
        return round_num > base + len(self.membership.chain) + self.AHEAD_ROUNDS

    def _on_time(self, run_id: str, update: NeighborUpdate) -> bool:
        return True

    def refused(self, run_id: str, round_num: int, sender: str) -> bool:
        """I refused `sender`'s (authenticated) packet for round_num of my run in progress: a bad packet. Returns
        whether the refusal is final: then my answer says so (X-MedChain-Refused: final), the sender does not send
        that round's packet again, and the round no longer waits for it: the edge is stale for that round at both
        ends, as before R15, and the bad-packet defence never turns into a hang. Any other refusal is not final:
        the sender sends the packet again and the round waits for it (sender and receiver always agree)."""
        if run_id == self.run_id and self.active:
            self._refused.add((round_num, sender))
            return True
        return False

    def seen_op(self, op_id: str) -> bool:
        if op_id in self._seen_ops:
            return True
        self._seen_ops.add(op_id)
        if len(self._seen_ops) > 512:
            self._seen_ops = set(list(self._seen_ops)[-256:])
        return False

    # -- control --------------------------------------------------------------
    async def start(self, run_id: str, rounds: int, initiated_by: str) -> str:
        if self.active:
            return "already-running" if run_id == self.run_id else "busy"
        if run_id in self._finished_runs:
            return "already-finished"
        self._flush_pending()
        if not self.in_chain:
            return "not-in-chain"
        if len(self.membership.chain) < 2:
            return "alone"
        self.engine.reset()
        self.run_id = run_id
        self.total_rounds = rounds
        self.current_round = 0
        self.start_round = 1
        self.epoch_start_round = 1
        self.history = []
        self._reset_wait()
        self.state = "running"
        self._resume.set()
        self.db.create_run(run_id, rounds, self.engine.label, initiated_by)
        self.db.audit(node_id=self.cfg.node_id, event="run_started", run_id=run_id,
                      detail={"rounds": rounds, "engine": self.engine.label, "initiated_by": initiated_by,
                              "epoch": self.epoch, "chain": list(self.membership.chain)})
        self.db.heartbeat(self.cfg.node_id, run_id, self.state, 0)
        log.info("run %s started: %d rounds, engine=%s", run_id, rounds, self.engine.label)
        return "started"

    async def join_run(self, doc: Membership, attempts: int = 30, delay_s: float = 0.5) -> str:
        """I was just appended to a chain that is mid-run: join that run at the boundary the directory named.

        The run's id and length come from my new neighbour (GET /status); my links start from scratch
        (the engine adds lambda = 0 and a full snapshot exchange at the first round).
        """
        if self.active:
            return "busy"
        peers: dict[str, dict] = {}
        for _ in range(attempts):
            for n in self.neighbours:
                try:
                    s = (await self.client.get(f"{n.url}/status")).json()
                except (httpx.HTTPError, ValueError):
                    continue
                if s.get("run_id") == doc.run_id and s.get("run_state") in ACTIVE:
                    peers[n.id] = s
            if peers or self.active:
                break
            await asyncio.sleep(delay_s)
        if self.active:
            return "busy"
        now = max([int(s.get("current_round") or 0) for s in peers.values()] or [0])
        start = max(doc.effective_round or 1, now + 1)
        stops = [int(s["stop_at"]) for s in peers.values() if s.get("stop_at")]
        if not peers or (stops and min(stops) < start):
            log.info("joined the chain at epoch %d; its run %s ends before I could join, so I start with the next "
                     "run", doc.epoch, doc.run_id)
            return "run-over"
        self.run_id, self.total_rounds = doc.run_id, max(int(s.get("total_rounds") or 0) for s in peers.values())
        # back in a run I left (removed, then re-admitted while it goes on): my neighbours' updates count again
        self._finished_runs = [r for r in self._finished_runs if r != doc.run_id]
        self._ended_as.pop(doc.run_id, None)
        self.current_round, self.start_round, self.epoch_start_round = start - 1, start, start
        self.history = []
        self._reset_wait()
        self.engine.reset()
        await self._prepare_join(peers)
        self.state = "running"
        self._resume.set()
        self.db.create_run(self.run_id, self.total_rounds, self.engine.label, "join")
        self.db.audit(node_id=self.cfg.node_id, event="joined_run", run_id=self.run_id, round_num=start,
                      detail={"epoch": doc.epoch, "chain": list(doc.chain), "start_round": start,
                              "neighbours": sorted(peers), "engine": self.engine.label})
        self.db.heartbeat(self.cfg.node_id, self.run_id, self.state, self.current_round)
        log.warning("joined run %s at round %d as position %d of %d", self.run_id, start,
                    doc.chain.index(self.cfg.node_id) + 1, len(doc.chain))
        self.launch()
        return "joined"

    async def rejoin(self, attempts: int = 20, delay_s: float = 1.0) -> str:
        """After a restart (gossip baseline): rejoin the run my neighbours are still in, at the round they hold.

        A neighbour in a run in progress waits for me (R15: it never trains on without a member of its chain),
        so it holds at its current round until I send that round's update and take its own. The gossip baseline
        keeps no checkpoint: I rejoin with a fresh local model, which the next rounds' averaging pulls back
        towards my neighbours'. No round is lost or run twice at my neighbours: I start at the round each holds
        (the lowest). I never wait for a neighbour's update for a round it had already reached when I rejoined:
        it may have sent that update to my old process, and having counted it as delivered it never sends it
        again (waiting for it would deadlock us both until the wait limit). My own update closes that round for
        it; if its update does arrive in time I average it in. The ADMM engines override this with their
        checkpoint rejoin (node/qgadmm/scheduler.py)."""
        if self.active:
            return "busy"
        peers: dict[str, dict] = {}
        for _ in range(attempts):
            for n in self.neighbours:
                try:
                    s = (await self.client.get(f"{n.url}/status")).json()
                except (httpx.HTTPError, ValueError):
                    continue
                if (isinstance(s, dict) and s.get("run_state") in ACTIVE and s.get("run_id")
                        and s["run_id"] not in self._finished_runs
                        and self.cfg.node_id in (s.get("chain") or [])):
                    peers[n.id] = s
            if peers or self.active:
                break
            await asyncio.sleep(delay_s)
        if self.active:
            return "busy"
        if not peers:
            return "run-over"
        run_id = sorted(peers.values(), key=lambda s: -int(s.get("current_round") or 0))[0]["run_id"]
        peers = {m: s for m, s in peers.items() if s["run_id"] == run_id}
        rounds = {m: max(int(s.get("current_round") or 0), 1) for m, s in peers.items()}
        start = min(rounds.values())
        self.run_id = run_id
        self.total_rounds = max(int(s.get("total_rounds") or 0) for s in peers.values())
        self.current_round, self.start_round, self.epoch_start_round = start - 1, start, start
        self.history = []
        self._reset_wait()
        self._rejoined_at = {m: held + 1 for m, held in rounds.items()}  # first round I wait for each one's update
        self.engine.reset()
        self.state = "running"
        self._resume.set()
        self.db.create_run(run_id, self.total_rounds, self.engine.label, "rejoin")
        self.db.audit(node_id=self.cfg.node_id, event="rejoined_run", run_id=run_id, round_num=start,
                      detail={"rejoin_round": start, "neighbours": rounds, "engine": self.engine.label,
                              "note": "restarted; the gossip baseline keeps no checkpoint, so it rejoins with a "
                                      "fresh local model at the round its neighbours hold"})
        self.db.heartbeat(self.cfg.node_id, run_id, self.state, self.current_round)
        log.warning("rejoined run %s at round %d after a restart (fresh local model) [%s]", run_id, start,
                    self.engine.label)
        self.launch()
        return "rejoined"

    async def _prepare_join(self, peers: Mapping[str, dict]) -> None:
        """Engine-specific set-up before a mid-run join's first round."""

    def launch(self) -> None:
        self._task = asyncio.create_task(self._loop(), name=f"run-{self.run_id}")

    def pause(self) -> bool:
        if self.state != "running":
            return False
        self.state = "paused"
        self._resume.clear()
        self.db.audit(node_id=self.cfg.node_id, event="run_paused", run_id=self.run_id, round_num=self.current_round)
        self.db.heartbeat(self.cfg.node_id, self.run_id, self.state, self.current_round)
        return True

    def resume(self) -> bool:
        if self.state != "paused":
            return False
        self.state = "running"
        self._resume.set()
        self.db.audit(node_id=self.cfg.node_id, event="run_resumed", run_id=self.run_id, round_num=self.current_round)
        self.db.heartbeat(self.cfg.node_id, self.run_id, self.state, self.current_round)
        return True

    def stop(self) -> bool:
        """End the run now (the organiser's Stop): its task is cancelled, so the loop ends it as "stopped"."""
        if not self.active or self._task is None or self._task.done():
            return False
        self.db.audit(node_id=self.cfg.node_id, event="run_stopped", run_id=self.run_id, round_num=self.current_round)
        self._task.cancel()
        return True

    async def shutdown(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass

    # -- the loop -------------------------------------------------------------
    async def _boundary(self, r: int) -> bool:
        """Round boundary: apply the membership documents due at round r. False if I left the chain."""
        for doc in self._due(r):
            self._apply_membership(doc, r)
        return self.in_chain

    def _left(self, run_id: str) -> None:
        self.state = "left"
        log.warning("left the chain at the start of round %d (epoch %d)", self.current_round + 1, self.epoch)

    async def _loop(self) -> None:
        run_id = self.run_id
        try:
            for r in range(self.start_round, self.total_rounds + 1):
                await self._resume.wait()
                if not await self._boundary(r):
                    self._left(run_id)
                    return
                self.current_round = r
                self.db.round_started(run_id, self.cfg.node_id, r, len(self.neighbours))

                local = await asyncio.to_thread(self.engine.train_round, r)
                pkg = await asyncio.to_thread(self.engine.package_update, r)
                await asyncio.gather(*(self._send(n, pkg, run_id, r) for n in self.neighbours))
                received = await self._collect(run_id, r)
                expected = {n.id for n in self.neighbours if self._owed(n.id, r)} | set(received)
                await asyncio.to_thread(self.engine.apply_neighbor_update, list(received.values()))
                ev = await asyncio.to_thread(self.engine.evaluate)

                m = RoundMetrics(r, ev.loss, ev.accuracy, local.train_loss, len(received), len(expected))
                self.history.append(m)
                self.db.record_metrics(run_id=run_id, node_id=self.cfg.node_id, round_num=r, loss=ev.loss,
                                       accuracy=ev.accuracy, train_loss=local.train_loss, n_train=local.n_train,
                                       n_test=ev.n_test, epoch=self.epoch, chain_size=len(self.membership.chain))
                self.db.round_finished(run_id, self.cfg.node_id, r, len(received))
                self.db.heartbeat(self.cfg.node_id, run_id, self.state, r)
                log.info("round %d/%d loss=%.4f acc=%.3f heard %d/%d neighbours [%s]", r, self.total_rounds,
                         ev.loss, ev.accuracy, len(received), len(self.neighbours), self.engine.label)
                self._drop_inbox(run_id, r)
                if r < self.total_rounds:
                    await asyncio.sleep(self.cfg.timing.round_pause_s)
            self.state = "completed"
            self.db.audit(node_id=self.cfg.node_id, event="run_completed", run_id=run_id, round_num=self.total_rounds,
                          detail={"engine": self.engine.label, **(asdict(self.history[-1]) if self.history else {})})
            log.info("run %s completed [%s]", run_id, self.engine.label)
        except WaitLimitReached as exc:
            self._gave_up(run_id, exc)
        except asyncio.CancelledError:
            self.state = "stopped"
            raise
        except Exception as exc:  # noqa: BLE001
            self.state = "failed"
            log.exception("run %s failed", run_id)
            self.db.audit(node_id=self.cfg.node_id, event="run_failed", run_id=run_id, round_num=self.current_round,
                          detail={"error": str(exc)})
        finally:
            self._finish(run_id)

    def _finish(self, run_id: str) -> None:
        """Whatever ended the run: close a wait still open, remember the run as over, apply held documents."""
        if self.waiting is not None:  # stopped (or failed) while waiting
            self._end_wait(run_id, self.current_round, f"the run {self.state} while it waited")
        self._finished_runs = (self._finished_runs + [run_id])[-32:]
        self._ended_as[run_id] = WAIT_LIMIT if self.run_end else self.state
        for old in list(self._ended_as)[:-32]:
            del self._ended_as[old]
        self._flush_pending()
        self.db.heartbeat(self.cfg.node_id, run_id, self.state, self.current_round)

    def _gave_up(self, run_id: str, exc: WaitLimitReached) -> None:
        """The run waited too long for a member: it ends without agreement, and says why."""
        self.state = ENDED_WITHOUT_CONSENSUS
        self.run_end = {"reason": WAIT_LIMIT, **exc.detail}
        self.waiting = None
        self.db.audit(node_id=self.cfg.node_id, event="run_ended_without_consensus", run_id=run_id,
                      round_num=self.current_round,
                      detail={"engine": self.engine.label, "converged": False, "ended": WAIT_LIMIT, **exc.detail})
        log.error("run %s ended without agreement at round %d: %s", run_id, self.current_round, exc.detail["why"])

    def signed_headers(self, body: bytes, headers: dict[str, str], context: str = "update") -> dict[str, str]:
        if self.signing_key is not None:
            headers[wire.H_SIGNATURE] = security.sign(self.signing_key, body, headers, context)
        return headers

    async def _send(self, n: Neighbour, pkg: UpdatePackage, run_id: str, r: int,
                    extra_headers: dict[str, str] | None = None) -> tuple[Neighbour, bool]:
        n, participating, _ = await self._post_update(n, pkg, run_id, r, extra_headers)
        return n, participating

    async def _post_update(self, n: Neighbour, pkg: UpdatePackage, run_id: str, r: int,
                           extra_headers: dict[str, str] | None = None, *,
                           retry: bool = False) -> tuple[Neighbour, bool, bool]:
        """POST one signed update; returns (neighbour, participating, on_time) and logs it to updates_meta.

        An update the neighbour did not take (unreachable, refused, or not in the run yet) is kept and sent again
        while the round waits (`retry=True`: a failed retry is not logged again, only the one that gets through)."""
        headers = self.signed_headers(pkg.body, {
            wire.H_RUN: run_id,
            wire.H_ROUND: str(r),
            wire.H_SENDER: self.cfg.node_id,
            wire.H_RECEIVER: n.id,
            wire.H_EPOCH: str(self.epoch),
            **({wire.H_LOG_HEAD: self.log_head} if self.log_head else {}),
            wire.H_CHECKSUM: pkg.checksum,
            wire.H_DTYPE: pkg.dtype,
            **(extra_headers or {}),
        })
        headers |= {wire.H_SECRET: self.cfg.shared_secret, "Content-Type": "application/octet-stream"}
        participating = on_time = False
        ended = None
        final = False  # the neighbour refused this packet for good and no longer waits for it
        before = self.neighbour_status.get(n.id)
        error: BaseException | None = None
        try:
            resp = await self.client.post(f"{n.url}/update", content=pkg.body, headers=headers)
            if resp.status_code == 200:
                status = "delivered"
                answer = resp.json()
                participating = bool(answer.get("participating"))
                on_time = bool(answer.get("on_time", participating))
                ended = answer.get("ended") if not participating else None
            else:
                status = f"rejected-{resp.status_code}"
                final = resp.headers.get(wire.H_REFUSED) == "final"
        except httpx.HTTPError as exc:
            status = "tls-key-mismatch" if pinning.is_pin_error(exc) else "unreachable"
            error = exc
        # a retry of the same failure is not logged again: only a change, and the attempt that gets through
        quiet = retry and not participating and status == before
        if not quiet and status == "unreachable":
            log.warning("round %d: neighbour %s unreachable (%s)", r, n.id, type(error).__name__)
        elif not quiet and status == "tls-key-mismatch":
            self.tls_refused(n.id, error, run_id, r)
        if run_id == self.run_id:
            self._delivery.setdefault(r, {})[n.id] = (participating, on_time)
            if participating:
                self._undelivered.pop(n.id, None)
                self._ended_peers.pop(n.id, None)  # in the run again (rejoined from its checkpoint)
            elif isinstance(ended, str) and ended in DRAINED:
                self._ended_peers[n.id] = ended  # its copy of this run is over: nothing to send it any more
                self._undelivered.pop(n.id, None)
            elif isinstance(ended, str) and ended:  # ended there some other way: still owed, named for the display
                self._ended_peers[n.id] = ended
                self._undelivered[n.id] = (r, pkg, extra_headers)
            elif final:
                # refused for good, and the neighbour said so: it no longer waits for this packet, so I drop it too.
                # It counts as not taken on time (no dual step on this edge for round r, at both ends)
                self._undelivered.pop(n.id, None)
            else:  # unreachable, a server error, its TLS key changed, not in the run (yet), or a refusal it did not
                # make final (it still waits for the packet): sent again while the round waits, so both ends agree
                self._undelivered[n.id] = (r, pkg, extra_headers)
        self.neighbour_status[n.id] = status
        if quiet:
            return n, participating, on_time
        self.db.update_sent(run_id=run_id, round_num=r, sender=self.cfg.node_id, receiver=n.id,
                            payload_bytes=pkg.payload_bytes if status == "delivered" else 0,
                            full_precision_bytes=pkg.full_precision_bytes, bits=pkg.bits, dtype=pkg.dtype,
                            checksum=pkg.checksum, status=status)
        if status not in ("delivered", "tls-key-mismatch"):
            self.db.audit(node_id=self.cfg.node_id, event="neighbour_unreachable" if status == "unreachable" else "update_rejected",
                          run_id=run_id, round_num=r, sender=self.cfg.node_id, receiver=n.id, detail={"status": status})
        return n, participating, on_time

    def tls_refused(self, peer: str, exc: BaseException, run_id: str | None = None, r: int | None = None) -> None:
        """A neighbour's certificate key is not the one on record: refused before anything was sent."""
        log.error("refused to send to %s: %s", peer, exc)
        self.db.audit(node_id=self.cfg.node_id, event="tls_pin_mismatch", run_id=run_id, round_num=r,
                      sender=self.cfg.node_id, receiver=peer, detail={"reason": str(exc)})

    async def _collect(self, run_id: str, r: int) -> dict[str, NeighborUpdate]:
        """Hold round r until every neighbour still owed has sent its update and taken mine; then its updates."""
        await self._hold(run_id, r)
        neighbour_ids = {n.id for n in self.neighbours}
        async with self._cond:
            got = dict(self._inbox.get((run_id, r), {}))
        return {s: u for s, u in got.items() if s in neighbour_ids}

    # -- waiting for a member that stopped answering (R15) ----------------------
    def _removal(self, m: str) -> Membership | None:
        """A directory-signed document I hold for a coming boundary that takes m (or me) out of the chain."""
        for d in self._pending:
            if not d.has(m) or not d.has(self.cfg.node_id):
                return d
        return None

    def _owed(self, m: str, r: int) -> bool:
        """Whether round r still waits for neighbour m: always, unless the directory has scheduled it (or me) out
        of the chain, or its own copy of the run finished at the agreed stop or the round limit (DRAINED). A copy
        that ended there any other way (failed, its wait limit, stopped) is waited for like a silent member. Never
        skipped because it is merely slow or silent, and never ended because of what a neighbour says."""
        return self._ended_peers.get(m) not in DRAINED and self._removal(m) is None

    def _not_owed_because(self, m: str, r: int) -> str:
        if (r, m) in self._refused:
            return "sent a packet for this round that I refused (update_rejected)"
        d = self._removal(m)
        if d is not None:
            when = f", from round {d.effective_round}" if d.effective_round else ""
            return f"scheduled out of the chain by the directory (epoch {d.epoch}{when}: {d.reason})"
        if self._ended_peers.get(m) in DRAINED:
            return f"its copy of the run is over ({self._ended_peers[m]})"
        return "answered"

    def _can_send(self, m: str) -> bool:
        return True

    def _awaits_update(self, m: str, r: int) -> bool:
        """Whether round r still waits for m's own round-r update (an owed neighbour; ADMM: unless it is past r).
        After a gossip rejoin, not for a round the neighbour had already reached: it may have sent that update to
        my old process, and it never sends it again."""
        return r >= self._rejoined_at.get(m, 0)

    def _missing(self, run_id: str, r: int, recv: bool) -> dict[str, str]:
        """Neighbours round r still waits for: m -> "update" (its update has not arrived) or "delivery" (mine has
        not reached it)."""
        got = self._inbox.get((run_id, r), {})
        out = {}
        for n in self.neighbours:
            if not self._owed(n.id, r):
                self._undelivered.pop(n.id, None)
            elif n.id in self._undelivered:
                out[n.id] = "delivery"
            elif recv and n.id not in got and (r, n.id) not in self._refused and self._awaits_update(n.id, r):
                out[n.id] = "update"
        return out

    async def _retry_deliveries(self, run_id: str) -> None:
        sends = [(n, *self._undelivered[n.id]) for n in self.neighbours
                 if n.id in self._undelivered and self._can_send(n.id)]
        await asyncio.gather(*(self._post_update(n, pkg, run_id, rr, extra, retry=True)
                               for n, rr, pkg, extra in sends))

    async def _diagnose(self, run_id: str, missing: dict[str, str]) -> dict[str, tuple[str, list[str]]]:
        """Why each missing neighbour is late, and whom the run really waits for: m -> (reason, [hospital ids]).

        A neighbour that answers but has not sent its update is usually waiting itself: its public GET /status
        names whom it waits for, so the whole chain names the hospital that actually dropped. That answer is a
        hint for the display only: it never decides whether or how long a round waits."""
        def ended_there(m: str, how: str) -> tuple[str, str, list[str]]:
            if how == "failed":
                return m, "its run failed there (it rejoins after a restart)", [m]
            return m, (f"its copy of the run ended ({how}); mine ends only at my own wait limit, "
                       "or when the organiser stops the run or removes it"), [m]

        async def one(m: str, kind: str) -> tuple[str, str, list[str]]:
            n = self.neighbour(m)
            if kind == "delivery" and self._ended_peers.get(m) not in (None, *DRAINED):
                return ended_there(m, self._ended_peers[m])
            if kind == "delivery" or n is None:
                last = self.neighbour_status.get(m) or "unreachable"
                why = {"unreachable": "not answering", "delivered": "answering but not in this run (restarted?)",
                       "tls-key-mismatch": "its TLS key is not the one on record (refused before sending)"}
                return m, why.get(last, f"refusing my update ({last})"), [m]
            try:
                s = (await self.client.get(f"{n.url}/status")).json()
            except httpx.HTTPError as exc:
                if pinning.is_pin_error(exc):  # refused before anything was sent, as for an update
                    if self.neighbour_status.get(m) != "tls-key-mismatch":
                        self.tls_refused(m, exc, run_id, self.current_round)
                    self.neighbour_status[m] = "tls-key-mismatch"
                    return m, "its TLS key is not the one on record (refused before sending)", [m]
                return m, "not answering", [m]
            except ValueError:
                return m, "not answering", [m]
            if not isinstance(s, dict) or s.get("run_id") != run_id:
                return m, "answering but not in this run (restarted?)", [m]
            if s.get("run_state") not in ACTIVE:
                end = s.get("run_end") if isinstance(s.get("run_end"), dict) else {}
                how = WAIT_LIMIT if end.get("reason") == WAIT_LIMIT else str(s.get("run_state"))
                if how in DRAINED:
                    self._ended_peers[m] = how
                    return m, f"its copy of the run is over ({how})", []
                return ended_there(m, how)
            w = s.get("waiting") if isinstance(s.get("waiting"), dict) else {}
            named = [x for x in (w.get("for") or []) if isinstance(x, str)]
            if self.cfg.node_id in named:  # it waits for me as I wait for it: the trouble is between us two
                return m, "answering, but cannot reach me", [m]
            roots = [x for x in named if self.member(x) is not None]
            if roots:
                return m, f"waiting for {', '.join(roots)} itself", roots
            return m, "answering, but its update has not arrived", [m]

        return {m: (why, roots) for m, why, roots in
                await asyncio.gather(*(one(m, kind) for m, kind in missing.items()))}

    async def _hold(self, run_id: str, r: int, *, recv: bool = True) -> None:
        """Hold round r until every neighbour still owed (_owed) has taken my round-r update and, with `recv`,
        sent me its own. Never skips one that is merely silent: after `round_timeout_s` the run is waiting
        (self.waiting, audit run_waiting), and it goes on by itself when that hospital answers again. Time spent
        paused by the organiser counts neither toward the timeout nor toward the wait limit."""
        for old in [k for k in self._delivery if k < r]:
            self._delivery.pop(old)
        self._refused = {k for k in self._refused if k[0] >= r}
        loop = asyncio.get_running_loop()
        t = self.cfg.timing
        prev = loop.time()
        held = 0.0
        next_check = min(t.wait_retry_s, t.round_timeout_s)
        last: dict[str, str] = {}
        while True:
            async with self._cond:
                missing = self._missing(run_id, r, recv)
                if not missing:
                    break
                try:
                    await asyncio.wait_for(self._cond.wait(), self.WAIT_TICK)
                except asyncio.TimeoutError:
                    pass
            now = loop.time()
            if self.state != "paused":
                held += now - prev
                if self.waiting is not None:
                    self._waited_s += now - prev
            prev = now
            if held < next_check:
                if self.waiting is not None:
                    self._tick_wait()
                    if self._waited_s >= t.wait_limit_s:
                        raise WaitLimitReached(self._limit_detail(r))
                continue
            next_check = held + t.wait_retry_s
            if self._undelivered:
                await self._retry_deliveries(run_id)
            if held >= t.round_timeout_s:
                async with self._cond:
                    missing = self._missing(run_id, r, recv)
                if missing:
                    last = missing
                    self._note_wait(run_id, r, await self._diagnose(run_id, missing))
                    if self._waited_s >= t.wait_limit_s:
                        raise WaitLimitReached(self._limit_detail(r))
        if self.waiting is not None:
            dropped = {m: why for m in last if (why := self._not_owed_because(m, r)) != "answered"}
            removed = {m: why for m, why in dropped.items() if self._removal(m) is not None}
            outcome = ("removed" if removed else "continued")
            how = ("; ".join(f"{m} {why}" for m, why in dropped.items()) if dropped
                   else f"{', '.join(self.waiting['for'])} answered again")
            self._end_wait(run_id, r, how, outcome=outcome, removed=sorted(removed))

    def _limit_detail(self, r: int, why: str | None = None) -> dict:
        w = self.waiting or {}
        return {"why": why or (f"waited {self._waited_s:.0f}s in total for {', '.join(w.get('for') or ['a member'])}"
                               f" (wait limit {self.cfg.timing.wait_limit_s:.0f}s)"),
                "waiting_for": w.get("for") or [], "waited_s": round(self._waited_s, 1),
                "wait_limit_s": self.cfg.timing.wait_limit_s, "round": r}

    def _tick_wait(self) -> None:
        w = self.waiting
        w["waited_s"] = round(self._waited_s, 1)
        w["gives_up_at"] = round(time.time() + max(0.0, self.cfg.timing.wait_limit_s - self._waited_s), 1)

    def _note_wait(self, run_id: str, r: int, why: dict[str, tuple[str, list[str]]]) -> None:
        """Enter (or update) the waiting state: whom the run waits for, which neighbours hold it, and since when."""
        roots = sorted({x for _, ids in why.values() for x in ids}) or sorted(why)
        if not roots:
            return
        names = {m: (self.member(m).display_name if self.member(m) else None) or m for m in roots}
        fresh = self.waiting is None
        if fresh:
            self.waiting = {"run_id": run_id, "since": round(time.time(), 1), "since_round": r}
        changed = fresh or self.waiting.get("for") != roots
        before = None if fresh else self._reported_gives_up_at
        self.waiting.update({"round": r, "for": roots, "names": names,
                             "neighbours": {m: reason for m, (reason, _) in sorted(why.items())},
                             "wait_limit_s": self.cfg.timing.wait_limit_s})
        self._tick_wait()
        # the hub sees a wait only through these rows: report again when the give-up time moved (an organiser
        # pause, which does not count toward the limit, pushes it later), so the hub never shows a stale one
        moved = before is not None and abs(self.waiting["gives_up_at"] - before) > self.GIVES_UP_DRIFT_S
        if changed or moved:
            self._reported_gives_up_at = self.waiting["gives_up_at"]
            detail = {k: self.waiting[k] for k in ("for", "names", "neighbours", "since", "waited_s", "wait_limit_s",
                                                    "gives_up_at")}
            self.db.audit(node_id=self.cfg.node_id, event="run_waiting", run_id=run_id, round_num=r, detail=detail)
            if not changed:
                return
            log.warning("run %s is waiting at round %d for %s (%s); it continues by itself when %s back, and ends "
                        "without agreement after %.0fs of waiting in total", run_id, r, ", ".join(roots),
                        "; ".join(f"{m}: {reason}" for m, (reason, _) in sorted(why.items())),
                        "it is" if len(roots) == 1 else "they are", self.cfg.timing.wait_limit_s)

    def _end_wait(self, run_id: str, r: int, how: str, *, outcome: str = "ended", removed: list[str] = ()) -> None:
        w, self.waiting = self.waiting, None
        detail = {"waited_for": w.get("for"), "since": w.get("since"), "since_round": w.get("since_round"),
                  "waited_s": round(time.time() - w["since"], 1), "total_waited_s": round(self._waited_s, 1),
                  "outcome": outcome, "how": how, **({"removed": list(removed)} if removed else {})}
        self.db.audit(node_id=self.cfg.node_id, event="run_wait_ended", run_id=run_id, round_num=r, detail=detail)
        log.warning("run %s waited %.0fs at round %d for %s: %s", run_id, detail["waited_s"], r,
                    ", ".join(w.get("for") or []), how)

    def _drop_inbox(self, run_id: str, r: int) -> None:
        for key in [k for k in self._inbox if k[0] != run_id or k[1] <= r]:
            self._inbox.pop(key, None)
