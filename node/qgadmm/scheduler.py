"""Head/tail two-phase round scheduling for Q-GADMM.

Every round, per the paper:

    HEAD phase   heads (odd positions) rebuild mirrors from pending packets, take
                 their primal step, quantize, and send to both neighbours - all
                 heads in parallel
    barrier      each tail waits for the packets of both head neighbours (a neighbour
                 that stops answering holds the round: node/runner.py, R15)
    TAIL phase   tails do the same, sending back to their heads
    all nodes    dual update on every edge, then log the primal residual
                 ||theta_hat_n - theta_hat_{n+1}||_2 per edge

Convergence: stop once the largest edge residual stays below epsilon for
`CONVERGED_STREAK` consecutive rounds, or at the round limit.

This module holds the choreography twice: `simulate()` runs a whole chain in one
process (tests, experiments/compare_engines.py), and `ChainRoundScheduler` runs
one node's side of it over HTTP inside the node container. Both call the same
engine methods in the same order.

Dual-update rule in the networked version: the edge (m, n) takes its round-r dual
step only if *both* directions of that round's exchange arrived on time. Each end
knows both facts - whether it accepted the neighbour's packet on time, and whether
the neighbour said it accepted ours on time (the /update response) - so both ends
make the same decision and their copies of lambda stay identical even when a
neighbour dies or is slow. A receiver decides "on time" atomically: once it stops
waiting for (round, sender), later packets for that round are answered
`on_time: false` and applied at its next phase as pending packets. It also answers
`on_time: false` for a packet that does not fold cleanly into its mirror (the
mirror needs a GET /snapshot resync first), so an edge whose mirror is out of sync
never takes the dual step at either end, whether or not the resync succeeds.

Networked convergence: each node only computes the residuals of its own edges, so
nodes gossip their recent per-edge residuals in a header. The first node that sees
every edge below epsilon for 3 consecutive rounds proposes a stop round a chain's
length plus 1 plus 3 rounds ahead (a fresh streak for neighbours to confirm it with
their own evidence); the proposal travels with the packets and every node stops after the
same round.

A proposal is a claim by another hospital, so it never ends a run on its own: a
node adopts a proposed stop only with the same evidence a proposer needs, its own
chain-wide consensus detection (`converged_round`, latched for the membership
epoch), and only for a round it has not already passed: an offer whose round has
gone by is dropped, never turned into "stop now". Detection reads one window: 3
consecutive rounds of the residual view in which every edge is known and below
epsilon, where my own edges enter the view only from rounds whose exchange
completed both ways (residuals I computed myself, never against the stale mirror
of a neighbour that is gone). One aligned window matters: a separate "my own last
3 rounds" check next to the lagged gossiped window almost never passes in the same
round at the noise floor, so an honest node would miss every agreed stop. A gossiped
residual for one of my own edges is ignored, and one for another edge is taken
from that edge's endpoint over any relayed copy. `run_completed` says
`converged: true` exactly when this node detected consensus itself.

Known limit: detection proves only the edges to honest neighbours. A hostile
neighbour can zero its own edge with me (echoing my model) and forge every
residual it relays, so a hospital whose every neighbour is hostile (a chain end
next to the attacker) can be made to stop at any round, logged as converged.
With one honest neighbour, a stop waits until that edge converged too.

Waiting for a member (R15): a round never goes on without a neighbour still in the
chain. Each phase holds (Runner._hold) until every owed neighbour has taken my packet
and, where the phase receives, sent me its own; an undelivered packet is sent again
while it holds. So the dual-update rule above still sees both facts for every edge
before the round closes, and a held round finishes exactly as an undisturbed one
would. A neighbour is no longer owed in three cases, the only ones that still give a
degraded round (stale mirror, no dual step on that edge, logged as round_degraded with
the reason): it rejoined after a restart at a later round (`_peer_round`, so round r
closes without its packet and round r+1 runs with it: no round is run twice), the
directory scheduled it out of the chain (it is not waited for until the boundary that
bridges its neighbours), or its own copy of the run is over (an agreed stop it reached
first, or the round limit). Both ends agree on every edge's dual step even when an
answer is lost: a resend of a packet I already counted on time (same round, sender
and checksum, kept in `_ack_log` past the window's close) is answered "on time" again,
never "late", so the sender takes the step I took. A packet refused for good is
dropped at both ends (the receiver records it, Runner.refused, and says so); any other
refusal is sent again. The convergence test and the aligned stop rule are untouched: a held round adds
no residual to the window until it completes, and a stop is still proposed only from
this node's own detection.

Membership changes (node/membership.py) land only at a round boundary, the same
round on every node, so the head/tail schedule never breaks: positions are
recomputed from the new chain (1, 3, 5, ... heads; 2, 4, ... tails), a removed
link's lambda and mirror are dropped, and a new link starts at lambda = 0 and
decodes nothing until both ends have fetched the other's full theta_hat with GET
/snapshot - the same resync rule a rejoin uses. No quantized packet is sent on a
link before that exchange. Consensus detection restarts with the new chain: only
rounds of the current membership epoch count toward the streak, and a stop agreed
under the old chain is dropped.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import asdict, dataclass, field
from typing import Callable, Mapping, Sequence

import httpx

from .. import pinning, security, wire
from ..engine import NeighborUpdate, UpdatePackage
from ..runner import ACTIVE, ENDED_WITHOUT_CONSENSUS, RoundMetrics, Runner, WaitLimitReached
from . import engine as qengine
from .state import HEAD, TAIL, ChainPosition, all_edges, clear_checkpoint, edge_key

log = logging.getLogger("medchain.qgadmm")

CONVERGED_STREAK = 3


def as_update(sender: str, round_num: int, pkg: UpdatePackage) -> NeighborUpdate:
    return NeighborUpdate(sender=sender, round=round_num, body=pkg.body, checksum=pkg.checksum, dtype=pkg.dtype,
                          seq=pkg.seq, base=pkg.base, produces=pkg.produces)


def converged(history: Sequence[dict[str, float] | None], edges: Sequence[str], epsilon: float,
              streak: int = CONVERGED_STREAK) -> bool:
    """True when the last `streak` rounds each have every edge's residual known and below epsilon."""
    if len(history) < streak:
        return False
    for rnd in history[-streak:]:
        if not rnd or any(e not in rnd for e in edges) or max(rnd[e] for e in edges) >= epsilon:
            return False
    return True


