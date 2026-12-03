# One Day a Quantum Computer Will Break Every Steem Key. Here's How We Move Everyone to Safety First.

*The math is settled, every Steem public key is already exposed, and the migration has to be finished before the Tech arrives. This report lays out exactly what breaks, how every account and witness moves across, what it costs node operators, and what can't be saved — read straight from the Steem source, with a working proof-of-concept of the attack.*

---

> **Why this post is an abstract.** The full report is ~80 KB of text. A Steem post is a `comment` operation inside a transaction, and **a transaction has to fit inside one block** — and mainnet's `maximum_block_size` is **65,536 bytes** today (frontends cap the body at ~65,280). An 80 KB body makes a transaction no witness can include in a 64 KiB block, so the chain itself rejects it; the web editor and `cli_wallet` hit the exact same wall. (That is a live demonstration of the very block-size limit the report argues must be raised — see §4.3.) So this post carries the **Summary**, and the complete report is linked at the bottom.

---

## Summary

**Verdict: feasible, with no forced cutover.**
- Every existing account can move to PQ (post-quantum) keys using operations that already exist.
- Accounts that never move keep working exactly as they do today.
- The work is mostly in one place: replacing *public-key recovery*, which ML-DSA cannot do, with explicit key checking.
- The costs are bigger transactions, faster block-log growth, a witness vote to raise the block size, and retuning resource credits (RC). They are manageable at Steem's current traffic.

**Recommended approach: "commitment keys", in five points.**
1. A PQ key is stored on chain as a **33-byte commitment**: one tag byte plus `sha256(ML-DSA public key)`. That is the same size and type as today's `public_key_type`. Authorities, operations, chain state and account lookups keep their format, and classical and PQ keys can be mixed in one authority.
2. A PQ signature travels in a new **transaction extension** as (public key, signature). The node verifies it, turns it into the commitment, and hands it to the unchanged authority-checking code.
3. A user migrates by sending an ordinary `account_update` / `account_update2`, signed with their current key, that puts PQ commitments into owner/active/posting/memo. Password users derive the PQ keys from **the same master password**, so there is nothing new to back up.
4. Witnesses register a full PQ public key once. Their blocks then carry a PQ signature in a block-header extension.
5. **No sunset of classical keys.** An optional "Q-day contingency" hardfork is designed and kept ready, but activating it is a community decision.

**What changes for whom:**

| Aspect | Today | After the PQ hardfork | Who is affected |
|---|---|---|---|
| Public key on chain | 33-byte compressed secp256k1 point, shown as `STM…` | Same 33-byte slot holds either a classical key or a PQ commitment, shown as e.g. `STQ…` | Wallets, explorers, SDKs (new string prefix) |
| Signature | 65-byte compact ECDSA; the key is recovered from it | Classical as before, **or** 1,312-byte public key + 2,420-byte signature in a tx extension | Everyone who signs or parses transactions |
| Average transaction size | 423 B (measured, 24 h) | ≈4,191 B if everyone is PQ (×9.9); a vote goes from 157 B to ≈3,831 B (×24) | Nodes, RC, APIs |
| Block header | ≈127 B | ≈2,551 B for PQ witnesses | Nodes, P2P, light clients |
| Block id / tx id / merkle root | sha224 / sha256 / sha256 tree, all truncated to 160 bits | **Same formulas and formats.** PQ signatures are excluded from the tx id and from the signed digest | Nothing breaks |
| Max block size | 65,536 B, voted by witnesses | Needs to be ≥256 KiB (witness vote, no code change) | Witnesses |
| Block-log growth | ≈27 MB/day | ≈308 MB/day if everyone is PQ (≈112 GB/year) | Node operators (disk) |
| Chain state (RAM) | — | No growth for keys. A few KB for witness PQ keys | — |
| Memo encryption | ECDH + AES, wallet only | ML-KEM-768 + AES. Maximum encrypted memo length drops from ≈1,400 to ≈315 characters unless the memo limit is raised | Wallets |
| P2P handshake | ECDH + ECDSA node identity | ML-KEM + ML-DSA (outside consensus, separate rollout) | Node software |
| Password → key | `sha256(account‖role‖password)` | Plus HKDF(password, account, role) → 32-byte ML-DSA seed | Wallets |
| Accounts that never migrate | — | Keep working unchanged. **Exposed once a quantum attacker exists** | Dormant and unaware users |

**Biggest risks:**
- Accounts that have not migrated when a quantum computer appears cannot be protected by cryptography.
- Encrypted memos already on chain will become readable.
- Wallets, Keychain and exchanges must be upgraded.
- The witness vote on block size and the RC retune must be coordinated with the hardfork.

**The threat is demonstrated, not just asserted.** A working prototype runs Shor's algorithm on a quantum simulator against a *toy-scale* elliptic curve: starting from the public key alone, it recovers the private key, forges a transaction signature, and the signature verifies against the victim's public key — a complete account takeover. The toy curve is tiny (group order 7, 9 qubits) because secp256k1 (order ≈2²⁵⁶) would need thousands of fault-tolerant logical qubits that do not exist today — which is exactly why real keys are safe *now* and the migration must finish *before* that hardware arrives.

---

## Read the full report

The complete study — every aspect of the migration, sizing anchored on a 24-hour live-chain measurement, a review of BitShares' post-quantum PR #2869 as prior art, the full attack demonstration, a file-by-file inventory of elliptic-curve use, the roadmap, and what cannot be covered — is here:

**→ [docs/pq-migration/PQ-MIGRATION.md](https://github.com/blazeapps007/steem/blob/PostQuantum/docs/pq-migration/PQ-MIGRATION.md)**

*A research document. Code was read, not changed; no Steem source file was modified.*
