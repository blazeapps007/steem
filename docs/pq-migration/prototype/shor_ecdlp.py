"""
shor_ecdlp.py -- Shor's algorithm for the elliptic-curve discrete log problem,
run on a quantum-circuit simulator (Qiskit + Aer).

Goal: given ONLY the public key Q = d*G on a toy curve, recover the secret
scalar d. This is the exact capability that breaks every ECDSA key on Steem
once a large fault-tolerant quantum computer exists -- see PQ-MIGRATION.md sec 2.

How it works (period finding on a two-dimensional function):

    f(a, b) = index( a*G + b*Q )   where Q = d*G,  so  a*G + b*Q = (a + b*d)*G
            = (a + b*d) mod r

The function f depends only on (a + b*d) mod r. Putting a, b into uniform
superposition over Z_r, computing f into a third register, and applying the
quantum Fourier transform mod r to the a and b registers produces measurement
outcomes (y1, y2) that satisfy

    y2 == d * y1   (mod r)      (derivation in the comments below)

so a single good shot (y1 != 0) yields  d = y2 * y1^{-1} mod r.  Because r is a
small prime, every nonzero y1 is invertible and the recovery is exact -- no
continued fractions needed.

REGISTER SIZES. We use n = ceil(log2 r) qubits per register and work in a basis
of exactly r states (0..r-1); the QFT is the true r-point DFT embedded in the
2^n space (block-diagonal with identity on the unused states, which are never
populated). Qubit budget = 3 * n  (a, b, output). For r = 7 that is 9 qubits --
trivially simulable. For Steem's secp256k1 (r ~ 2^256) the same circuit would
need thousands of logical qubits, which is why no simulator and no existing
machine can run it. The scale is the whole point.
"""

import math
import cmath
from typing import Dict, Tuple

import numpy as np
from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister
from qiskit.circuit.library import UnitaryGate
from qiskit_aer import AerSimulator

import toy_ecdsa as ec


def subgroup_index(c: ec.Curve) -> Dict[ec.Point, int]:
    """Map each element of <G> to its discrete log index 0..r-1 (identity = 0).

    NOTE: building this table classically is cheap here only because r is tiny.
    The quantum circuit does NOT use these indices to cheat -- the oracle below
    is a function of the *public* points G and Q only. The table is just how we
    encode a group element into |0..r-1> inside the output register.
    """
    table: Dict[ec.Point, int] = {}
    P: ec.Point = None
    for i in range(c.r):
        table[P] = i
        P = ec.point_add(c, P, c.G)
    return table


def _dft_r_embedded(r: int, n: int) -> np.ndarray:
    """r-point DFT in the top-left block of a 2^n x 2^n unitary; identity else."""
    N = 1 << n
    M = np.eye(N, dtype=complex)
    w = cmath.exp(2j * math.pi / r)
    block = np.zeros((r, r), dtype=complex)
    for j in range(r):
        for k in range(r):
            block[j, k] = w ** (j * k) / math.sqrt(r)
    M[:r, :r] = block
    return M


def _oracle_matrix(c: ec.Curve, n: int, index: Dict[ec.Point, int]) -> np.ndarray:
    """
    Permutation unitary on 3n qubits implementing
        |a> |b> |out>  ->  |a> |b> |out XOR f(a,b)>
    with qubit layout (Qiskit little-endian):
        bits 0..n-1   = a
        bits n..2n-1  = b
        bits 2n..3n-1 = out
    so the integer basis index is  I = a + (b << n) + (out << 2n).

    For a or b >= r the oracle acts as identity (those states are never used).
    """
    N = 1 << n
    dim = 1 << (3 * n)
    P = np.zeros((dim, dim), dtype=complex)
    for out in range(N):
        for b in range(N):
            for a in range(N):
                src = a + (b << n) + (out << (2 * n))
                if a < c.r and b < c.r:
                    pt = ec.point_add(c,
                                      ec.scalar_mul(c, a, c.G),
                                      ec.scalar_mul(c, b, c.Q_pub))
                    f = index[pt]
                    out2 = out ^ f
                else:
                    out2 = out
                dst = a + (b << n) + (out2 << (2 * n))
                P[dst, src] = 1.0
    return P


