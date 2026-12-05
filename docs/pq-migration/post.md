# ML-DSA-44 vs Falcon-512 vs ML-DSA-65: Which Post-Quantum Signature Should We Use?

*A companion to our full post-quantum migration report. I'm writing this as a Steem witness, proposing to fellow witnesses and the wider community which signature scheme we should move to. Short version: for signing our transactions today, **ML-DSA-44 is the one we should pick** — not because it is the smallest or the strongest, but because it is the only one of the three that is standardized, implemented in the libraries we already link, and safe to build in constant time. Here is the full reasoning, with the numbers measured against our own live chain traffic.*

---

## The three contenders

All three are lattice signature schemes picked by NIST's post-quantum competition. They do the same job — sign a transaction so a quantum computer can't forge it — but they trade size, speed, security margin and implementation safety very differently.

- **ML-DSA-44** (FIPS 204, formerly Dilithium-2) — the smallest ML-DSA parameter set. NIST security level 2.
- **Falcon-512** (FN-DSA, FIPS 206, formerly Falcon) — the smallest signatures of the three, but the hardest to implement safely. NIST security level 1.
- **ML-DSA-65** (FIPS 204, formerly Dilithium-3) — the conservative, higher-margin ML-DSA set. NIST security level 3.

"Which is better" has no single answer — it depends on whether we optimise for **bytes on our chain**, **security margin**, or **safe, available implementations**. For a live chain like ours all three matter, so let's weigh each.

---

## The one table that decides it

Sizes are from the FIPS standards [published]. The Steem-specific rows are computed in our full report against a 24-hour measurement of our own chain (average transaction 423 B, ~55,950 tx/day, 1.026 signatures/tx).

| | **Falcon-512** | **ML-DSA-44** ✅ | **ML-DSA-65** |
|---|---|---|---|
| NIST security level | 1 (≈ AES-128) | **2 (≈ SHA-256 collision)** | 3 (≈ AES-192) |
| Public key | 897 B | 1,312 B | 1,952 B |
| Signature | **666 B** | 2,420 B | 3,309 B |
| On the wire (key + sig) | **1,563 B** | 3,732 B | 5,261 B |
| Added per transaction (live avg) | **+1,544 B** | +3,769 B | +5,338 B |
| Average PQ transaction | **1,967 B** | 4,191 B | 5,761 B |
| Transactions per 256 KiB block | **~132** | ~61 | ~44 |
| Block-log growth, all-PQ | **133 MB/day (49 GB/yr)** | 308 MB/day (112 GB/yr) | 421 MB/day (154 GB/yr) |
| Verify time | **~15–40 µs** | ~20–60 µs | ~224 µs (measured) |
| Sign time | ~100–300 µs | ~50–200 µs | ~814 µs (measured) |
| **Standardized?** | ❌ FIPS 206 **draft, not final** | ✅ **FIPS 204 (final, Aug 2024)** | ✅ FIPS 204 (final, Aug 2024) |
| In OpenSSL 3.5 / AWS-LC? | ❌ No | ✅ **Yes** | ✅ Yes |
| Safe in constant time? | ❌ Hard (float side channels) | ✅ **Yes** | ✅ Yes |

On pure size Falcon wins by a mile. On the rows that decide whether we can **ship it safely in 2026**, ML-DSA-44 wins. Those bottom three rows are why this is not close.

---

## Dimension by dimension

### 1. Size — Falcon wins, and it's not subtle

Our chain pays for every byte forever. Every signature is written to the block log on every node we run, relayed to every peer, and (today) stored until the transaction expires. So signature size is the single most important property for us, and the full report shows **bandwidth — not CPU — is the binding constraint** on our post-quantum throughput.

Falcon-512 puts just **1,563 bytes** on the wire per signer, versus 3,732 for ML-DSA-44 and 5,261 for ML-DSA-65. That compounds into real differences for the nodes we operate:

- A 256 KiB block holds **~132 Falcon transactions** but only ~61 ML-DSA-44 or ~44 ML-DSA-65.
- All-Falcon block-log growth is **~49 GB/year**, less than half of ML-DSA-44's ~112 GB and under a third of ML-DSA-65's ~154 GB.

If size were the only axis, Falcon would be our obvious answer. It isn't.

### 2. Security margin — ML-DSA-65 is the most conservative

NIST categories rank the claimed strength:

- **Falcon-512 → level 1** (roughly AES-128 / 128-bit).
- **ML-DSA-44 → level 2** (roughly the collision resistance of SHA-256).
- **ML-DSA-65 → level 3** (roughly AES-192).

For our transaction keys, level 2 is already believed to resist both classical and quantum attack — it is not a weakness, it is a deliberate floor. Level 3 (ML-DSA-65) buys a hedge against *future* improvements in lattice cryptanalysis, which matters most for our rarely-used, high-value **owner** keys. Level 1 (Falcon-512) is the thinnest margin of the three; acceptable, but not where we'd want our most valuable authority.

### 3. Speed — a wash, and not our bottleneck anyway

