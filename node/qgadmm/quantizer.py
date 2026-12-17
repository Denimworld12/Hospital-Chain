"""Stochastic quantizer and reconstruction for Q-GADMM (Elgabli et al., 2021).

A node never sends its weights. It sends the difference between its new weights
and the quantized snapshot its neighbours already hold, quantized to b bits per
coordinate:

    delta = theta_new - theta_hat_old
    R     = max_i |delta_i|                    (sent as float32, rounded up)
    Delta = 2R / (2^b - 1)                     (grid step; rungs -R + q*Delta)
    c_i   = (delta_i + R) / Delta
    q_i   = floor(c_i) + 1 with probability c_i - floor(c_i), else floor(c_i)

and both ends rebuild the same snapshot (Eq. 13):

    theta_hat_new = theta_hat_old + Delta*q - R*1

`reconstruct` is the only place that formula lives; the sender calls it on its
own theta_hat and the receiver on its mirror, with the same float64 inputs in the
same order, so the two results are bit-identical.

Wire body: 8-byte header (uint32 b, float32 R) + q packed at b bits/coordinate
(numpy packbits), i.e. ceil(b*d/8) + 8 bytes. R = 0 is the "no change" flag and
the body is the header alone. b = 32 is the full-precision GADMM path: no
quantization, the body is the header plus the raw float32 delta.

Per-block scales: with a block size B < d the vector is cut into ceil(d/B)
consecutive blocks of B coordinates (the last one may be shorter) and each block
k gets its own range R_k = max |delta_i| over the block, so one large layer no
longer flattens the grid of every other. The extended header sets the BLOCKED bit
in the b field, keeps R = max_k R_k (0 still means "no change"), then carries
uint32 B and the ceil(d/B) float32 ranges:

    8 + 4 + 4*ceil(d/B) + ceil(b*d/8) bytes

A block whose R_k is 0 sends rungs 0 and reconstructs to an unchanged block. With
no block size, or B >= d, the packet is the single-scale format above, byte for byte.

`decode` is also the receiver's gate against a buggy or hostile neighbour: given the
receiver's own bit width and range cap it refuses a packet of another width, a range
above the cap, and a full-precision delta that is not finite or not within its own R.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

import numpy as np

HEADER = struct.Struct("<If")  # b, R
HEADER_BYTES = HEADER.size  # 8
BLOCK = struct.Struct("<I")  # block size, after the header of a per-block packet
BLOCKED = 0x100  # set in the header's b field: per-block ranges follow
QUANTIZED_BITS = (1, 2, 3, 4, 5, 6, 7, 8)
FULL_PRECISION_BITS = 32  # the GADMM (b = infinity) code path: raw float32 delta


@dataclass(frozen=True)
class Packet:
    b: int
    R: float  # exactly representable as float32
    q: np.ndarray | None  # uint8 rungs (b <= 8), float32 delta (b = 32), None when R == 0
    block: int = 0  # per-block packets: the block size B (0: one range for the whole vector)
    Rs: np.ndarray | None = None  # per-block packets: float32-exact range of each block (max is R)

    @property
    def no_change(self) -> bool:
        return self.R == 0.0


def blocked(b: int, d: int, block_size: int | None) -> bool:
    """True when a packet of this shape uses per-block ranges (never on the full-precision path)."""
    return b != FULL_PRECISION_BITS and bool(block_size) and block_size < d


def payload_bytes(b: int, d: int, *, no_change: bool = False, block_size: int | None = None) -> int:
    """Bytes on the wire for one packet: ceil(b*d/8) + 8, plus 4 + 4*ceil(d/B) with per-block ranges
    (the 8-byte header alone when nothing changed)."""
    if no_change:
        return HEADER_BYTES
    extra = BLOCK.size + 4 * math.ceil(d / block_size) if blocked(b, d, block_size) else 0
    return math.ceil(b * d / 8) + HEADER_BYTES + extra


def _range_f32(delta: np.ndarray) -> float:
    """R = ||delta||_inf as a float32 that is >= the true max, so every coordinate is on the grid."""
    r = float(np.max(np.abs(delta))) if delta.size else 0.0
    r32 = np.float32(r)
    if float(r32) < r:
        r32 = np.nextafter(r32, np.float32(np.inf))
    return float(r32)


def step(b: int, R):
    return 2.0 * R / (2**b - 1)


def _block_ranges_f32(delta: np.ndarray, block_size: int) -> np.ndarray:
    """Each block's max |delta_i|, as float32 values that are >= the true maxima."""
    n = math.ceil(delta.size / block_size)
    padded = np.zeros(n * block_size)
    padded[:delta.size] = np.abs(delta)
    r = padded.reshape(n, block_size).max(axis=1)
    r32 = r.astype(np.float32)
    low = r32.astype(np.float64) < r
    r32[low] = np.nextafter(r32[low], np.float32(np.inf))
    return r32


def _per_coordinate(Rs: np.ndarray, block_size: int, d: int) -> np.ndarray:
    return np.repeat(Rs.astype(np.float64), block_size)[:d]