def _uniform_state(r: int, n: int) -> np.ndarray:
    v = np.zeros(1 << n, dtype=complex)
    v[:r] = 1.0 / math.sqrt(r)
    return v


def recover_private_key(c: ec.Curve, Q_pub: ec.Point, shots: int = 256,
                        verbose: bool = True) -> Tuple[int, dict]:
    """
    Run the Shor ECDLP circuit and return (recovered_d, info).

    Only c (public curve params + generator) and Q_pub (the public key) are
    used. The private scalar is never referenced.
    """
    # stash the public key so the oracle builder can see it
    object.__setattr__(c, "Q_pub", Q_pub)  # Curve is frozen; attach transiently

    r = c.r
    n = max(1, math.ceil(math.log2(r)))
    index = subgroup_index(c)

    qa = QuantumRegister(n, "a")
    qb = QuantumRegister(n, "b")
    qo = QuantumRegister(n, "out")
    ca = ClassicalRegister(n, "ya")
    cb = ClassicalRegister(n, "yb")
    qc = QuantumCircuit(qa, qb, qo, ca, cb)

    # 1) uniform superposition over Z_r in the a and b registers
    uni = _uniform_state(r, n)
    qc.initialize(uni, qa[:])
    qc.initialize(uni, qb[:])

    # 2) oracle: |a>|b>|0> -> |a>|b>|f(a,b)>
    oracle = UnitaryGate(_oracle_matrix(c, n, index), label="U_f")
    qc.append(oracle, qa[:] + qb[:] + qo[:])

    # 3) QFT mod r on the a and b registers (output register left entangled)
    qft = UnitaryGate(_dft_r_embedded(r, n), label="QFT_r")
    qc.append(qft, qa[:])
    qc.append(qft, qb[:])

    # 4) measure a -> ya, b -> yb
    qc.measure(qa, ca)
    qc.measure(qb, cb)

    sim = AerSimulator()
    result = sim.run(qc, shots=shots).result()
    counts = result.get_counts()

    # Decode. Qiskit prints classical registers space-separated, most
    # significant register first: "<yb> <ya>", each bitstring MSB-first.
    tally: Dict[Tuple[int, int], int] = {}
    for key, cnt in counts.items():
        parts = key.split()
        yb_bits, ya_bits = parts[0], parts[1]
        y1 = int(ya_bits, 2)   # register a
        y2 = int(yb_bits, 2)   # register b
        tally[(y1, y2)] = tally.get((y1, y2), 0) + cnt

    # Recover d from each good shot: y2 == d*y1 (mod r)  =>  d = y2 * y1^{-1}.
    votes: Dict[int, int] = {}
    for (y1, y2), cnt in tally.items():
        if y1 == 0:
            continue  # carries no information about d
        d_cand = (y2 * pow(y1, -1, r)) % r
        if ec.scalar_mul(c, d_cand, c.G) == Q_pub:  # confirm against public key
            votes[d_cand] = votes.get(d_cand, 0) + cnt

    info = {
        "qubits": 3 * n,
        "n_per_register": n,
        "field_p": c.p,
        "subgroup_order_r": r,
        "distinct_outcomes": len(tally),
        "measurement_tally": tally,
        "votes": votes,
        "shots": shots,
    }

    if not votes:
        raise RuntimeError("no shot yielded a consistent key; increase shots")
    recovered = max(votes, key=votes.get)
    if verbose:
        print(f"    circuit qubits : {3*n}  ({n} per register x 3)")
        print(f"    distinct (y1,y2) peaks : {len(tally)}")
        print(f"    key votes (d -> shots) : {dict(sorted(votes.items()))}")
    return recovered, info