@dataclass
class SimRound:
    round: int
    residuals: dict[str, float]
    max_residual: float
    objective: float  # sum over nodes of local loss at each node's own theta, per training sample
    eval_loss: dict[str, float]
    payload_bytes: int  # this round, all messages
    cumulative_bits: int
    messages: int


@dataclass
class SimResult:
    rounds: list[SimRound] = field(default_factory=list)
    converged_at: int | None = None

    @property
    def final(self) -> SimRound:
        return self.rounds[-1]


def simulate(engines: Sequence, rounds: int, *, epsilon: float = 1e-3, stop_on_convergence: bool = True,
             on_round: Callable[[SimRound], None] | None = None) -> SimResult:
    """Run a Q-GADMM / GADMM chain in-process: no Docker, no HTTP, every packet on time."""
    order = sorted(engines, key=lambda e: e.pos.index)
    chain = order[0].pos.chain
    if [e.pos.node_id for e in order] != list(chain):
        raise ValueError("simulate() needs exactly one engine per chain position")
    heads = [e for e in order if e.pos.group == HEAD]
    tails = [e for e in order if e.pos.group == TAIL]
    edges = all_edges(chain)
    total_samples = sum(e.n_train for e in order)
    result = SimResult()
    history: list[dict[str, float]] = []
    cum_bits = 0
    for e in order:
        e.reset()

    for r in range(1, rounds + 1):
        inbox: dict[str, list[NeighborUpdate]] = {e.pos.node_id: [] for e in order}
        round_bytes = messages = 0

        def phase(group):
            nonlocal round_bytes, messages
            for e in group:
                e.apply_neighbor_update(inbox[e.pos.node_id])
                inbox[e.pos.node_id] = []
            for e in group:  # "in parallel": no node in a group reads another's output
                e.train_round(r)
                pkg = e.package_update(r)
                for m in e.pos.neighbours:
                    inbox[m].append(as_update(e.pos.node_id, r, pkg))
                    round_bytes += pkg.payload_bytes
                    messages += 1

        phase(heads)
        phase(tails)
        for e in heads:
            e.apply_neighbor_update(inbox[e.pos.node_id])
            inbox[e.pos.node_id] = []
        for e in order:
            res = e.apply_neighbor_update([])  # nothing pending; keeps the call order explicit
            assert not res.resync
            e.dual_update(set(e.pos.neighbours))
        residuals: dict[str, float] = {}
        for e in order:
            residuals.update(e.residuals())
        history.append(residuals)
        cum_bits += round_bytes * 8
        objective = sum(e.local_loss_mean() * e.n_train for e in order) / total_samples
        rec = SimRound(round=r, residuals=residuals, max_residual=max(residuals.values()) if residuals else 0.0,
                       objective=objective, eval_loss={e.pos.node_id: e.evaluate().loss for e in order},
                       payload_bytes=round_bytes, cumulative_bits=cum_bits, messages=messages)
        result.rounds.append(rec)
        if on_round:
            on_round(rec)
        if converged(history, edges, epsilon):
            result.converged_at = result.converged_at or r
            if stop_on_convergence:
                break
    return result


# ---------------------------------------------------------------------------
# networked: one node's side of the choreography, inside the node container
# ---------------------------------------------------------------------------


