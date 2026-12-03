# Toy-curve quantum attack demo

A small, self-contained prototype that **honestly demonstrates the quantum
threat** behind the Steem post-quantum migration study
([`../PQ-MIGRATION.md`](../PQ-MIGRATION.md)).

It runs a *real* Shor's-algorithm attack — on a *toy-scale* elliptic curve — that
takes a public key, recovers the matching private key, forges a signature, and
gets it accepted. That is the exact capability that will one day break every
ECDSA key on Steem, because every Steem public key is already published on-chain
inside account authorities (see report §2).

## What this proves — and what it does NOT

**Proves (on a toy curve):** the attack is complete and correct in principle —
`public key → private key → forged signature → account takeover`, using only
public information.

**Does NOT claim:** that real Steem keys can be broken today. **They cannot.**
This demo attacks a curve whose group order is `r = 7` (a 3-bit key space) using
**9 qubits**. Steem's secp256k1 has a group order of about `2^256`. The same
circuit against secp256k1 would need on the order of a few **thousand
fault-tolerant logical qubits** and billions of gates — hardware that does not
exist in 2026 and cannot be simulated on any classical machine. No ML model,
GPU, or cloud recovers a real secp256k1 private key from its public key. The
scale gap *is* the point: it is the window the migration must act within.

## Why a toy curve (the qubit budget)

The circuit uses `3 × ceil(log2 r)` qubits (three registers: `a`, `b`, output).

| group order `r` | qubits | simulable? |
|---|---|---|
| 7 (this demo) | 9 | yes, instantly |
| ~2^20 | ~60 | no (beyond statevector sim) |
| 2^256 (secp256k1) | thousands | no — needs a real fault-tolerant QC |

So the curve is deliberately tiny. The **algorithm is identical** to the one
that threatens secp256k1; only the register width changes.

## Files

| File | Role |
|---|---|
| `toy_ecdsa.py` | Tiny EC + ECDSA over a small prime field. Mirrors Steem's secp256k1 usage: public key `Q = d·G`, only `Q` published, ECDSA sign/verify. Auto-selects a curve with a small prime-order base point. |
| `shor_ecdlp.py` | Shor's **discrete-log** circuit (Qiskit + Aer). Recovers `d` from `Q` by quantum period finding on `f(a,b) = a·G + b·Q`. Uses only public data. |
| `attack_demo.py` | End-to-end story: victim publishes `Q`; attacker runs Shor, recovers `d`, forges a transfer signature; network accepts it. Prints the scale disclaimer. |
| `classical_baseline.py` | Solves the same toy discrete log classically (baby-step giant-step) to show the `√r` classical cost — cheap at toy scale, `2^128` at secp256k1 scale (why Steem is safe *today*). |
| `Dockerfile` | `python:3.12-slim` + pinned Qiskit. Fully isolated from the Steem C++ build. |
| `RESULTS.txt` | Real captured output from a run. |

## How the quantum part works

For `Q = d·G`, the function

```
f(a, b) = index(a·G + b·Q) = (a + b·d) mod r
```

depends only on `(a + b·d) mod r`. With `a, b` in uniform superposition over
`Z_r` and `f` computed into a third register, applying the `r`-point QFT to the
`a` and `b` registers yields measurement outcomes `(y1, y2)` obeying

```
y2 ≡ d · y1   (mod r)
```

(derivation in `shor_ecdlp.py`). Because `r` is a small prime, any shot with
`y1 ≠ 0` gives `d = y2 · y1^{-1} mod r` exactly — no continued fractions. We
confirm each candidate against the public key (`d·G == Q`). In a sample run the
seven measured peaks were exactly `(0,0)` and `(y1, d·y1 mod 7)` for
`y1 = 1..6` — the clean period-finding signature.

## Run it

```sh
# from the repo root
docker build -t pq-attack-demo docs/pq-migration/prototype/

docker run --rm pq-attack-demo                        # full attack, random seed
docker run --rm pq-attack-demo attack_demo.py 42      # fixed seed (reproducible)
docker run --rm pq-attack-demo classical_baseline.py  # classical baseline
```

A full run finishes in ~2 seconds on a laptop (build cached).

## Scope / isolation

This directory is a **research prototype only**. It does not touch, import, or
modify the Steem C++ build, and nothing here is wired into CMake or CI. It exists
solely to make the report's §2 threat model concrete and checkable.
