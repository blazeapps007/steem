"""
toy_ecdsa.py -- a deliberately tiny elliptic-curve + ECDSA implementation.

This mirrors, in miniature, exactly what Steem does with secp256k1:

    * a public key is a curve point  Q = d * G   (d = the private scalar)
    * only Q is ever published (on Steem, inside on-chain account authorities)
    * signatures are ECDSA over a hash of the message

The ONLY difference from Steem is scale. Steem's curve (secp256k1) has a
~256-bit group order, which is why recovering d from Q is infeasible for any
computer that exists today, classical or quantum. Here we use a curve with a
single-digit group order so that a *real* Shor attack fits inside a quantum
simulator. The algorithm is identical; only the number of qubits changes.

See docs/pq-migration/PQ-MIGRATION.md sections 2 and 3.2-3.3 for the real-chain
counterparts of everything below.
"""

import hashlib
from dataclasses import dataclass
from typing import Optional, Tuple

# A curve point: None means the point at infinity (the group identity, O).
Point = Optional[Tuple[int, int]]


@dataclass(frozen=True)
class Curve:
    """Short Weierstrass curve  y^2 = x^3 + a*x + b  over F_p."""
    p: int          # prime field modulus
    a: int
    b: int
    G: Point        # generator (base point)
    r: int          # prime order of G (the subgroup we sign in)


def is_on_curve(c: Curve, P: Point) -> bool:
    if P is None:
        return True
    x, y = P
    return (y * y - (x * x * x + c.a * x + c.b)) % c.p == 0


def point_neg(c: Curve, P: Point) -> Point:
    if P is None:
        return None
    x, y = P
    return (x, (-y) % c.p)


def point_add(c: Curve, P: Point, Q: Point) -> Point:
    """Standard affine EC addition over F_p."""
    if P is None:
        return Q
    if Q is None:
        return P
    x1, y1 = P
    x2, y2 = Q
    if x1 == x2 and (y1 + y2) % c.p == 0:
        return None  # P + (-P) = O
    if P == Q:
        # doubling: slope = (3 x1^2 + a) / (2 y1)
        num = (3 * x1 * x1 + c.a) % c.p
        den = (2 * y1) % c.p
    else:
        num = (y2 - y1) % c.p
        den = (x2 - x1) % c.p
    lam = (num * pow(den, -1, c.p)) % c.p
    x3 = (lam * lam - x1 - x2) % c.p
    y3 = (lam * (x1 - x3) - y1) % c.p
    return (x3, y3)


def scalar_mul(c: Curve, k: int, P: Point) -> Point:
    """Compute k*P by double-and-add. k is reduced mod r."""
    k = k % c.r
    result: Point = None
    addend = P
    while k:
        if k & 1:
            result = point_add(c, result, addend)
        addend = point_add(c, addend, addend)
        k >>= 1
    return result


def _enumerate_points(p: int, a: int, b: int):
    """All affine points on y^2 = x^3 + a x + b over F_p, plus O."""
    pts = [None]
    # quadratic residue table
    squares = {}
    for y in range(p):
        squares.setdefault((y * y) % p, []).append(y)
    for x in range(p):
        rhs = (x * x * x + a * x + b) % p
        for y in squares.get(rhs, []):
            pts.append((x, y))
    return pts


def find_curve(max_order: int = 7) -> Curve:
    """
    Search tiny curves for one that has a base point G of *prime* order r with
    r <= max_order. Small prime r keeps the qubit count low AND makes the
    discrete-log recovery exact (every nonzero residue is invertible mod r).

    We prefer the largest qualifying r (a bigger key space is a better demo)
    that still fits the simulator budget.
    """
    def is_prime(n: int) -> bool:
        return n > 1 and all(n % i for i in range(2, int(n ** 0.5) + 1))

    best: Optional[Curve] = None
    for p in range(5, 40):
        if not is_prime(p):
            continue
        for a in range(p):
            for b in range(p):
                # non-singular curve: 4a^3 + 27b^2 != 0 (mod p)
                if (4 * a * a * a + 27 * b * b) % p == 0:
                    continue
                pts = _enumerate_points(p, a, b)
                order = len(pts)
                tmp = Curve(p, a, b, None, order)
                for P in pts:
                    if P is None:
                        continue
                    # order of P = smallest m>0 with m*P = O
                    m, cur = 1, P
                    while cur is not None:
                        cur = point_add(tmp, cur, P)
                        m += 1
                        if m > order:
                            break
                    if is_prime(m) and 3 <= m <= max_order:
                        cand = Curve(p, a, b, P, m)
                        if best is None or cand.r > best.r:
                            best = cand
        if best is not None:
            return best
    raise RuntimeError("no suitable toy curve found")


# ---- ECDSA over the toy curve (same shape as Steem's secp256k1 ECDSA) -------

def _hash_to_scalar(c: Curve, msg: bytes) -> int:
    z = int.from_bytes(hashlib.sha256(msg).digest(), "big")
    return z % c.r


def keygen(c: Curve, d: int) -> Tuple[int, Point]:
    """Private scalar d -> public key Q = d*G. Only Q gets published."""
    return d, scalar_mul(c, d, c.G)


def sign(c: Curve, d: int, msg: bytes, k: int) -> Tuple[int, int]:
    """Deterministic-for-the-demo ECDSA signing with explicit nonce k."""
    z = _hash_to_scalar(c, msg)
    R = scalar_mul(c, k, c.G)
    assert R is not None
    r_sig = R[0] % c.r
    if r_sig == 0:
        raise ValueError("bad nonce (r=0), pick another k")
    s = (pow(k, -1, c.r) * (z + r_sig * d)) % c.r
    if s == 0:
        raise ValueError("bad nonce (s=0), pick another k")
    return (r_sig, s)


def verify(c: Curve, Q: Point, msg: bytes, sig: Tuple[int, int]) -> bool:
    r_sig, s = sig
    if not (0 < r_sig < c.r and 0 < s < c.r):
        return False
    z = _hash_to_scalar(c, msg)
    w = pow(s, -1, c.r)
    u1 = (z * w) % c.r
    u2 = (r_sig * w) % c.r
    P = point_add(c, scalar_mul(c, u1, c.G), scalar_mul(c, u2, Q))
    if P is None:
        return False
    return (P[0] % c.r) == r_sig