class ChainRoundScheduler(Runner):
    """Round loop for a Q-GADMM / GADMM node: head/tail phases over HTTP, checkpoints, rejoin."""

    # A lagging neighbour's pending packets are still needed (each builds on the last), so keep far more
    # than the gossip baseline does; a packet that is dropped anyway is recovered by a snapshot resync.
    INBOX_ROUNDS = 1024

    def __init__(self, cfg, engine: "qengine.QGADMMEngine", db, client: httpx.AsyncClient, *, checkpoint_path, **kw):
        self.pos = engine.pos
        self._needs_link: set[str] = set()  # new links whose full snapshot exchange has not happened yet
        super().__init__(cfg, engine, db, client, **kw)
        self.checkpoint_path = checkpoint_path
        self._reset_run_state()

    # -- membership -------------------------------------------------------------
    def _set_membership(self, doc) -> None:
        super()._set_membership(doc)
        if doc.has(self.cfg.node_id):
            pos = ChainPosition(doc.chain, self.cfg.node_id)
            added, _ = self.engine.relink(pos)
            self.pos = pos
            self._needs_link |= added
            self._needs_link &= set(pos.neighbours)
        self.edges = all_edges(doc.chain)

    def _apply_membership(self, doc, r) -> None:
        old = set(self.pos.neighbours)
        changed = self.membership is None or not doc.same_chain(self.membership)
        super()._apply_membership(doc, r)
        if not self.in_chain or r is None:
            return
        new = set(self.pos.neighbours)
        for m in old - new:
            for d in (self._closed_upto, self._peer_round, self._peer_alive):
                d.pop(m, None)
        for m in new - old:
            self._closed_upto[m] = r - 1
            self._peer_round.setdefault(m, 0)
            self._peer_alive[m] = True
        if changed:  # consensus must be re-established on the new chain
            self.stop_at = self.converged_round = self._stop_offer = None

    async def _link_new_neighbours(self, run_id: str, r: int) -> None:
        """Full theta_hat snapshot from each new neighbour before any quantized packet crosses the link."""
        for m in sorted(self._needs_link):
            if await self.resync_mirror(run_id, r, m, reason="new link: full snapshot exchange before any "
                                        "quantized update (lambda starts at 0)", rejoin_round=r):
                self._needs_link.discard(m)

    async def _prepare_join(self, peers) -> None:
        self._reset_run_state(start_round=self.start_round)
        self._needs_link = set(self.pos.neighbours)
        for s in peers.values():
            if s.get("stop_at"):
                self._offer_stop(int(s["stop_at"]))
        # start from the new neighbour's published model rather than from zero
        got = await self._fetch_snapshot(self.pos.left or self.pos.right)
        if got is not None:
            await asyncio.to_thread(self.engine.warm_start, got[0]["theta_hat"])

    def _reset_run_state(self, start_round: int = 1) -> None:
        self.start_round = start_round
        self.stop_at: int | None = None  # the round I stop after (my own consensus, or a proposal I verified)
        self.converged_round: int | None = None
        self._stop_offer: int | None = None  # earliest stop a neighbour proposed that I have not verified yet
        self.view: dict[int, dict[str, float]] = {}  # round -> edge -> residual (mine + gossiped)
        self._closed_upto = {m: start_round - 1 for m in self.pos.neighbours}  # windows closed up to this round
        self._peer_round = {m: 0 for m in self.pos.neighbours}  # latest round seen from each neighbour
        self._peer_alive = {m: True for m in self.pos.neighbours}
        self._acked: set[tuple[int, str]] = set()  # (round, sender) packets answered on_time
        # (round, sender) -> checksum of every packet I answered on_time, kept past the window's close: a resend of
        # the same packet (its sender lost my answer) is answered on_time again, never "late" (review F1)
        self._ack_log: dict[tuple[int, str], str] = {}

    # -- waiting for a member (R15) ---------------------------------------------
    def _awaits_update(self, m: str, r: int) -> bool:
        # a neighbour already past round r (it rejoined at a later round) never sends its round-r packet. It is still
        # owed the answer about mine: the resend is answered from its record of counted packets (_ack_log)
        return self._peer_round.get(m, 0) <= r

    def _not_owed_because(self, m: str, r: int) -> str:
        if self._owed(m, r) and self._peer_round.get(m, 0) > r and (r, m) not in self._refused:
            return f"rejoined from its checkpoint at round {self._peer_round[m]}"
        return super()._not_owed_because(m, r)

    def _can_send(self, m: str) -> bool:
        return m not in self._needs_link  # no quantized packet before the link's full snapshot exchange

    async def _retry_deliveries(self, run_id: str) -> None:
        if self._needs_link:  # a new neighbour that was down when its link was due: try the snapshot exchange again
            await self._link_new_neighbours(run_id, self.current_round)
        await super()._retry_deliveries(run_id)

    def _sent_ok(self, r: int) -> set[str]:
        """Neighbours that took my round-r packet on time (the response said so): one half of the dual rule."""
        return {m for m, (_, on_time) in self._delivery.get(r, {}).items() if on_time}

    # -- inbound --------------------------------------------------------------
    def _on_time(self, run_id: str, update: NeighborUpdate) -> bool:
        if run_id != self.run_id or update.round <= self._closed_upto.get(update.sender, 0):
            return False
        buffered = [ups[update.sender] for (rid, _), ups in self._inbox.items()
                    if rid == run_id and update.sender in ups]
        if not self.engine.applies_cleanly(update.sender, buffered):
            return False
        self._acked.add((update.round, update.sender))
        self._ack_log[(update.round, update.sender)] = update.checksum
        return True

    async def receive(self, run_id: str, update: NeighborUpdate, meta: Mapping[str, str] | None = None) -> dict:
        if (run_id == self.run_id and self.active
                and self._ack_log.get((update.round, update.sender)) == update.checksum):
            # the very packet I already counted, sent again because my answer was lost: it was counted on time, and
            # its sender must hear the same, or it would skip this edge's dual step while I took it (lambdas split)
            return {"participating": True, "on_time": True}
        if self._too_far_ahead(run_id, update.round):
            return await super().receive(run_id, update)
        if run_id == self.run_id and self.active and update.sender in self._peer_round:
            self._peer_round[update.sender] = max(self._peer_round[update.sender], update.round)
            self._peer_alive[update.sender] = True
            if update.round >= (self.epoch_start_round or 1):  # a stop agreed under an older chain is void
                self._absorb(meta or {}, update.sender)
        return await super().receive(run_id, update)

    def _absorb(self, meta: Mapping[str, str], sender: str) -> None:
        # Known limit: for an edge whose endpoints are both not my neighbours, the first relayed value wins, so a
        # hostile hospital can pre-fill residuals for edges it does not own. A stop is still adopted or proposed
        # only after I detected consensus myself, on a window where my own edges were freshly exchanged. That
        # proves only my edges to honest neighbours: if every neighbour is hostile (a chain end next to the
        # attacker), it can echo my model, forge the rest and stop me at any round (module docstring). With one
        # honest neighbour, an attacker can trim only the lead rounds after that edge converged. Authenticated
        # per-edge residuals are follow-up work, together with the ledger / k-of-n run control.
        raw = meta.get(wire.H_VIEW)
        if raw:
            own = {edge_key(self.pos.edge_with(m)) for m in self.pos.neighbours}
            try:
                for rnd, edges in json.loads(raw).items():
                    mine = self.view.setdefault(int(rnd), {})
                    for e, v in edges.items():
                        # my own edges: only what I computed; another edge: its endpoint's word beats a relayed copy
                        if e in self.edges and e not in own and (e not in mine or sender in e.split("|")):
                            mine[e] = float(v)
            except (ValueError, TypeError, AttributeError):
                log.warning("ignoring malformed residual view header")
        stop = meta.get(wire.H_STOP)
        if stop and stop.isdigit():
            self._offer_stop(int(stop))

    def _propose_stop(self, r: int) -> None:
        if self.stop_at is None or r < self.stop_at:
            self.stop_at = r

    def _offer_stop(self, r: int) -> None:
        """Another hospital proposes stopping after round r: kept until I detect consensus myself (_finish_round)."""
        if r < self.current_round or (self.stop_at is not None and r >= self.stop_at):
            return  # already passed, or no earlier than the stop I hold
        if self._stop_offer is None or r < self._stop_offer:
            self._stop_offer = r

    def note_rejoin(self, requester: str, rejoin_round: int) -> None:
        """A restarted neighbour resumes at rejoin_round: it will never send packets for earlier rounds.

        (_peer_round[m] > r means "m is past round r"; _wait never waits for such a packet.)"""
        self._peer_round[requester] = max(self._peer_round.get(requester, 0), rejoin_round)
        self._peer_alive[requester] = True

    # -- control ----------------------------------------------------------------
    async def start(self, run_id: str, rounds: int, initiated_by: str) -> str:
        outcome = await super().start(run_id, rounds, initiated_by)
        if outcome == "started":
            self.engine.reset(run_id)
            clear_checkpoint(self.checkpoint_path)
            self._reset_run_state()
            self._needs_link = set()  # every node starts from zero: all mirrors already agree
        return outcome

    # -- the loop -------------------------------------------------------------
    async def _loop(self) -> None:
        run_id = self.run_id
        stopped = False
        try:
            r = self.start_round
            while r <= self.total_rounds:
                await self._resume.wait()
                if not await self._boundary(r):
                    self._left(run_id)
                    return
                self.current_round = r
                await self._link_new_neighbours(run_id, r)
                self.db.round_started(run_id, self.cfg.node_id, r, len(self.neighbours))
                if self.pos.group == HEAD:
                    local, completed, heard, missing = await self._head_round(run_id, r)
                else:
                    local, completed, heard, missing = await self._tail_round(run_id, r)
                await self._finish_round(run_id, r, local, completed, heard, missing)
                if self.stop_at is not None and r >= self.stop_at:
                    stopped = True
                    break
                r += 1
                if r <= self.total_rounds:
                    await asyncio.sleep(self.cfg.timing.round_pause_s)
            # agreement: this node detected consensus itself (a stop a neighbour proposes is adopted only after that,
            # _finish_round). Without it, the run used up its round limit and the hospitals' models still differ.
            agreed = self.converged_round is not None
            self.state = "completed" if agreed else ENDED_WITHOUT_CONSENSUS
            last = asdict(self.history[-1]) if self.history else {}
            self.db.audit(node_id=self.cfg.node_id, event="run_completed" if agreed else "run_ended_without_consensus",
                          run_id=run_id, round_num=self.current_round,
                          detail={"engine": self.engine.label, "converged": self.converged_round is not None,
                                  "ended": "consensus" if stopped else "round limit",
                                  "converged_round": self.converged_round, "stopped_at": self.current_round, **last})
            if agreed:
                log.info("run %s completed at round %d (%s; consensus detected at %s) [%s]", run_id, self.current_round,
                         "agreed stop" if stopped else "round limit", self.converged_round, self.engine.label)
            else:
                log.warning("run %s ended at its round limit (%d) without consensus [%s]", run_id,
                            self.current_round, self.engine.label)
        except WaitLimitReached as exc:
            self._gave_up(run_id, exc)
        except asyncio.CancelledError:
            self.state = "stopped"
            raise
        except Exception as exc:  # noqa: BLE001
            self.state = "failed"
            log.exception("run %s failed", run_id)
            self.db.audit(node_id=self.cfg.node_id, event="run_failed", run_id=run_id, round_num=self.current_round,
                          detail={"error": str(exc), "engine": self.engine.label})
        finally:
            self._finish(run_id)

    async def _head_round(self, run_id: str, r: int):
        # rebuild mirrors from any pending (late) tail packets of earlier rounds, then primal step,
        # quantize, send to both. Round-r packets stay buffered until round r's window closes, so every
        # packet answered on_time is exactly one that _wait returns.
        await self._apply(run_id, r, self._take(run_id, r - 1))
        local = await asyncio.to_thread(self.engine.train_round, r)
        await self._send_all(run_id, r)
        got = await self._wait(run_id, r)  # holds until every owed tail has taken my packet and sent its own
        current = await self._apply(run_id, r, self._take(run_id, r))
        received_ok = self._counted(r, got) & current
        missing = sorted(set(self.pos.neighbours) - set(got))
        return local, self._sent_ok(r) & received_ok, len(got), missing

    async def _tail_round(self, run_id: str, r: int):
        # barrier: wait for both heads' round-r packets (a silent head holds the round: it is never skipped)
        got = await self._wait(run_id, r)
        current = await self._apply(run_id, r, self._take(run_id, r))
        received_ok = self._counted(r, got) & current
        local = await asyncio.to_thread(self.engine.train_round, r)
        await self._send_all(run_id, r)
        # the round closes only once each owed head has answered whether it took my packet on time, so both ends
        # of every edge make the same dual-update decision even after a head was unreachable for a while
        await self._hold(run_id, r, recv=False)
        missing = sorted(set(self.pos.neighbours) - set(got))
        return local, self._sent_ok(r) & received_ok, len(got), missing

    async def _send_all(self, run_id: str, r: int) -> tuple[set[str], set[str]]:
        pkg = await asyncio.to_thread(self.engine.package_update, r)
        extra = {wire.H_SEQ: str(pkg.seq), wire.H_BASE: pkg.base or "", wire.H_PRODUCES: pkg.produces or "",
                 wire.H_VIEW: self._view_header(), wire.H_MODEL: self.engine.spec_hash}
        relay = self.stop_at if self.stop_at is not None else self._stop_offer  # each receiver verifies it itself
        if relay is not None:
            extra[wire.H_STOP] = str(relay)
        # no quantized packet on a link whose full snapshot exchange has not happened yet: it is kept, and sent once
        # that exchange succeeds (_retry_deliveries)
        for n in self.neighbours:
            if n.id in self._needs_link:
                self._undelivered[n.id] = (r, pkg, extra)
        for old in [k for k in self._delivery if k < r]:
            self._delivery.pop(old)
        sent = await asyncio.gather(*(self._post_update(n, pkg, run_id, r, extra) for n in self.neighbours
                                      if n.id not in self._needs_link))
        for n, participating, _ in sent:
            self._peer_alive[n.id] = participating
        return {n.id for n, _, on_time in sent if on_time}, {n.id for n, participating, _ in sent if participating}

    def _view_header(self) -> str:
        keep = sorted(self.view)[-(CONVERGED_STREAK + len(self.pos.chain)):]
        return json.dumps({str(k): {e: round(v, 12) for e, v in self.view[k].items()} for k in keep},
                          separators=(",", ":"))

    async def _wait(self, run_id: str, r: int) -> dict[str, NeighborUpdate]:
        """Hold until every owed neighbour's round-r packet is here (Runner._hold), then close round r's window
        for everyone. A neighbour that has already moved past round r will never send its round-r packet, so it
        is not waited for. A packet that lands between the last check and the close is still in the inbox, so
        every packet answered on_time is exactly one returned here."""
        await self._hold(run_id, r)
        async with self._cond:
            got = {s: u for s, u in self._inbox.get((run_id, r), {}).items() if s in self._closed_upto}
            for m in self._closed_upto:
                self._closed_upto[m] = max(self._closed_upto[m], r)
        return got

    def _counted(self, r: int, got: Mapping[str, NeighborUpdate]) -> set[str]:
        """Senders of round-r packets I answered on_time (the only ones the sender counts too)."""
        counted = {m for m in got if (r, m) in self._acked}
        self._acked = {k for k in self._acked if k[0] > r}
        keep = r - self.AHEAD_ROUNDS - len(self.pos.chain)
        self._ack_log = {k: v for k, v in self._ack_log.items() if k[0] > keep}
        return counted

    def _take(self, run_id: str, upto: int) -> list[NeighborUpdate]:
        """Buffered packets of this run up to round `upto`, from current neighbours only (a removed link's are dropped)."""
        out = []
        current = set(self.pos.neighbours)
        for key in sorted(k for k in self._inbox if k[0] != run_id or k[1] <= upto):
            ups = self._inbox.pop(key)
            if key[0] == run_id:
                out.extend(u for u in ups.values() if u.sender in current)
        return out

    async def _apply(self, run_id: str, r: int, updates: list[NeighborUpdate]) -> set[str]:
        """Fold packets into the mirrors; resync any mirror that no longer matches. Returns in-sync senders."""
        res = await asyncio.to_thread(self.engine.apply_neighbor_update, updates)
        for m, reason in res.rejected:
            self.db.audit(node_id=self.cfg.node_id, event="update_rejected", run_id=run_id, round_num=r, sender=m,
                          receiver=self.cfg.node_id, detail={"reason": reason, "action": "dropped; mirror resync",
                                                             "engine": self.engine.label})
        ok = set(res.applied) | set(res.duplicate)
        for m in res.resync:
            if await self.resync_mirror(run_id, r, m, reason="packet base does not match my mirror"):
                ok.add(m)
                self._needs_link.discard(m)
            else:
                ok.discard(m)
        return ok

    async def _finish_round(self, run_id: str, r: int, local, completed: set[str], heard: int, missing: list[str]):
        if local.rolled_back:
            self.db.audit(node_id=self.cfg.node_id, event="round_rolled_back", run_id=run_id, round_num=r,
                          detail={"reason": "the primal step produced a non-finite or out-of-range model; kept "
                                            "the previous one", "engine": self.engine.label})
        await asyncio.to_thread(self.engine.dual_update, completed)
        residuals = await asyncio.to_thread(self.engine.residuals)
        # my own edges count toward consensus only on rounds whose exchange completed both ways (never a stale mirror)
        fresh = {edge_key(self.pos.edge_with(m)) for m in completed if m in self.pos.neighbours}
        self.view.setdefault(r, {}).update({e: v for e, v in residuals.items() if e in fresh})
        for old in [k for k in self.view if k < r - 4 * len(self.pos.chain)]:
            self.view.pop(old)
        ev = await asyncio.to_thread(self.engine.evaluate)
        degraded = bool(missing)
        stale = sorted(edge_key(self.pos.edge_with(m)) for m in self.pos.neighbours if m not in completed)
        if degraded:
            why = {m: self._not_owed_because(m, r) for m in missing}
            self.db.audit(node_id=self.cfg.node_id, event="round_degraded", run_id=run_id, round_num=r,
                          detail={"missing": missing, "phase": self.pos.group, "stale_edges": stale,
                                  "reason": "no packet from a neighbour the round no longer waits for; reused the "
                                            "stale mirror", "why": why, "engine": self.engine.label})
        if self.converged_round is None and self._detect_consensus():
            # the lead covers the gossip hops plus a fresh streak, so a neighbour whose residuals wobble at the
            # noise floor can still confirm the stop with its own evidence before the agreed round
            self._propose_stop(r + len(self.pos.chain) + 1 + CONVERGED_STREAK)
            self.db.audit(node_id=self.cfg.node_id, event="consensus_detected", run_id=run_id, round_num=r,
                          detail={"converged_round": self.converged_round, "stop_at": self.stop_at,
                                  "epsilon": self.cfg.epsilon, "engine": self.engine.label, "epoch": self.epoch,
                                  "chain": list(self.pos.chain)})
        offer = self._stop_offer
        if offer is not None and offer < r:  # stale: the agreed round has passed, never adopt it as "stop now"
            self._stop_offer = offer = None
        if (offer is not None and (self.stop_at is None or offer < self.stop_at)
                and self.converged_round is not None):  # the same evidence a proposer needs (latched for the epoch)
            self._stop_offer = None
            self._propose_stop(offer)
            self.db.audit(node_id=self.cfg.node_id, event="stop_accepted", run_id=run_id, round_num=r,
                          detail={"proposed": offer, "stop_at": self.stop_at, "own_edges": residuals,
                                  "epsilon": self.cfg.epsilon, "engine": self.engine.label})
        max_res = max(residuals.values()) if residuals else None
        m = RoundMetrics(r, ev.loss, ev.accuracy, local.train_loss, heard, len(self.neighbours),
                         max_residual=max_res, degraded=degraded)
        self.history.append(m)
        self.db.record_metrics(run_id=run_id, node_id=self.cfg.node_id, round_num=r, loss=ev.loss,
                               accuracy=ev.accuracy, train_loss=local.train_loss, n_train=local.n_train,
                               n_test=ev.n_test, epoch=self.epoch, chain_size=len(self.pos.chain),
                               residuals={"edges": residuals, "exchanged": sorted(completed), "stale_edges": stale,
                                          "degraded": degraded, "epsilon": self.cfg.epsilon,
                                          "group": self.pos.group, "bits": self.engine.bits, "epoch": self.epoch})
        self.db.round_finished(run_id, self.cfg.node_id, r, heard)
        self.db.heartbeat(self.cfg.node_id, run_id, self.state, r)
        if self.cfg.checkpoint_every and r % self.cfg.checkpoint_every == 0:
            size = await asyncio.to_thread(self.engine.save, self.checkpoint_path)
            log.info("round %d: checkpoint saved (%d bytes)", r, size)
        log.info("round %d/%d [%s] loss=%.4f max residual=%s exchanged=%s%s", r, self.total_rounds, self.pos.group,
                 ev.loss, f"{max_res:.2e}" if max_res is not None else "-", sorted(completed),
                 f" DEGRADED missing={missing}" if degraded else "")

    def _detect_consensus(self) -> bool:
        since = self.epoch_start_round or 1  # only rounds run on the current chain count
        full = [k for k in sorted(self.view) if k >= since and all(e in self.view[k] for e in self.edges)]
        if len(full) < CONVERGED_STREAK:
            return False
        last = full[-CONVERGED_STREAK:]
        if last != list(range(last[0], last[0] + CONVERGED_STREAK)):
            return False
        if converged([self.view[k] for k in last], self.edges, self.cfg.epsilon):
            self.converged_round = last[-1]
            return True
        return False

    # -- resync and rejoin (GET /snapshot) --------------------------------------
    async def _fetch_snapshot(self, m: str, rejoin_round: int | None = None) -> tuple[dict, int] | None:
        n = self.peer(m)
        if n is None:
            return None
        params = {"requester": self.cfg.node_id}
        if rejoin_round is not None:
            params["rejoin_round"] = str(rejoin_round)
        try:
            resp = await self.client.get(f"{n.url}/snapshot", params=params,
                                         headers={wire.H_SECRET: self.cfg.shared_secret})
        except httpx.HTTPError as exc:
            if pinning.is_pin_error(exc):
                self.tls_refused(m, exc, self.run_id, self.current_round)
            else:
                log.warning("snapshot from %s failed: %s", m, type(exc).__name__)
            return None
        if resp.status_code != 200:
            log.warning("snapshot from %s refused: %s", m, resp.status_code)
            return None
        body = resp.content
        if self.signing_key is not None:  # the snapshot replaces my mirror wholesale: it must really be m's
            try:
                security.verify(security.parse_public_key(n.public_key or ""), resp.headers.get(wire.H_SIGNATURE), body,
                                {k: v for k, v in resp.headers.items() if k.lower().startswith("x-medchain-")}, "snapshot")
            except (security.SignatureError, ValueError) as exc:
                log.error("snapshot from %s rejected: %s", m, exc)
                self.db.audit(node_id=self.cfg.node_id, event="snapshot_rejected", run_id=self.run_id, sender=m,
                              receiver=self.cfg.node_id, detail={"reason": str(exc)})
                return None
        model = resp.headers.get(wire.H_MODEL)
        if model != self.engine.spec_hash:  # same d is not the same model: never adopt another model's weights
            log.error("snapshot from %s refused: model spec %s, mine is %s", m, model, self.engine.spec_hash)
            self.db.audit(node_id=self.cfg.node_id, event="snapshot_rejected", run_id=self.run_id, sender=m,
                          receiver=self.cfg.node_id,
                          detail={"reason": f"model spec {model} is not {self.engine.spec_hash}"})
            return None
        try:  # a neighbour's snapshot replaces my mirror (or, on a rejoin, my own theta_hat): check it first
            snap = qengine.parse_snapshot(body, self.engine.d, int(resp.headers[wire.H_SEQ]),
                                          int(resp.headers[wire.H_MIRROR_SEQ]))
            qengine.check_snapshot(snap)
        except (KeyError, ValueError) as exc:
            log.error("snapshot from %s refused: %s", m, exc)
            self.db.audit(node_id=self.cfg.node_id, event="snapshot_rejected", run_id=self.run_id, sender=m,
                          receiver=self.cfg.node_id, detail={"reason": str(exc)})
            return None
        return snap, len(body)

    async def resync_mirror(self, run_id: str, r: int, m: str, *, reason: str, rejoin_round: int | None = None) -> bool:
        got = await self._fetch_snapshot(m, rejoin_round)
        if got is None:
            return False
        snap, size = got
        await asyncio.to_thread(self.engine.adopt_mirror, m, snap["theta_hat"], snap["seq"])
        self.db.audit(node_id=self.cfg.node_id, event="snapshot_resync", run_id=run_id, round_num=r, sender=m,
                      receiver=self.cfg.node_id, payload_bytes=size,
                      detail={"reason": reason, "seq": snap["seq"], "bytes": size,
                              "note": "full theta_hat snapshot (model state only, never raw data)",
                              "engine": self.engine.label})
        log.warning("round %d: resynced mirror of %s from a full snapshot (%d bytes): %s", r, m, size, reason)
        return True

    async def rejoin(self, attempts: int = 20, delay_s: float = 1.0) -> str:
        """After a container restart: reload the checkpoint and rejoin the run the neighbours are still in."""
        if self.active:
            return "busy"
        try:
            restored = self.engine.restore(self.checkpoint_path)  # synchronously: no /round/start can interleave
        except Exception as exc:  # noqa: BLE001 - e.g. a checkpoint from a differently sized model
            log.warning("ignoring unreadable checkpoint %s: %s", self.checkpoint_path, exc)
            self.engine.reset()
            self.db.audit(node_id=self.cfg.node_id, event="checkpoint_not_resumed",
                          detail={"reason": f"unreadable checkpoint: {exc}", "engine": self.engine.label})
            return "unreadable-checkpoint"
        if not restored:
            return "no-checkpoint"
        st = self.engine.state
        run_id, ckpt_round = st.run_id, st.round_no
        added, _ = self.engine.relink(self.pos)  # the chain may have changed while I was down
        peers: dict[str, dict] = {}
        for _ in range(attempts):
            for n in self.neighbours:
                try:
                    s = (await self.client.get(f"{n.url}/status")).json()
                except (httpx.HTTPError, ValueError):
                    continue
                if s.get("run_id") == run_id and s.get("run_state") in ACTIVE:
                    peers[n.id] = s
            if peers or self.active:
                break
            await asyncio.sleep(delay_s)
        if self.active:
            return "busy"  # a new run started meanwhile
        if not peers:
            self.engine.reset()
            self.db.audit(node_id=self.cfg.node_id, event="checkpoint_not_resumed", run_id=run_id,
                          round_num=ckpt_round, detail={"reason": "no neighbour is still in this run",
                                                        "engine": self.engine.label})
            return "run-over"
        rejoin_round = max(int(s.get("current_round") or 0) for s in peers.values()) + 1
        total = max(int(s.get("total_rounds") or 0) for s in peers.values())
        self.run_id, self.total_rounds, self.current_round = run_id, total, rejoin_round - 1
        self.history = []
        self._reset_wait()
        self._reset_run_state(start_round=rejoin_round)
        self.epoch_start_round = rejoin_round
        self._needs_link = set(added)
        for s in peers.values():
            if s.get("stop_at"):
                self._offer_stop(int(s["stop_at"]))
        self.state = "running"
        self._resume.set()
        snaps, total_bytes = {}, 0
        for m in peers:
            got = await self._fetch_snapshot(m, rejoin_round)
            if got is not None:
                snaps[m], size = got
                total_bytes += size
                self.db.audit(node_id=self.cfg.node_id, event="snapshot_resync", run_id=run_id,
                              round_num=rejoin_round, sender=m, receiver=self.cfg.node_id, payload_bytes=size,
                              detail={"reason": "rejoin after restart", "seq": snaps[m]["seq"], "bytes": size,
                                      "note": "full theta_hat snapshot (model state only, never raw data)",
                                      "engine": self.engine.label})
        await asyncio.to_thread(self.engine.adopt_rejoin, snaps)
        self.db.audit(node_id=self.cfg.node_id, event="rejoined_from_checkpoint", run_id=run_id,
                      round_num=rejoin_round,
                      detail={"checkpoint_round": ckpt_round, "rejoin_round": rejoin_round,
                              "resynced_from": sorted(snaps), "resync_bytes": total_bytes,
                              "engine": self.engine.label})
        self.db.heartbeat(self.cfg.node_id, run_id, self.state, self.current_round)
        log.warning("rejoined run %s at round %d from the round-%d checkpoint (resync %d bytes from %s)", run_id,
                    rejoin_round, ckpt_round, total_bytes, sorted(snaps))
        self.launch()
        return "rejoined"