All three verify in well under a millisecond. Falcon verifies fastest (~15–40 µs); ML-DSA-44 is close behind; ML-DSA-65 is slowest but still trivial (BitShares measured 224 µs). A full post-quantum block validates in well under 3% of our 3-second block slot in every case. **CPU is never our limiting factor** — so speed does not break the tie. (Falcon's *signing* is both slow and the source of its biggest problem — see below.)

### 4. Standardization and library support — ML-DSA wins decisively

This is where Falcon falls out of contention for anything we'd ship *near-term*:

- **ML-DSA (FIPS 204) was finalized in August 2024.** It ships natively in **OpenSSL 3.5+** (which we already link) and in AWS-LC, with FIPS-validated builds available.
- **Falcon (FN-DSA, FIPS 206) is still not final as of late 2026.** Reports even disagree on whether a public draft exists; NIST has flagged it as the slowest of the PQC standards and advises against production deployment until the final standard publishes. There are no FIPS-validated FN-DSA modules.

Building our consensus-critical code on an unratified standard with no validated libraries is a risk we should not take.

### 5. Implementation safety — Falcon's structural weakness

The reason FN-DSA is slow to standardize is the same reason it's dangerous for us to deploy: **Falcon signing relies on floating-point Gaussian sampling**, which is extremely hard to make constant-time. This is not theoretical:

- **"Falcon Down" (2021)** was the first side-channel attack, recovering the *entire private key* from roughly 10,000 measurements by targeting floating-point multiplications in Falcon's FFT.
- **Follow-up work (2024–2026)** shows that even the integer-emulated reference implementation can leak the key through tiny floating-point discrepancies, that the first "constant-time" sampler shipped with a distribution-biasing bug, and that leakage persists even in heavily compiler-optimized builds. Masking countermeasures remain "quite challenging" to apply.

ML-DSA, by contrast, uses only integer and rejection-sampling arithmetic that is straightforward to implement in constant time. For the software wallets our users run — and *especially* for the pure-JavaScript signers in browsers, which can't guarantee constant-time execution at all — this difference is decisive.

---

## What I'm proposing we do

**Use ML-DSA-44 for the common roles now. Reserve ML-DSA-65 for high-value owner keys. Keep Falcon-512 as a future option for one narrow job.**

1. **ML-DSA-44 — our default, for active/posting/memo and most transactions.** It is standardized, in OpenSSL today, safe to implement in constant time, and its level-2 margin is ample for transaction keys. Its only downside — larger signatures than Falcon — is manageable at our traffic once we vote the block size up to ≥256 KiB. That block-size vote is ours to make, and it's the one coordination step this whole plan depends on.

2. **ML-DSA-65 — opt-in for the owner role.** Owner keys are rarely used but protect everything, so the extra bytes almost never hit the wire while the level-3 margin is most valuable there. The commitment-key design (a 33-byte on-chain commitment regardless of algorithm) lets us switch this by a single algorithm tag, with no change to any chain structure.

3. **Falcon-512 — not now, but the best candidate *later* for our own witness block signatures.** We witnesses produce block signatures from a small, controlled set of servers (not browsers), where Falcon's tiny signature would save us ~50 MB/day of block-log and its signing side-channels are easier for us to contain. But only *after* FIPS 206 is finalized and vetted, constant-time libraries exist, and the sampler side-channel story is settled. Today it fails the standardization and safety tests, so we hold it in reserve.

The deciding principle: **for a live chain like ours, "smallest" loses to "standardized, available, and safe to implement."** Falcon is smallest; ML-DSA-44 is what we can ship. So let's ship ML-DSA-44.

I'd welcome other witnesses and devs to pressure-test these numbers against your own nodes and poke holes in the reasoning — the full report has everything you need to reproduce them.

---

## Read the full report

Full sizing (anchored on a 24-hour measurement of our chain), the commitment-key design, the migration path for every kind of user, the costs for those of us running nodes, a review of BitShares' post-quantum PR as prior art, and a working toy-scale attack demonstration:

**→ [docs/pq-migration/PQ-MIGRATION.md](https://github.com/blazeapps007/steem/blob/PostQuantum/docs/pq-migration/PQ-MIGRATION.md)**

---

### Sources

- Algorithm sizes and security levels: NIST FIPS 203/204/205 (final, Aug 2024); FIPS 206 (FN-DSA) draft.
- FN-DSA / FIPS 206 status: [NIST PQC Standardization (Wikipedia)](https://en.wikipedia.org/wiki/NIST_Post-Quantum_Cryptography_Standardization), [What Is FN-DSA (FALCON, FIPS 206)? — Encryption Consulting](https://www.encryptionconsulting.com/education-center/fn-dsa-fips-206/), [Falcon / FN-DSA — lattices.io](https://www.lattices.io/dev/falcon).
- Falcon side channels: ["Falcon Down" — NIST CSRC presentation](https://csrc.nist.gov/presentations/2022/falcon-down), [IACR ePrint 2021/772](https://eprint.iacr.org/2021/772), [IACR ePrint 2024/1709](https://eprint.iacr.org/2024/1709.pdf), [IACR ePrint 2026/2124](https://eprint.iacr.org/2026/2124).
- PQC library support survey: [A Survey of Post-Quantum Cryptography Support in Cryptographic Libraries (arXiv 2508.16078)](https://arxiv.org/pdf/2508.16078).
- Steem-specific costs: the full report (linked above), §4.2–§4.5 and §8.

*A research document. Code was read, not changed; no Steem source file was modified.*