def quantize(theta_new: np.ndarray, theta_hat_old: np.ndarray, b: int, rng: np.random.Generator,
             block_size: int | None = None) -> Packet:
    """`block_size`: one range per block of that many coordinates (None, or >= d: one range for all)."""
    delta = np.asarray(theta_new, dtype=np.float64) - np.asarray(theta_hat_old, dtype=np.float64)
    if b == FULL_PRECISION_BITS:
        d32 = delta.astype(np.float32)
        return Packet(b=b, R=_range_f32(delta), q=d32) if np.any(d32) else Packet(b=b, R=0.0, q=None)
    if b not in QUANTIZED_BITS:
        raise ValueError(f"bits must be one of {QUANTIZED_BITS} (or {FULL_PRECISION_BITS} for full precision), got {b}")
    R = _range_f32(delta)
    if R == 0.0:
        return Packet(b=b, R=0.0, q=None)
    levels = 2**b - 1
    if blocked(b, delta.size, block_size):
        Rs = _block_ranges_f32(delta, block_size)
        Rk = _per_coordinate(Rs, block_size, delta.size)
        dk = step(b, Rk)
        c = np.divide(delta + Rk, dk, out=np.zeros_like(delta), where=dk > 0)  # an all-zero block: rung 0
    else:
        Rs = None
        c = (delta + R) / step(b, R)
    lower = np.floor(c)
    up = rng.random(delta.shape) < (c - lower)
    q = np.clip(lower + up, 0, levels).astype(np.uint8)
    if Rs is not None:
        return Packet(b=b, R=float(Rs.max()), q=q, block=int(block_size), Rs=Rs)
    return Packet(b=b, R=R, q=q)


def reconstruct(theta_hat_old: np.ndarray, pkt: Packet) -> np.ndarray:
    """Eq. 13: theta_hat_old + Delta*q - R (or + raw delta on the full-precision path)."""
    old = np.asarray(theta_hat_old, dtype=np.float64)
    if pkt.no_change:
        return old.copy()
    if pkt.b == FULL_PRECISION_BITS:
        return old + pkt.q.astype(np.float64)
    if pkt.block:
        Rk = _per_coordinate(pkt.Rs, pkt.block, old.size)
        return old + step(pkt.b, Rk) * pkt.q.astype(np.float64) - Rk
    return old + step(pkt.b, pkt.R) * pkt.q.astype(np.float64) - pkt.R


def encode(pkt: Packet) -> bytes:
    if pkt.block and not pkt.no_change:
        head = (HEADER.pack(pkt.b | BLOCKED, pkt.R) + BLOCK.pack(pkt.block)
                + np.ascontiguousarray(pkt.Rs, dtype="<f4").tobytes())
    else:
        head = HEADER.pack(pkt.b, pkt.R)
    if pkt.no_change:
        return head
    if pkt.b == FULL_PRECISION_BITS:
        return head + np.ascontiguousarray(pkt.q, dtype="<f4").tobytes()
    bits = ((pkt.q[:, None] >> np.arange(pkt.b, dtype=np.uint8)) & 1).astype(np.uint8)
    return head + np.packbits(bits.ravel(), bitorder="little").tobytes()


def decode(body: bytes, d: int, *, bits: int | None = None, max_range: float | None = None) -> Packet:
    """Parse and check one packet for a d-parameter model.

    `bits`: the receiver's own bit width; a packet of any other width is refused (every hospital of a
    network runs the same engine). `max_range`: the largest R accepted, the per-round update cap.
    """
    if len(body) < HEADER_BYTES:
        raise ValueError(f"packet too short ({len(body)} bytes)")
    b, R = HEADER.unpack_from(body)
    rest = body[HEADER_BYTES:]
    block, Rs = 0, None
    if b & BLOCKED and (b & ~BLOCKED) in QUANTIZED_BITS:
        b &= ~BLOCKED
        if len(rest) < BLOCK.size:
            raise ValueError("per-block packet too short for its block size")
        (block,) = BLOCK.unpack_from(rest)
        if not 1 <= block < d:
            raise ValueError(f"packet has invalid block size {block} for d={d}")
        n = math.ceil(d / block)
        Rs = np.frombuffer(rest[BLOCK.size:BLOCK.size + 4 * n], dtype="<f4").copy()
        if Rs.size != n or not (np.all(np.isfinite(Rs)) and np.all(Rs >= 0)) or float(Rs.max()) != R:
            raise ValueError("packet has invalid per-block ranges")
        rest = rest[BLOCK.size + 4 * n:]
    elif b != FULL_PRECISION_BITS and b not in QUANTIZED_BITS:
        raise ValueError(f"packet has unsupported bit width {b}")
    if bits is not None and b != bits:
        raise ValueError(f"packet has bit width {b}, this node runs b={bits}")
    if R == 0.0:
        if rest:
            raise ValueError("no-change packet must carry no payload")
        return Packet(b=b, R=0.0, q=None)
    if not (math.isfinite(R) and R > 0):
        raise ValueError(f"packet has invalid range R={R}")
    if max_range is not None and R > max_range:
        raise ValueError(f"packet range R={R:.6g} is above the per-round cap {max_range:.6g}")
    expected = math.ceil(b * d / 8) if block else payload_bytes(b, d) - HEADER_BYTES
    if len(rest) != expected:
        raise ValueError(f"packet body is {len(rest)} bytes, expected {expected} for b={b}, d={d}")
    if b == FULL_PRECISION_BITS:
        q = np.frombuffer(rest, dtype="<f4").copy()
        if not (np.all(np.isfinite(q)) and float(np.max(np.abs(q))) <= R):
            raise ValueError("full-precision packet has a non-finite delta or one outside its range R")
        return Packet(b=b, R=R, q=q)
    planes = np.unpackbits(np.frombuffer(rest, dtype=np.uint8), count=b * d, bitorder="little").reshape(d, b)
    q = (planes.astype(np.uint8) << np.arange(b, dtype=np.uint8)).sum(axis=1).astype(np.uint8)
    return Packet(b=b, R=R, q=q, block=block, Rs=Rs)
