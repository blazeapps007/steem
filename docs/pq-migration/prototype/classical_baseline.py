"""
classical_baseline.py -- why classical Steem is safe TODAY but not forever.

Solves the same toy elliptic-curve discrete log with a purely classical
algorithm (baby-step giant-step), which runs in ~sqrt(r) steps. On the toy
curve that is a handful of steps. The point is the *scaling*:

    classical best case : ~sqrt(r) steps  (Pollard rho / BSGS)
    quantum (Shor)      : ~polynomial in log(r)

For secp256k1 (r ~ 2^256):
    sqrt(r) ~ 2^128  -> infeasible for any classical machine, ever.
    Shor    ~ (256)^3-ish gates -> feasible for a large quantum computer.

So the public exposure of every Steem key is harmless against classical
attackers but fatal against a future quantum one. That gap is the entire reason
for the migration (PQ-MIGRATION.md sec 2).
"""

import math

import toy_ecdsa as ec


def bsgs(c: ec.Curve, Q: ec.Point) -> tuple:
    """Baby-step giant-step: find d with d*G == Q. Returns (d, steps)."""
    m = int(math.isqrt(c.r)) + 1
    # baby steps: j*G for j in 0..m-1
    table = {}
    P = None
    for j in range(m):
        table[P] = j
        P = ec.point_add(c, P, c.G)
    # giant steps: Q - i*(m*G)
    mG = ec.scalar_mul(c, m, c.G)
    neg_mG = ec.point_neg(c, mG)
    gamma = Q
    steps = m
    for i in range(m):
        if gamma in table:
            return (i * m + table[gamma]) % c.r, steps + i
        gamma = ec.point_add(c, gamma, neg_mG)
    raise RuntimeError("BSGS failed (should not happen for valid Q)")


def main():
    curve = ec.find_curve(max_order=7)
    d_secret = (curve.r // 2) or 1
    _, Q = ec.keygen(curve, d_secret)
    d_found, steps = bsgs(curve, Q)
    print(f"[classical] toy curve order r = {curve.r}")
    print(f"[classical] BSGS recovered d = {d_found} (secret was {d_secret}) "
          f"in ~{steps} steps")
    print(f"[classical] classical cost ~ sqrt(r) = ~{math.isqrt(curve.r)} steps here")
    print(f"[classical] at secp256k1 scale: sqrt(2^256) = 2^128 steps "
          f"-> infeasible classically, which is why Steem is safe TODAY.")
    print(f"[classical] Shor changes that: see attack_demo.py / shor_ecdlp.py.")


if __name__ == "__main__":
    main()
