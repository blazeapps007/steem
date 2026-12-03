"""
attack_demo.py -- end-to-end, honest demonstration of the quantum threat to
Steem's signature scheme, on a toy-scale elliptic curve.

Storyline (mirrors a real account takeover, scaled down):
  1. A victim has an account whose authority is a public key Q = d*G.
     Only Q is public -- exactly as on Steem, where every account's public keys
     sit in plain view inside on-chain authorities (PQ-MIGRATION.md sec 2).
  2. An attacker with a quantum computer runs Shor's algorithm on Q and
     recovers the private scalar d. No other information is used.
  3. The attacker signs an arbitrary operation (here: "transfer everything to
     attacker") with the recovered key.
  4. The network verifies that forged signature against the victim's PUBLIC key
     and accepts it. Account compromised.

WHAT THIS PROVES: the attack is real and complete once the private key falls
out of the public key. WHAT IT DOES NOT CLAIM: that real Steem keys can be
broken today. They cannot -- see the scale note printed at the end.
"""

import random
import sys

import toy_ecdsa as ec
import shor_ecdlp


BANNER = "=" * 70


def main(seed: int = None) -> bool:
    if seed is None:
        seed = random.randrange(1 << 30)
    rng = random.Random(seed)

    print(BANNER)
    print(" QUANTUM ATTACK ON AN ECDSA ACCOUNT  (toy-scale, honest demo)")
    print(BANNER)

    # --- set up the toy chain's curve -------------------------------------
    curve = ec.find_curve(max_order=7)
    print(f"\n[curve] y^2 = x^3 + {curve.a}x + {curve.b}  (mod {curve.p})")
    print(f"[curve] base point G = {curve.G},  prime order r = {curve.r}")
    print(f"[curve] private-key space: d in 1..{curve.r - 1} "
          f"(Steem's secp256k1: d in 1..~2^256)")

    # --- victim account ----------------------------------------------------
    d_secret = rng.randrange(1, curve.r)
    _, Q_pub = ec.keygen(curve, d_secret)
    print(f"\n[victim] generated keypair; PUBLISHES only public key Q = {Q_pub}")
    print(f"[victim] (the private scalar d is secret and NOT given to the attack)")

    # prove the victim can sign normally
    k = rng.randrange(1, curve.r)
    try:
        legit_sig = ec.sign(curve, d_secret, b"victim: normal activity", k)
        assert ec.verify(curve, Q_pub, b"victim: normal activity", legit_sig)
        print(f"[victim] a legitimate signature verifies: OK")
    except ValueError:
        pass  # rare bad nonce on tiny curve; not essential to the demo

    # --- attacker runs Shor on the PUBLIC key only -------------------------
    print(f"\n[attack] running Shor's discrete-log circuit on Q "
          f"(quantum simulator)...")
    recovered_d, info = shor_ecdlp.recover_private_key(curve, Q_pub, shots=256)
    print(f"[attack] Shor recovered d = {recovered_d}")
    print(f"[attack] actual secret   d = {d_secret}  "
          f"({'MATCH' if recovered_d == d_secret else 'MISMATCH'})")

    if recovered_d != d_secret:
        print("\n[FAIL] recovery did not match the secret.")
        return False

    # --- attacker forges a signature with the stolen key -------------------
    forged_op = b"transfer 1000000 STEEM from victim to attacker"
    # try a few nonces in case of a degenerate r=0/s=0 on the tiny curve
    forged_sig = None
    for kk in range(1, curve.r):
        try:
            forged_sig = ec.sign(curve, recovered_d, forged_op, kk)
            break
        except ValueError:
            continue
    accepted = forged_sig is not None and ec.verify(curve, Q_pub, forged_op,
                                                    forged_sig)
    print(f"\n[attack] forged op  : {forged_op.decode()}")
    print(f"[attack] forged sig : {forged_sig}")
    print(f"[attack] network verifies forged sig against victim's PUBLIC key: "
          f"{'ACCEPTED' if accepted else 'REJECTED'}")

    ok = recovered_d == d_secret and accepted
    print("\n" + BANNER)
    print(f" RESULT: account {'COMPROMISED' if ok else 'safe'} "
          f"(seed={seed}, qubits={info['qubits']})")
    print(BANNER)

    # --- the honest scale disclaimer --------------------------------------
    print(f"""
SCALE NOTE -- READ THIS:
  This broke a curve of order r = {curve.r} using {info['qubits']} qubits.
  Steem uses secp256k1, whose group order is about 2^256. The SAME circuit on
  secp256k1 would need on the order of a few thousand fault-tolerant logical
  qubits and billions of gates -- hardware that does not exist in 2026 and is
  not simulable on any classical machine. No model, GPU, or cloud can recover a
  real Steem private key from its public key today.

  What this demo shows is only that the attack is COMPLETE and CORRECT in
  principle: public key -> private key -> forged signature -> accepted. The
  migration in PQ-MIGRATION.md exists to move accounts to ML-DSA-44 keys BEFORE
  such hardware arrives, because every Steem public key is already exposed.
""")
    return ok


if __name__ == "__main__":
    arg_seed = int(sys.argv[1]) if len(sys.argv) > 1 else None
    success = main(arg_seed)
    sys.exit(0 if success else 1)
