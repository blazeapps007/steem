# One Day a Quantum Computer Will Break Every Steem Key. Here's How We Move Everyone to Safety First.

*The math is settled, every Steem public key is already exposed, and the migration has to be finished before the Tech arrives. This report lays out exactly what breaks, how every account and witness moves across, what it costs node operators, and what can't be saved — read straight from the Steem source, with a working proof-of-concept of the attack.*

*A research report produced with Claude Fable 5.2, Anthropic's frontier AI model (released 2026-11-09).*

**Scope.** Every part of Steem that relies on elliptic-curve cryptography (secp256k1 ECDSA signatures and ECDH key agreement), and how it moves to post-quantum (PQ) algorithms: ML-DSA-44 signatures (FIPS 204) and ML-KEM-768 key agreement (FIPS 203).
**Codebase.** Upstream `steemit/steem` `main` at `b2f85678`. Mainnet runs HF23 (`STEEM_BLOCKCHAIN_VERSION` 0.23.1, `libraries/protocol/include/steem/protocol/config.hpp:47`).
**Date.** 2026-12-03. This is a research document. No code was changed.

How to read the numbers. Each one is labelled:
- **[measured]** taken from the live chain through public RPC on 2026-12-03
- **[computed]** derived from the serialization rules in this code
- **[published]** taken from algorithm specifications or public benchmarks, and not re-measured here
- **[estimate]** an assumption, stated where it is used

---

## 1. Summary

**Verdict: feasible, with no forced cutover.**
- Every existing account can move to PQ keys using operations that already exist.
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
| Average transaction size | 423 B [measured, 24 h] | ≈4,191 B if everyone is PQ (×9.9); a vote goes from 157 B to ≈3,831 B (×24) [computed] | Nodes, RC, APIs |
| Block header | ≈127 B | ≈2,551 B for PQ witnesses [computed] | Nodes, P2P, light clients |
| Block id / tx id / merkle root | sha224 / sha256 / sha256 tree, all truncated to 160 bits | **Same formulas and formats.** PQ signatures are excluded from the tx id and from the signed digest | Nothing breaks |
| Max block size | 65,536 B, voted by witnesses [measured] | Needs to be ≥256 KiB (witness vote, no code change) | Witnesses |
| Block-log growth | ≈27 MB/day [computed from measured traffic] | ≈308 MB/day if everyone is PQ (≈112 GB/year) [computed] | Node operators (disk) |
| Chain state (RAM) | — | No growth for keys. A few KB for witness PQ keys | — |
| Memo encryption | ECDH + AES, wallet only | ML-KEM-768 + AES. Maximum encrypted memo length drops from ≈1,400 to ≈315 characters unless the memo limit is raised | Wallets |
| P2P handshake | ECDH + ECDSA node identity | ML-KEM + ML-DSA (outside consensus, separate rollout) | Node software |
| Password → key | `sha256(account‖role‖password)` | Plus HKDF(password, account, role) → 32-byte ML-DSA seed | Wallets |
| Accounts that never migrate | — | Keep working unchanged. **Exposed once a quantum attacker exists** | Dormant and unaware users |

**Biggest risks:**
- Accounts that have not migrated when a quantum computer appears cannot be protected by cryptography (§6, §9).
- Encrypted memos already on chain will become readable (§9).
- Wallets, Keychain and exchanges must be upgraded (§7).
- The witness vote on block size and the RC retune must be coordinated with the hardfork (§4).

---

## 2. What quantum breaks, and what it doesn't

A large enough quantum computer running **Shor's algorithm** recovers a secp256k1 private key from its public key. **Grover's algorithm** roughly halves the security of hashes and symmetric ciphers.

| Primitive | Where Steem uses it | Quantum impact | Action |
|---|---|---|---|
| secp256k1 ECDSA | Every transaction and block signature, the P2P hello (`transaction.cpp:85-97`, `block.cpp:27-40`, `node.cpp:1938-1941`) | **Broken.** The private key can be derived from the public key | Replace with ML-DSA |
| secp256k1 ECDH | Wallet memos (`wallet.cpp:1829,2163,2167`), P2P session keys (`stcp_socket.cpp:51-69`) | **Broken.** Recorded traffic and memos can be decrypted | Replace with ML-KEM |
| SHA-256 | sig digest, merkle tree, tx digest, key commitments | 128-bit preimage security under Grover | Keep |
| SHA-224 (block id) | `block.cpp:17-25`: 128 hash bits + 32-bit block number | 64-bit second-preimage under Grover, but a forged block also needs a valid witness signature and must beat finality | Keep (see below) |
| RIPEMD-160 / 160-bit truncation | tx id (`transaction.cpp:42-48`), merkle root (`block.cpp:66`), key-string checksum (`types.cpp:31,49`) | 80-bit second-preimage under Grover | Keep. The key checksum only catches typos |
| AES-256 | Wallet file, memo payload, P2P stream | 128-bit under Grover | Keep |
| SHA-512 | Memo key derivation, wallet password | Fine | Keep |

**Why the hashes stay.** Block and transaction ids are references, not authenticators. A forger would need *both* a matching id *and* valid signatures from the right key, and blocks become final at the last irreversible block (LIB). Changing id formats would break every client, explorer and exchange. Block ids keep only 128 hash bits, which is the weakest margin. That is a classical-security question too (128-bit), and is listed as an open question rather than a migration requirement.

**Steem-specific fact: every public key is already public.** Owner, active, posting and memo keys sit in account state (`shared_authority.hpp:88-95`, `account_object.hpp:33`) and in the block log. Bitcoin hides keys behind address hashes until they are spent; Steem cannot. On the first day a quantum attacker exists, **every account that still relies on classical keys is exposed at the same time.** This is the strongest argument for migrating early.

**This threat is demonstrated, not just asserted.** A working prototype in `docs/pq-migration/prototype/` runs Shor's algorithm on a quantum simulator against a *toy-scale* elliptic curve: starting from the public key alone, it recovers the private key, forges a transaction signature, and the signature verifies against the victim's public key — a complete account takeover. The toy curve is tiny (group order 7, 9 qubits) because secp256k1 (order ≈2²⁵⁶) would need thousands of fault-tolerant logical qubits that do not exist today — which is exactly why real keys are safe *now* and the migration must finish *before* that hardware arrives. See **Appendix D** for the method and results.

---

## 3. What changes, aspect by aspect

### 3.1 Key types and string formats

**Today.**
- `public_key_type` wraps a fixed 33-byte array (`types.hpp:86-106`).
- In JSON it is `"STM" + base58(33 bytes + 4-byte RIPEMD-160 checksum)` (`types.cpp:19-32, 45-52`). The testnet uses `TST`.
- Binary serialization is the 33 raw bytes.
- No consensus code checks that the bytes are a valid curve point. `fc::ecc::public_key(public_key_data)` just stores them (`elliptic_secp256k1.cpp:150-153`).

**After.** The same 33-byte slot holds one of the following, chosen by the first byte:

| First byte | Meaning |
|---|---|
| `0x02` / `0x03` | Classical compressed secp256k1 key (unchanged) |
| `0x00…00` (all zero) | The existing "null key" sentinel (unchanged; used at `witness_schedule.cpp:150`, `steem_evaluator.cpp:547,613`) |
| `0x10` | **PQ commitment:** `0x10 ‖ sha256(ML-DSA-44 public key)` |
| `0x11`, `0x12` | Reserved: ML-DSA-65, SLH-DSA-SHA2-128s (algorithm agility for later) |
| `0x20` | ML-KEM-768 memo key commitment: `0x20 ‖ sha256(ML-KEM public key)` |

- **String form.** A distinct prefix (proposed `STQ`, and `TSQ` on testnet) with the same base58 + checksum scheme and roughly the same length. Old software checks for `STM` (`types.cpp:27`), so it will **cleanly reject** a PQ key string instead of misreading it. An `STM…`-style prefix that old parsers might accept is deliberately avoided.
- **Private material.** An ML-DSA-44 private key is fully determined by a 32-byte seed (FIPS 204 `KeyGen_internal`), which is the same size as today's secp256k1 secret. A PQ "WIF" is `base58check(new version byte ‖ algorithm ‖ seed)`, about 52 characters. The version byte must differ from 0x80 so it can never be confused with a classical WIF (`key_conversion.cpp:30-70`).

**Why a commitment and not the full key.** The full ML-DSA-44 key is 1,312 bytes. Storing it inline in every authority would grow shared-memory state by about 14–28 GB if all 3.7 M accounts migrated (§4.4). A commitment keeps every chain object and index exactly as it is.

### 3.2 Signatures and the transaction format

**Today.**
- `signed_transaction` = `transaction{ref_block_num, ref_block_prefix, expiration, operations, extensions}` + `signatures` (`transaction.hpp:121-122`).
- `signature_type` is a fixed 65-byte array with no length prefix (`types.hpp:79`).
- `transaction.extensions` is a `flat_set<static_variant<void_t>>`, unused today (`base.hpp:28-32`).

**After.** A new extension variant `pq_signatures` holds a list of `{algorithm: uint8, public_key: bytes, signature: bytes}`.
- One ML-DSA-44 entry costs 1 + (2+1,312) + (2+2,420) = **3,737 bytes** [computed].
- A transaction may carry classical signatures, PQ signatures, or both, which allows mixed multisig.
- Classical-only transactions are **byte-for-byte unchanged**.

**Signing digest and tx id must skip the PQ extension.**
- The signature lives *inside* `transaction.extensions`, and `sig_digest()` and `id()` hash the whole transaction (`transaction.cpp:20-33, 42-48`).
- So both must be computed over the transaction **with the `pq_signatures` entry removed**. Otherwise signing is circular, and the tx id would change with every (randomized) signature.
- The block merkle tree keeps hashing the full signed transaction (`transaction.cpp:13-18`, `block.cpp:42-67`), so blocks still commit to the PQ signatures.
- Clients that compute tx ids locally (steem-js, dsteem) must apply the same stripping rule.

**Why an extension and not a new field.** Serialization has no optional trailing fields (`FC_REFLECT` lists fields in order). Adding a field, or changing `signature_type`, would make every historical block unreadable. The extension slot was built for exactly this.

**Domain separation.** Use the FIPS 204 context string: `"STEEM/tx/v1"` for transactions, `"STEEM/block/v1"` for blocks, `"STEEM/p2p/v1"` for the handshake. The signed message for transactions is the existing `sig_digest`, which already includes the chain id (`transaction.cpp:27-33`).

### 3.3 Verification model: no more key recovery

**Today, all signature checks recover the key from the signature:**
- Transactions: `get_signature_keys` (`transaction.cpp:85-97`) is called from `_apply_transaction` → `verify_authority` (`database.cpp:3654-3657`).
- Blocks: `validate_signee` (`block.cpp:27-40`, `database.cpp:4138-4140`).
- The P2P hello (`node.cpp:1938-1941`).
- The `verify_signatures` API, which recovers from any hash (`database_api.cpp:1680-1687`).

No recovered-key cache exists. **ML-DSA has no key recovery**, which is why PQ signatures carry their public key.

**New transaction check** (consensus):
1. Compute `d = sig_digest(chain_id)` over the transaction without `pq_signatures`.
2. Classical signatures: recover as today and add the keys to the provided set.
3. For each PQ entry:
   - check the algorithm is enabled
   - check that `commitment = tag ‖ sha256(pk)` appears in some authority this transaction needs (a cheap check first, so attackers can't force expensive verifies)
   - run `ML-DSA.Verify(pk, d, sig, ctx)`
   - add the commitment to the provided set
   - reject duplicates (same rule as `tx_duplicate_sig`)
4. Run `sign_state` / `verify_authority` **unchanged** (`sign_state.cpp`, `transaction_util.hpp`). Commitments match `key_auths` entries the way recovered keys do today. Weight thresholds, account authorities, depth limits and the irrelevant-signature check all work as before.

Helper code that has to follow suit:
- `get_required_signatures`, `minimize_required_signatures` (`transaction.cpp:101-207`)
- the database_api signature helpers (`database_api.cpp:1601-1707`)
- the `verify_signatures` API, whose request must now include the public key with each signature

### 3.4 Authorities and account state

**Today.**
- `authority{weight_threshold, account_auths, key_auths: flat_map<public_key_type, uint16>}` (`authority.hpp`).
- It is stored in shared memory as `shared_authority` (`shared_authority.hpp:88-95`) inside `account_authority_object` (owner/active/posting, `account_object.hpp:142-163`), `owner_authority_history_object` (`account_object.hpp:200-217`) and `account_recovery_request_object`.
- Limits: 40 members per authority, signature-check depth 2, 125 accounts (`config.hpp:242-243, 272`).

**After.** **No schema change.** A commitment is a `public_key_type`. Every limit, weight and threshold rule applies as before.

**Optional hybrid security without new code.** An authority such as `{threshold 2; classical key: 1, PQ key: 1}` requires **both** signatures. Cautious users can hedge against a future weakness in ML-DSA this way. It costs a larger transaction, and protects nothing once quantum computers exist.

**Validation to add at the hardfork.** Accept only the key tags listed in §3.1. Today any 33 bytes are accepted. A PQ-tagged key set *before* the hardfork can't be signed for, so it would only lock its own owner out. That's harmless to others, but worth rejecting.

### 3.5 Witness keys and block signing

**Today.**
- `witness_object.signing_key` (`witness_objects.hpp:104`) is set by `witness_update` / `witness_set_properties`.
- `witness_set_properties` authorizes itself with the signing key via the `"key"` property (`steem_operations.hpp:532-544`, `steem_evaluator.cpp:152-157`).
- The block producer checks the configured key and signs (`block_producer.cpp:44-45, 63-64`). The key is loaded from the `private-key` WIF config option (`witness_plugin.cpp:468`).
- Nodes verify with key recovery (`database.cpp:4138-4140`).

**After.**
- **Registration.** `witness_set_properties` with `"new_signing_key"` = the PQ commitment, and a new property `"pq_signing_pubkey"` = the 1,312-byte public key. The evaluator checks `sha256(pubkey)` against the commitment and stores the key in a new small state object (`witness_pq_key_object`). This is the **only new chain object** in the design.
- **Signing.** A PQ witness leaves the 65-byte `witness_signature` all zero and adds a new block-header extension `pq_witness_signature`: 1 + 1 + 2 + 2,420 ≈ 2,424 bytes. Its signed message is `sha256(chain_id ‖ header without that extension)`. Today the block digest has *no* chain id (`block.cpp:7-10`); adding it gives replay protection across chains.
- **Verification.** If the witness's `signing_key` has the PQ tag, load the stored public key and verify. Otherwise use the classical path. Witnesses can migrate one by one, and a round may mix both kinds.
- **Authorizing `witness_set_properties` with a PQ key** works unchanged. The `"key"` property is a `public_key_type`, the transaction's PQ signature produces that commitment, and the comparison at `steem_evaluator.cpp:156` passes.
- The **null signing key** (witness disabled) still means all zeros (`witness_schedule.cpp:150`).

### 3.6 Block hashes, block id, merkle root, tx id

| Item | Formula today | After | Effect |
|---|---|---|---|
| Block digest (what the witness signs) | `sha256(block_header)` (`block.cpp:7-10`) | Classical witness: unchanged. PQ witness: `sha256(chain_id ‖ header without pq_witness_signature)` | New rule for PQ blocks only |
| Block id | `sha224(signed header)`; first 4 bytes = block number; truncated to 20 bytes (`block.cpp:17-25`) | **Same formula.** The signed header now includes the PQ signature extension, so the id commits to it, just as it commits to `witness_signature` today | Format unchanged |
| TaPoS `ref_block_prefix` | `block_id._hash[1]` (`database.cpp:3672-3676`) | Unchanged | — |
| Merkle root | Leaves = `sha256(signed tx)`; pairs hashed with sha256; root = `ripemd160(top)` (`block.cpp:42-67`) | Unchanged formula. Leaves now include PQ signature bytes | Format unchanged |
| Tx id | `sha256(transaction)` truncated to 20 bytes (`transaction.cpp:42-48`) | Same, computed **without** `pq_signatures` | Classical tx ids unchanged; PQ tx ids stable across re-signing |
| Chain id | Mainnet = 32 zero bytes (`config.hpp:50`) | Unchanged | — |

**Historical blocks.** Blocks before the hardfork stay classical forever. Replay must keep secp256k1 verification and recovery, including the PoW operations whose work is defined through recovery (`steem_operations.cpp:421-475`). Nothing in history is rewritten.

**Long-range forgery.** After Q-day an attacker could forge *old* witness signatures and build a fake history. Signatures cannot defend against that. **Checkpoints** can: the node already supports `--checkpoint BLOCK,ID` (`chain_plugin.cpp:331`), and skips witness-signature checks below the last checkpoint (`database.cpp:736-752`). Ship a built-in checkpoint at the PQ-hardfork block and refresh it in each release.

### 3.7 Password key derivation

**Today.**
- Password keys: `private = sha256(account ‖ role ‖ password)`, plain concatenation (`wallet.cpp:1215-1221`).
- Brain keys: `sha256(sha512(brain + " " + n))` (`wallet.cpp:106-113`).
- The same formula is repeated in the witness plugin's memo-leak check (`witness_plugin.cpp:113`) and in `get_dev_key`.

**After.**
```
seed32 = HKDF-SHA256( IKM = password (UTF-8),
                      salt = "steem-pq-keygen-v1",
                      info = "ML-DSA-44" ‖ 0x00 ‖ account ‖ 0x00 ‖ role,
                      L = 32 )
(pk, sk) = ML-DSA-44.KeyGen_internal(seed32)
```
- Memo keys use `info = "ML-KEM-768" ‖ 0x00 ‖ account ‖ 0x00 ‖ "memo"`, `L = 64` (ML-KEM takes a 64-byte seed).
- Brain-key users use the brain key as `IKM`.

**Critical rule: derive from the *password*, never from the classical private key.** A quantum attacker recovers the classical private key from the public key. If the PQ seed were derived from that key, the attacker would get the PQ key too. The attacker *cannot* invert SHA-256 to get the password, so a password-derived PQ seed stays independent.

**Weak passwords.** Passwords generated at Steemit signup (`P5…`, about 256 bits) are fine to reuse. Human-chosen passwords are not: the old classical public keys remain in the block log forever and allow fast offline guessing (one SHA-256 per guess). Users with such passwords should migrate with **a new, strong password**.

### 3.8 Memo encryption

**Today (wallet only, not consensus).**
- `memo_data{from, to, nonce, check, encrypted}`, serialized as `'#' + base58` (`wallet.hpp:23-48`).
- Key = `sha512(nonce ‖ ECDH(from, to))`, then AES-256-CBC, with a 4-byte check (`wallet.cpp:1824-1838`).
- On chain the memo is just a string under 2,048 bytes (`config.hpp:108`).
- Either side can decrypt, because ECDH is symmetric (`wallet.cpp:2146-2186`).

**After.**
- The recipient publishes an ML-KEM-768 encapsulation key (1,184 B). Its commitment goes in `memo_key` (tag `0x20`). The full key goes in the account's `json_metadata` under an agreed field, and wallets verify it against the commitment.
- **This needs no consensus change.**
- The sender encapsulates (1,088-byte ciphertext → 32-byte secret), derives the AES key as today, and puts `ct ‖ AES(message)` in `encrypted`.

| Consequence | Detail |
|---|---|
| Shorter memos | The fixed overhead grows from ≈79 to ≈1,168 raw bytes. Within the 2,048-character base58 limit, an encrypted message drops from ≈1,400 to ≈315 characters [computed] |
| Sender can't re-read | ML-KEM is one-way. The sender cannot decrypt their own sent memo unless the wallet keeps a local copy or also encapsulates to the sender (another 1,088 B) |
| Mixed recipients | Senders keep using ECDH for recipients who haven't migrated. That works, but is not quantum-safe |

To restore memo length, either raise `STEEM_MAX_MEMO_SIZE` at the hardfork (a consensus constant) or switch the text encoding to base64 (≈ +37 bytes of room).

### 3.9 P2P handshake (not consensus)

**Today.**
- Each connection does an ephemeral ECDH by sending a raw 33-byte key (`stcp_socket.cpp:51-69`).
- Traffic is then encrypted with AES-256-CBC, using the same key and IV in both directions and **no MAC**.
- The hello message carries a 33-byte node id and an ECDSA signature over the shared secret, which the peer recovers (`node.cpp:4382-4385, 1938-1941`; `core_messages.hpp:199-200`).

**After.**
- ML-KEM-768 key exchange, an AEAD cipher (AES-GCM or ChaCha20-Poly1305), and an ML-DSA-44 node identity with an explicit public key.
- Detecting old peers is easy: a classical first message always starts with `0x02`/`0x03`, so a different magic byte marks the new handshake.

**Priority: low.** P2P carries public data, so the main exposure is peer authentication and denial of service. The missing MAC is an existing weakness worth fixing anyway. This can ship before or after the consensus hardfork.

### 3.10 Account recovery

**Today.**
- The recovery partner sends `request_account_recovery` with a new owner authority.
- The user then sends `recover_account`, which must satisfy **both** the new owner and an owner authority that was valid in the last 30 days (`steem_operations.hpp:903-917`; `steem_evaluator.cpp:2788-2820`; `STEEM_OWNER_AUTH_RECOVERY_PERIOD` = 30 days, `config.hpp:67`).

**After.**
- The flow is unchanged and works with PQ commitments. Recovery is a valid way to *migrate*: the new owner can be a PQ commitment.
- **An account is fully PQ-safe 30 days after it replaces its owner key.** After that, no classical owner remains in its owner history, so a forged old owner signature can't win a recovery. No extra flag is needed.
- **Recovery partners must migrate first.** That includes signup services and the `steem` account. A forged partner signature can start a recovery request, which is dangerous for accounts still inside their 30-day window.

### 3.11 Resource credits and bandwidth

**Today** (`resource_count.cpp:421-441`): RC charges
- `history_bytes` = tx size
- `market_bytes` = tx size (market operations only)
- `state_bytes` = base + **174 × tx size** (the transaction is kept until it expires) + per-operation state
- `execution_time` = a fixed amount per operation

There is **no charge for signature verification**. An authority key member is costed at 35 bytes (`resource_sizes.hpp:36`).

**After.** The size-based charges grow with transaction size. A PQ vote's `history_bytes` and per-byte `state_bytes` rise about 24×. Without retuning, every user can do far fewer operations for the same Steem Power. Recommended changes:
- (a) charge PQ signature bytes at a reduced weight, or a flat amount per signature
- (b) don't keep the `pq_signatures` bytes in the stored `transaction_object` (dedupe only needs the tx id), which removes the 174×/byte state charge for them
- (c) add a small per-signature execution cost for verification, which is cheap anyway (§4.5)

RC is computed by the RC plugin and enforced by producing witnesses (`rc_plugin.cpp:274-279`). The new parameters must ship with the hardfork.

### 3.12 APIs and JSON

| Surface | Change |
|---|---|
| Key fields everywhere (`memo_key`, `key_auths`, `signing_key`) | May contain `STQ…` strings. Old clients fail to parse those accounts, but classical accounts still parse |
| Transactions in JSON | `extensions` may contain `pq_signatures`. Hex adds ≈7.5 KB per signature, so a JSON vote grows from ≈0.6 KB to ≈8 KB |
| Block API `signing_key` (computed by recovery via `signee()`; `block_api_objects.hpp:21`, `database_api_objects.hpp:505`) | Return the witness's stored commitment for PQ blocks |
| `get_required_signatures`, `get_potential_signatures`, `verify_authority` | Work with commitments in `available_keys`. Internals change (§3.3) |
| `verify_signatures` (`database_api.cpp:1678-1707`) | Request must carry (public key, signature) pairs |
| `account_by_key` / `get_key_references` | Unchanged. The index key is a commitment (`account_by_key_objects.hpp:18-57`) |
| `get_transaction_hex`, `condenser_api` legacy formats | Must serialize the new extension variant |
| `get_config` | New constants must be exported (`config.hpp:7-9` warning) |

### 3.13 Hardfork mechanics and numbering

**Mechanics** (based on how HF23 is wired):
1. Add `libraries/protocol/hardfork.d/0_NN.hf` (number, time, version).
2. Bump `STEEM_NUM_HARDFORKS` in `0-preamble.hf:15-19`.
3. Bump `STEEM_BLOCKCHAIN_VERSION` (`config.hpp:47`).
4. Add an entry to `database::init_hardforks` (`database.cpp:5153`).
5. Add a `case` to `apply_hardfork` (`database.cpp:5306`).
6. Gate every new rule with `has_hardfork(...)`.
7. Export new constants in `get_config.cpp`.

Activation needs 17 of 21 witnesses (`config.hpp:106`).

Watch out: `libraries/protocol/CMakeLists.txt:2` globs `hardfork.d/*.hpp`, but the files end in `.hf`. Editing a `.hf` file does not trigger regeneration, so do clean builds.

**Numbering.**
- Mainnet is at HF23.
- `0_24.hf` exists only under `IS_TEST_NET` and is bound to `STEEM_SMT_HARDFORK`. Its mainnet time is a placeholder.
- The local `hf_0.24.0` branch also claims HF24 for other work.

Recommendation: give PQ **the next unused mainnet number after whatever ships first** (most likely HF25), and don't reuse the SMT constant. Decision needed (§11).

**Before vs after activation.**

| | Before activation | After activation |
|---|---|---|
| Transactions with `pq_signatures` | Rejected | Accepted |
| PQ-tagged keys | Cannot be used | Usable |
| PQ witness blocks | Rejected | Accepted |
| Classical transactions and blocks | Valid | Still valid |

Deploying new tables (the witness PQ key object) may require a node replay on upgrade (unverified, §11).

---

## 4. Sizes and costs

### 4.1 Live chain traffic [measured]

**Primary sample — a full day.** 4,800 blocks sampled every 6th block across a 24-hour window, **blocks 111,829,214–111,858,008**, ending at the last irreversible block, on 2026-12-03T09:31Z. This span (28,794 blocks ≈ 24.0 h) smooths out the large hour-to-hour swings seen in single-hour samples, so **every derived number in §4.2–§4.6 is now anchored on it.** Exact sizes come from `condenser_api.get_transaction_hex`.

| Metric | 24-hour sample (basis) |
|---|---|
| Transactions | 9,325 sampled → **≈55,950/day** (≈2,331/hour) |
| Transactions per block | Average **1.94**; median 1; p95 6; max 36; 1,159/4,800 (24%) empty |
| Average transaction size | **422.6 B** |
| Transaction size spread | median 141 B; p90 366 B; p99 6,522 B; max 47,363 B |
| Signatures per transaction | **1.026** |
| `maximum_block_size` (witness median) | 65,536 B |
| Accounts | 3,708,933 |
| Witness objects | 30,018 |

Transaction mix by first operation (24-hour sample):

| Operation | Share of txs | Average size |
|---|---|---|
| vote | 59.2% | 142.9 B |
| claim_reward_balance | 7.4% | 137.2 B |
| comment | 7.1% | 3,752 B |
| transfer | 6.6% | 457.7 B |
| custom_json | 6.3% | 166.2 B |
| claim_account | 3.2% | 159.3 B |
| delegate_vesting_shares | 3.0% | 114.6 B |
| feed_publish | 2.5% | 121.6 B |

**Why a full day, and what the mean hides.** Earlier single-hour samples differed sharply from each other — one hour carried 1,693 transactions at a 943 B mean, another 2,856 at 330 B — because a few large comments (≈7% of txs, averaging several KB) dominate any short window's average. Over 24 hours the mean settles at **≈423 B**, but it stays heavy-tailed: the median transaction is only 141 B and 90% are under 366 B, while the top 1% exceed 6.5 KB. **Per-operation sizes are stable** (a vote is ≈140 B across all samples); the mean is driven by the comment rate. The PQ deltas in §4.2 are therefore anchored on per-operation sizes, and the day-scale rates (block-log growth, capacity) use the 24-hour volume and mean.

**Size formula, verified against a real transaction** [computed]. A single-signature transaction is **78 bytes** of fixed overhead (10 header + 1 operation count + 1 extension count + 1 signature count + 65 signature) **+ 1 byte operation tag + operation body**. A real vote was predicted at 136 bytes and serialized to exactly 136. The comment in `tests/tests/block_tests.cpp:860` says "79 bytes"; that is off by one.

### 4.2 Transaction size before and after [computed]

The per-operation rows use representative single transactions (verified against the size formula in §4.1); the **Average (live mix)** row uses the measured 24-hour mean (§4.1). "PQ" means one ML-DSA-44 signature with the public key included (+3,674 B per single-signer transaction; +3,672 B per extra signature).

| Transaction | Today | PQ (ML-DSA-44, key in tx) | × | PQ with on-chain key registry | Falcon-512 | ML-DSA-65 | SLH-DSA-128s |
|---|---|---|---|---|---|---|---|
| vote | 157 | 3,831 | 24.4 | 2,550 | 1,662 | 5,360 | 7,986 |
| claim_reward_balance | 137 | 3,811 | 27.8 | 2,530 | 1,642 | 5,340 | 7,966 |
| custom_json | 215 | 3,889 | 18.1 | 2,608 | 1,720 | 5,418 | 8,044 |
| transfer | 652 | 4,326 | 6.6 | 3,045 | 2,157 | 5,855 | 8,481 |
| comment | 2,696 | 6,370 | 2.4 | 5,089 | 4,201 | 7,899 | 10,525 |
| **Average (live mix)** | **423** | **4,191** | **9.9** | **2,878** | **1,967** | **5,761** | **8,457** |
| 6-of-N multisig (e.g. transfer) | ≈977 | ≈23,011 | 23.6 | — | — | — | — |

Algorithm sizes [published]:

| Algorithm | Public key | Signature |
|---|---|---|
| ML-DSA-44 | 1,312 | 2,420 |
| ML-DSA-65 | 1,952 | 3,309 |
| Falcon-512 | 897 | ≈666 |
| SLH-DSA-SHA2-128s | 32 | 7,856 |
| ML-KEM-768 | 1,184 (encapsulation key) | 1,088 (ciphertext) |

The "on-chain key registry" variant stores each PQ public key once in state, so a transaction carries only the 33-byte commitment and the signature. Its cost is state size (§4.4).

### 4.3 Block capacity and block-log growth [computed]

A PQ witness's block header is ≈127 + 2,424 = **2,551 B**. Average transaction size is the live mix.

| `maximum_block_size` | Classical txs/block | PQ txs/block | PQ txs/second |
|---|---|---|---|
| 64 KiB (today) | 155 | **15** | 5 |
| 256 KiB | — | 61 | 20 |
| 1 MiB | — | 249 | 83 |
| 2 MiB (`STEEM_SOFT_MAX_BLOCK_SIZE`) | — | 499 | 166 |

- The busiest block in the sample had 36 transactions. As PQ it would need ≈150 KiB, which **does not fit in today's 64 KiB**.
- **Witnesses must vote `maximum_block_size` up to at least 256 KiB before PQ use becomes common.** This is a property vote, with no code change. It is capped at 2 MiB by `witness_update` (`steem_evaluator.cpp:98-100`).
- Matching today's theoretical capacity of 155 txs/block needs ≈640 KiB blocks.
- Two existing quirks: the `witness_set_properties` path doesn't apply the 2 MiB cap (`steem_evaluator.cpp:171-176`), and the P2P message cap is also exactly 2 MiB (`net/config.hpp:39`). Keep votes a little under 2 MiB, or raise `MAX_MESSAGE_SIZE`.

Daily data written to the block log, at current traffic:

| | Transactions | Witness signatures | Headers | **Total/day** | **Per year** |
|---|---|---|---|---|---|
| Today (classical) | 23.6 MB | (in headers) | 3.7 MB | **27 MB** | **10 GB** |
| All PQ, ML-DSA-44, key in tx | 234.6 MB | 69.8 MB | 3.7 MB | **308 MB** | **112 GB** |
| All PQ, on-chain key registry | 161.0 MB | 69.8 MB | 3.7 MB | **235 MB** | **86 GB** |
| All PQ, Falcon-512 | 110.0 MB | 19.3 MB | 3.7 MB | **133 MB** | **49 GB** |

- Witness PQ signatures alone add **≈25.5 GB/year** even with zero transactions (28,800 blocks/day × 2,424 B).
- Non-archive nodes can limit disk use with the trimmed block log (`block_log.offset`) already used on this repo's witness branch.
- Bandwidth at today's traffic: ≈4 KB/s average per peer. A full 2 MiB block every 3 s is ≈5.6 Mbit/s.

### 4.4 Chain state (RAM / shared memory) [computed, assuming all 3.71 M accounts migrate with one key per role]

| Design | Extra state |
|---|---|
| **Commitments, key revealed in tx (recommended)** | **0** for authorities. ≈9.8 MB for the transaction dedupe window (1 hour × 2,331 txs × 4,191 B; `transaction_object.hpp:37`, `config.hpp:107`). A few KB for witness PQ keys |
| On-chain key registry (key stored once per commitment) | ≈1.35 KB × 3 × 3.71 M ≈ **15 GB** |
| Full 1,312-B keys inline in authorities | +1,279 B per key entry → ≈14.2 GB in `account_authority_object`, plus about as much again in the `account_by_key` index, plus owner history → **≈28 GB+** |

Shared memory is far more expensive than block-log disk, and the commitment design also keeps the account/key APIs unchanged. That is why it is recommended, with the key revealed in each transaction. A registry can be added later as an optimization if traffic grows a lot.

### 4.5 CPU [published, not measured here; x86-64 with AVX2; orders of magnitude]

| Operation | Approximate time |
|---|---|
| secp256k1 sign / verify / **recover** (libsecp256k1) | ~20–50 µs / ~40–70 µs / ~45–80 µs. The vendored `secp256k1-zkp` fork is older and probably slower |
| ML-DSA-44 keygen / sign / verify | ~20–60 µs / ~50–200 µs (varies) / ~20–60 µs |
| ML-DSA-65 | ~1.5× ML-DSA-44 |
| Falcon-512 sign / verify | ~100–300 µs / ~15–40 µs. Needs floating point, which is hard to make constant-time |
| SLH-DSA-SHA2-128s sign / verify | ~100–500 **ms** / ~0.5–3 ms |
| ML-KEM-768 encapsulate / decapsulate | ~10–30 µs |
| SHA-256 of a 1,312-B key (commitment check) | ~2–5 µs |

- **Verifying an ML-DSA-44 signature costs about the same as today's ECDSA key recovery.** BitShares measured ML-DSA-65 verify at 224 µs vs 79 µs for a secp256k1 recovery (2.6×) and a full PQ block at ~0.08 s — confirming CPU is not the bottleneck (§12.4).
- Worst case: a full 2 MiB block of 512 PQ transactions needs ≈30 ms of verification per 3-second block.
- Non-producing nodes don't check transaction signatures at all when receiving blocks (`p2p_plugin.cpp:202`, unless `p2p-force-validate`).
- `--replay` skips signatures (`database.cpp:260-270`). **Replay and sync time are dominated by block-log I/O, not CPU.**

### 4.6 Running a consensus node after migration

A **consensus node** here means a node that validates every block and maintains only consensus state — the low-memory build (`LOW_MEMORY_NODE=ON`) running the chain/witness/p2p plugins, not the account-history and API plugins a full node carries. Witness nodes and seed nodes are the usual examples. The PQ hardfork pushes cost in essentially one direction — **more bytes** (bigger blocks, faster block-log growth) — while **state, and therefore RAM, is essentially unchanged**, because the commitment design (§3.1, §4.4) adds nothing to account authorities.

"Today" figures are a typical consensus/low-memory node [estimate]; the "after" column's deltas are [computed] from §4.3–4.5 and §12.4.

| Resource | Today (consensus / low-mem) | After PQ hardfork | What drives it |
|---|---|---|---|
| CPU | 2–4 modern x86-64 cores | 4+ cores recommended | ML-DSA verify ≈ one ECDSA recovery (§4.5); a full PQ block validates in ≈0.08 s, far under the 3 s slot, and verification parallelizes across cores (§4.5, §12.4) |
| RAM (state / `shared_memory`) | order of ~16 GB | **unchanged** | Commitments add 0 B to authorities; only ≈10 MB for the tx dedupe window and a few KB of witness PQ keys (§4.4) |
| Disk — state file | tens of GB | ≈ same | No key-state growth (§4.4) |
| Disk — block-log growth | ≈27 MB/day (≈10 GB/yr) | up to ≈308 MB/day (≈112 GB/yr) worst case, all-PQ ML-DSA-44; proportionally less at partial adoption | Larger signed transactions + per-block witness PQ signatures (§4.3). ML-DSA-65 is ~40% higher again (§8) |
| Bandwidth (per peer) | ≈4 KB/s average; ≈5.6 Mbit/s peak for a full 2 MiB block every 3 s | scales with the voted `maximum_block_size`: ≈0.7 Mbit/s peak at 256 KiB, ≈5.6 Mbit/s at 2 MiB, × number of peers | Bigger blocks on the wire (§4.3); P2P message cap is 2 MiB (`net/config.hpp:39`) |
| OS / crypto libs | Ubuntu 18.04, OpenSSL 1.1.1 (`Dockerfile:1`) | OpenSSL ≥ 3.5 **or** a vendored PQ library, on a newer base image | ML-DSA/ML-KEM are absent from OpenSSL 1.1.1 (§3, §7) |
| Node binary | any recent release | the **PQ-capable release, installed before activation** | The hardfork time is compiled into the serialization format; a node on an old binary forks off at activation (§12.3). Witnesses additionally configure a PQ signing key (§3.5) |

**Practical guidance for operators:**
- **Disk is the one thing to plan for.** Provision for ≈110–155 GB/year of block-log growth at full PQ adoption (ML-DSA-44 vs -65), on top of the existing log. Non-archival nodes can cap this with the trimmed block log (`block_log.offset`, already used on this repo's witness branch). RAM and CPU need essentially no change.
- **Upgrade before the hardfork, not at it.** Install the PQ binary and (for witnesses) set the PQ signing key during the opt-in window, so the switch at activation is a no-op for your node.
- **This is the consensus-node profile only.** Account-history / full API nodes scale separately — their state and disk are dominated by history, not by this change — and are out of scope here.

---

## 5. Migration for every kind of user

**One mechanism serves almost everyone:** an `account_update`/`account_update2` (or `recover_account`) that writes PQ commitments, signed with a key the user controls today. **It must happen before a quantum attacker exists.** Afterwards the chain cannot tell the owner from the attacker (§6).

| User type | How they migrate | What they need | If they never migrate |
|---|---|---|---|
| **Password users** (Steemit-style master password) | Wallet derives PQ keys from the same password (§3.7) and sends one owner-signed update for all four roles | Nothing new to back up | Keep working. Exposed after Q-day. Can be rescued only through the optional password-proof path (§6) |
| **Random-key users** (Keychain-generated or imported WIFs, cli_wallet `suggest_brain_key`, exchanges) | Wallet creates a fresh PQ seed and the user backs it up (a 52-character PQ WIF); one owner-signed update | A **new backup** | Keep working. After Q-day **no rescue path exists**: there is no password to prove |
| **Brain-key users** (cli_wallet) | PQ seed derived from the brain key | Nothing new | Like password users; the rescue proof must support the brain-key formula |
| **Multisig accounts** | Each co-signer contributes a PQ commitment; one update with the agreed threshold | Coordination | PQ-safe only once classical keys **can't reach the threshold on their own** |
| **Accounts that delegate authority to apps** (`account_auths`, e.g. posting authority for apps or curation bots) | Nothing for the user; the **app account** must migrate | App migrates, or the user revokes it | If the app stays classical, an attacker can act with whatever authority was granted (posting: spam/votes; active: funds) |
| **Witnesses** | Register a PQ signing key (§3.5) and put the PQ seed in the node config (new option next to `private-key`) | Node upgrade | Classical blocks remain valid. After Q-day an attacker could sign blocks in that witness's slots |
| **Exchanges and custodians** | Move hot-wallet active/owner keys to PQ; update the signing stack and HSMs | HSM/library support for ML-DSA (often not there yet) | Their accounts hold large balances, making them prime targets |
| **Dormant accounts** | Can't migrate without the owner | — | Keep working. Exposed after Q-day. Contingency policy decides (§6) |
| **Lost keys, recovery partner available** | Standard recovery with a **PQ new owner** (§3.10), within the 30-day owner-history rule | Partner cooperation; partner should be PQ | — |
| **Lost keys, no recovery** | Not possible (same as today) | — | Frozen in practice (same as today) |
| **New accounts** | Created directly with PQ commitments (`account_create`, `create_claimed_account` take any `public_key_type`) | Creation services must offer PQ keys | Optional later rule: new accounts must include PQ keys (§10) |
| **Recovery partners and signup services** (e.g. `steem`) | Migrate **first** | — | A forged partner signature can start malicious recovery requests |

**Old software.** Wallets and SDKs that aren't upgraded keep working for classical accounts. They fail, with an error, when they meet a PQ key string or a `pq_signatures` extension. Explorers must upgrade to show PQ transactions.

---

## 6. Accounts that never migrate

**Guarantee.** The PQ hardfork removes nothing. Classical keys, signatures, wallets and transactions stay valid with **no sunset date**. An account that never migrates behaves exactly as today.

**The limit, stated plainly.** Once a quantum computer can break secp256k1, a classical-only account **cannot be both "working" and "safe"**. Anyone who derives the private key from the public key (and every Steem public key is public, §2) is indistinguishable from the owner, and can even "migrate" the account to their own PQ key first. No signature rule can fix this. Only a policy can.

**Optional Q-day contingency hardfork** (prepare and test it, but activation is a witness/community decision when there is credible evidence of a quantum attacker):

| Option | Effect on non-migrated accounts | Trade-off |
|---|---|---|
| (a) Do nothing | Keep everything; may be stolen | Maximum compatibility, no protection |
| (b) **Freeze value, keep social** (recommended to prepare) | Classical signatures still allowed for posting-only operations (vote, comment, custom_json). Value-moving and authority-changing operations require PQ keys or the rescue path. Classical `recent_owner_authority` stops counting in `recover_account` | Funds stay safe; an attacker can still post as the user |
| (c) Full freeze | Classical-only accounts can only migrate through rescue | Safest; "keep working" ends for them |

**Rescue path for password-derived keys (large, optional item).** A quantum attacker learns the private *scalar*, but not the *password* behind `sha256(account‖role‖password)`. The owner can prove knowledge of a password whose derived key matches the on-chain public key using a **STARK** proof (hash-based, so PQ-secure), bound to the account and the new PQ commitment.
- New consensus operation and an in-node STARK verifier.
- Proofs of roughly 50–500 KB [estimate], larger than today's 64 KiB blocks.
- Must support the password and brain-key formulas.
- Needs a claim window that beats attacker front-running.
- **Does not help random-key accounts.**
- This is a **big architectural change** and is treated as separate research (§10, Phase 5).

---

## 7. Changes outside the chain core

Effort figures are [estimate] in engineer-weeks.

| Component | Required change | Effort |
|---|---|---|
| **cli_wallet / `libraries/wallet`** | PQ keystore (seed-based), HKDF derivation, `pq_signatures` signing, ML-KEM memos, `STQ` keys, tx-id stripping. Keystore AES is fine (`wallet.cpp:237-247`) | 3–4 |
| **Witness plugin** | PQ seed config, PQ block signing, memo-leak check using PQ derivation (3 keygens per transfer while producing, ~0.1 ms) | 1–2 |
| **fc crypto layer** | ML-DSA sign/verify, ML-KEM, PQ commitment helpers. **Backend:** OpenSSL ≥ 3.5 ships ML-DSA, ML-KEM and SLH-DSA natively (Apache-2.0), and Steem already links OpenSSL (`fc/CMakeLists.txt:152`). Alternatives: liboqs (MIT) or mldsa-native/mlkem-native (formally verified, Apache-2.0/MIT) | 3–4 |
| **P2P (`libraries/net`)** | New handshake (§3.9), protocol version bump from 106 | 3–5 |
| **APIs** (database_api, block_api, condenser_api, account_by_key) | §3.12 | 2–3 |
| **RC plugin** | New parameters (§3.11) | 2 |
| **Tests** | Fixtures create keys with `generate_private_key` (`tests/db_fixture/database_fixture.cpp:231-237`). Need PQ fixtures and tests for mixed authorities, stripping and id stability, block sizes, RC, recovery, hardfork gating, replay of existing history | 6–8 |
| **steem-js / dsteem / other SDKs** | Serializer for the new extension, `STQ` keys, PQ signing via e.g. `@noble/post-quantum` (pure JS), HKDF derivation, tx-id stripping | 4–6 per SDK |
| **Keychain-style signers and hardware wallets** | New keystore, larger signatures, `signBuffer` login proofs with ML-DSA (apps must verify them) | 4–8 (outside the core team) |
| **Exchanges** | Withdrawal signing; HSM support; larger transactions mean more RC (more Steem Power or delegation). Deposit flows with plain memos are unchanged | Varies by exchange |
| **Block explorers / indexers** | Parse new keys and extensions; larger JSON | 1–3 each |
| **Docker / CI** | Current image is `phusion/baseimage:0.11` (Ubuntu 18.04, OpenSSL 1.1.1; `Dockerfile:1`) with no ML-DSA support. Needs a newer base image or a vendored PQ library. `-Werror` is global (`CMakeLists.txt:261-262`); keep vendored C code in an ExternalProject. CMake minimum is 3.2; PQ libraries probably need newer (unverified) | 1–2 |

**Library maturity, licensing and side channels.**
- ML-DSA/ML-KEM are final NIST standards (FIPS 203/204, August 2024).
- OpenSSL 3.5+ and AWS-LC include them. AWS-LC has FIPS-validated builds.
- liboqs says it is for prototyping and research. Check its audit status before production use.
- `@noble/post-quantum` is pure JavaScript. Check its audit status, and note that JS cannot guarantee constant-time execution, which matters for signing in browsers.
- **Prefer hedged (randomized) ML-DSA signing**, the FIPS 204 default. Deterministic signing is acceptable for hardware wallets without a good random source.
- Falcon/FN-DSA (FIPS 206) was not final at the time of writing. Its floating-point signing is a side-channel risk.

---

## 8. Recommendations

1. **Use the commitment-key design** (§3.1–3.4). It keeps every chain structure, has zero key-state growth, and allows mixed classical/PQ authorities.
2. **ML-DSA-44 for all roles at launch, with an algorithm byte for agility.** Category 2 security is enough for transaction keys. Reserve tags for ML-DSA-65 and SLH-DSA-128s, so that if lattice cryptanalysis worries grow, a later hardfork can enable them for owner keys (rarely used, high value) with no format change. Don't use Falcon now, though it is the best candidate later for *witness block signatures* (−50 MB/day) once FIPS 206 is final.

   **ML-DSA-44 vs ML-DSA-65 — the parameter-set decision.** This report sizes everything on ML-DSA-44; BitShares #2869 chose ML-DSA-65 (§12.2). The scheme is identical — only the lattice dimension and the byte sizes change — so this is a pure cost-vs-margin trade, and the commitment design (33-byte on-chain key) makes it switchable per algorithm tag without touching any chain structure.

   | | ML-DSA-44 (recommended) | ML-DSA-65 (BitShares' choice) | Source |
   |---|---|---|---|
   | NIST security category | 2 (≈ AES-128 / brute-force of SHA-256) | 3 (≈ AES-192) | [published] FIPS 204 |
   | Public key | 1,312 B | 1,952 B (+49%) | [published] |
   | Signature | 2,420 B | 3,309 B (+37%) | [published] |
   | Added per single-signer tx (key + sig in extension) | +3,674 B | +5,203 B (+42%) | [computed] |
   | Average transaction | 4,191 B (×9.9) | 5,761 B (×13.6) | [computed], §4.2 |
   | Vote | 3,831 B (×24.4) | 5,360 B (×34.1) | [computed], §4.2 |
   | Txs per 256 KiB block | ≈61 | ≈44 | [computed], §4.3 |
   | Block-log growth, all-PQ | ≈308 MB/day (≈112 GB/yr) | ≈421 MB/day (≈154 GB/yr) | [computed], §4.3 |
   | Verify time | ~20–60 µs [published] | 224 µs [measured by BitShares] | §4.5, §12.4 |
   | Sign time | ~50–200 µs [published] | 814 µs [measured by BitShares] | §4.5, §12.4 |

   The binding constraint is bandwidth (§4.3, §12.4), and on every size row ML-DSA-65 is ~40% worse: a vote costs 34× instead of 24×, and a 256 KiB block carries ~44 PQ transactions instead of ~61. What ML-DSA-65 buys is category-3 margin against *future* improvements in lattice cryptanalysis — a hedge, not a response to any current weakness, since category 2 is already believed to resist both classical and quantum attack. **Recommendation: launch with ML-DSA-44 for the common roles, keep the `0x11` tag reserved for ML-DSA-65, and allow (or require) ML-DSA-65 for the rarely-used, high-value *owner* role**, where the extra bytes almost never hit the wire. That captures most of the margin at almost none of the bandwidth cost, and the algorithm byte lets a later hardfork raise the floor to ML-DSA-65 everywhere with no format change if lattice confidence erodes. If instead the goal is to match BitShares byte-for-byte for shared tooling, adopt ML-DSA-65 everywhere and re-scale §4.3's block-size and disk numbers up ~40% before the witness vote on `maximum_block_size`.
3. **Reveal the public key in each transaction**; don't store it in state. Revisit a key registry only if traffic grows enough that block-log size beats RAM cost.
4. **Coordinate three things with the hardfork:**
   - witnesses vote `maximum_block_size` ≥ 256 KiB
   - new RC parameters that discount or skip storing PQ signature bytes
   - a built-in checkpoint
5. **Derive PQ keys from the password, never from the classical key.** Tell users with weak passwords to migrate with a new strong password.
6. **Migration order:** recovery partners and signup services → witnesses → exchanges and apps with delegated authority → users. An account is fully safe 30 days after replacing its owner key.
7. **No classical sunset.** Prepare contingency option (b), "freeze value, keep social", as tested but inactive code. Publish the activation criteria in advance.
8. **Memos:** ML-KEM-768 with the key published in `json_metadata` (no consensus change). Decide whether to raise `STEEM_MAX_MEMO_SIZE` at the hardfork.
9. **P2P:** schedule the PQ handshake separately and fix the missing MAC at the same time.
10. **Backend:** prefer OpenSSL ≥ 3.5 (already a dependency, standards-tracking, FIPS-validated options) over adding liboqs. Benchmark both before committing, since the CPU figures here are not measured.

---

## 9. What cannot be covered

| # | Limitation | Why | Mitigation, if any |
|---|---|---|---|
| 1 | **Encrypted memos already on chain** | They are encrypted with ECDH between public keys. An attacker who stores them can decrypt them after Q-day ("harvest now, decrypt later") | None. Assume every past encrypted memo becomes public |
| 2 | **Accounts not migrated before Q-day** | Every Steem public key is public, and the chain can't tell the owner from a key-recovering attacker | Contingency freeze (§6); rescue only for password-derived keys |
| 3 | **Random-key accounts after Q-day** | There is no password preimage to prove | None beyond the freeze |
| 4 | **The Q-day race** | An attacker can "migrate" a victim's account to the attacker's PQ key first | Migrate early; contingency hardfork |
| 5 | **Lost keys with no recovery** | Same as today | None |
| 6 | **Forgeable historical signatures** | Old ECDSA signatures can be forged after Q-day | Checkpoints and finality, not cryptography (§3.6) |
| 7 | **Weak human passwords** | Old classical public keys stay in the block log forever and allow fast offline guessing | Use a new strong password when migrating |
| 8 | **Off-chain signatures** | Keychain login proofs, app-verified posting signatures, third-party bridges or oracles using Steem keys (including any SVM bridge oracle on the local HF24 branch) | Each system must migrate on its own |
| 9 | **Systems outside this codebase** | Exchanges' HSMs, hardware wallets, other SDKs move at their own pace | Outreach, long overlap, no sunset |
| 10 | **Permanent block-log growth** | Bytes written can't be removed later | Trimmed block logs for non-archive nodes |
| 11 | **Library and implementation risk** | PQ code is younger; JS signing can't be guaranteed constant-time | Audits, conservative library choice, hybrid authorities for cautious users |
| 12 | **Recorded P2P traffic** | Old sessions can be decrypted later | Low impact: the content is public chain data |

---

## 10. Roadmap

Effort figures are [estimate] for 2–3 core developers.

| Phase | Content | Exit criteria | Effort |
|---|---|---|---|
| **0. Decisions and specification** | Hardfork number; key tags and string prefix; extension encoding; RC model; backend library; test vectors | Spec frozen; test vectors published; witnesses agree in principle | 3–4 weeks |
| **1. Implementation and testnet** | Consensus changes (§3), wallet, witness plugin, APIs, RC, tests; public `IS_TEST_NET` network with PQ accounts and witnesses; external audit starts | Testnet stable 4+ weeks with mixed classical/PQ load; full mainnet block-log replay on the new binary gives identical state; fuzzing of new parsers; audit findings fixed | 4–6 months |
| **2. Mainnet hardfork (opt-in)** | Before activation: witnesses vote `maximum_block_size` ≥ 256 KiB; checkpoint shipped. Activation by 17 of 21 witnesses | 4 weeks with no consensus incidents; most top-21 witnesses signing with PQ keys | 1–2 months of rollout |
| **3. Wallets, SDKs, exchanges** (runs alongside 1–2) | steem-js/dsteem, Keychain, frontends, explorers, exchanges; recovery partners and signup services migrate first | Major wallets offer one-click migration; top exchanges migrated; recovery partners migrated | 3–9 months |
| **4. PQ by default for new accounts** | Creation services issue PQ keys. Optional hardfork rule: new accounts must include PQ owner/active keys | >90% of new accounts PQ | 1–2 months |
| **5. Q-day readiness (code, not activated)** | Contingency option (b) implemented and tested; STARK rescue research and prototype; activation criteria published | Tested on testnet; community-agreed trigger | 6–12 months (research) |

There is **no phase that switches classical keys off.** That stays a future community decision under Phase 5.

---

## 11. Open questions and unverified claims

1. **Hardfork number:** PQ as HF25, or next after the SMT and local HF24 plans? (§3.13)
2. **Key in each transaction vs on-chain registry:** recommended in-tx; revisit if traffic grows more than 10×.
3. **Backend:** OpenSSL ≥ 3.5 vs liboqs vs mldsa-native vs PQClean (what BitShares vendors, §12). Needs benchmarks on Steem's build targets. **The CPU numbers in §4.5 are published orders of magnitude; §12.4 has BitShares' measured ML-DSA-65 figures, but not measured here for Steem.**
4. **Does adding `witness_pq_key_object` force a replay** for nodes using MIRA/RocksDB? Unverified.
5. **RC retune:** exact parameters, and whether to strip PQ signatures from `transaction_object`.
6. **Memo size:** raise `STEEM_MAX_MEMO_SIZE` or accept ≈315-character encrypted memos.
7. **Contingency policy:** which option, what trigger, who decides.
8. **STARK rescue:** proof system, proof size vs block size, verifier in C++ consensus code, claim-window design. All unverified feasibility.
9. **Block-id margin:** 128 hash bits. Acceptable, or schedule a future id format change? (Not quantum-specific.)
10. **Is the sample typical?** *Resolved for sizing.* Daily figures now come from a 24-hour sample (4,800 blocks, §4.1): ≈55,950 txs/day, 1.94 txs/block, 423 B mean. Still only one day — seasonal and event-driven peaks can run higher, so size blocks with headroom (the §4.3 capacity table covers up to 2 MiB).
11. **Witness names and header size:** the ≈127-byte classical header is computed from field sizes with a typical witness-name length, not measured.
12. **Falcon/FN-DSA status** and the audit status of liboqs and `@noble/post-quantum` should be re-checked at decision time.

---

## 12. Prior art: BitShares post-quantum PR #2869

BitShares shares Steem's ancestry — both descend from Graphene and use the same `fc` library, the same `FC_REFLECT` serialization, `static_variant` extensions, `precomputable_transaction` caches, and the same block/transaction-id construction. So an actual BitShares PQ implementation is the closest thing to a reference design that exists for Steem. One is in progress: **[bitshares/bitshares-core#2869 "Post-Quantum"](https://github.com/bitshares/bitshares-core/pull/2869)** by `abitmore`, open as of 2026-11-18, 34 commits, 72 files, +6,534/−139, targeting a `hardfork` branch. It ships ML-DSA-65 signatures, ML-KEM-768 hybrid memos and P2P, a `PQ_0` hardfork gate, regression + multi-node + mainnet-replay tests, and three design docs (`PQ-STATUS.md`, `PQ-REVIEW-FINDINGS.md`, `PQ-MIGRATION.md`). [reviewed from the PR's commits and raw files, 2026-12-03]

### 12.1 It validates this report's core design

Point for point, the BitShares branch independently arrived at the same architecture this report recommends:

| Design choice | This report | BitShares #2869 | Agreement |
|---|---|---|---|
| Rollout | New hardfork gate, opt-in, classical never switched off | `PQ_0` gate **plus** committee flag `pq_serialization_active`; opt-in per account/witness | ✓ |
| Wire compatibility | PQ fields gated out of serialization so block/tx ids keep their format and legacy bytes are identical | `fc::raw::pq_format`: every gated field self-gates; legacy bytes byte-identical; verified by replaying 35,003 mainnet blocks | ✓ (and empirically verified) |
| Verification model | No key recovery; PQ signature carries its own public key | `pq_signature { key; signature }`, "ML-DSA offers no public-key recovery; verification is the pure function `key.verify(digest, signature)`" (`types.hpp`) | ✓ |
| Signatures not in size/id | PQ sigs excluded from `sig_digest` and tx id | PQ sigs excluded from `get_packed_size()` / `maximum_transaction_size`; a 5,261-B sig passed under a 4,096 limit (`PQ_0.hf`) | ✓ |
| Witness block signing | Witness PQ key stored once in state; block carries a PQ signature in a header extension | `witness_object.pq_signing_key` + per-block `witness_pq_signature` (~5.3 KB/block) | ✓ |
| Memo | PQ key agreement for memos | **Hybrid** `sha512(nonce ‖ ecdh ‖ ml_kem)` — stronger than this report proposed; breaks only if *both* ECDH and ML-KEM break | ✓ + improvement |
| Key derivation | Derive PQ seeds from the password/root secret, **never** from the classical key | Same rule, stated explicitly: deriving a PQ key from the classical key "would look like migration and provide nothing" | ✓ |
| Migration that retires classical | Optional one-way `pq_required` | `migrate_wallet_pq_only()` removes the classical key; plain `migrate_wallet()` adds a PQ key *alongside* and **gives zero quantum protection** (attacker uses the classical path) | ✓ + sharp warning |

That last row is the single most important operational lesson: **adding a PQ key next to a classical key at equal weight protects nothing.** Only removing the classical authority changes the security property. Any Steem migration UX must default to replacement, not addition, or it creates a false sense of safety.

### 12.2 Where our design still differs — and why it matters

Two deliberate divergences remain, both in Steem's favour if adopted:

- **Key storage: commitment vs inline.** BitShares stores the *full* ML-DSA key in account state — `authority.pq_key_auths` is a `flat_map<pq_public_key_type, weight_type>` whose `data` holds the raw 1,952-byte key (`authority.hpp`, `types.hpp`). That is simple and already implemented, but it is exactly the per-key state growth this report's **33-byte commitment** design (§3.1, §3.4, §4.4) avoids — ~1.9 KB per key per authority across 3.71 M accounts is tens of GB that commitments reduce to near zero. Steem can keep the commitment approach; it is a change to how the key is stored in the authority, not to the rest of the scheme.
- **Parameter set: ML-DSA-65 vs ML-DSA-44.** BitShares chose ML-DSA-65 (NIST level 3: 1,952-B key, 3,309-B sig, 5,261 B on the wire). This report sized everything on ML-DSA-44 (level 2: 1,312-B key, 2,420-B sig). This is an open decision (§11-item-12 / §8): level 3 is more conservative but ~1.7× the signature bytes, which §4.3 shows is the binding constraint. BitShares' numbers can be scaled to ML-DSA-44 before Steem commits.

Steem is also *simpler* here in one respect: Steem authorities have only `account_auths` + `key_auths`, with **no `address_auths`**. The entire "address authorities have no PQ equivalent" gap that BitShares spends a section on (`PQ-STATUS.md` §3) does not exist on Steem.

### 12.3 Implementation hazards that transfer directly to Steem

`PQ-REVIEW-FINDINGS.md` records 39 fixed defects. Several are not BitShares-specific — they are properties of the shared Graphene/`fc` machinery and **will bite Steem the same way**:

- **Never append a field to an existing operation's `FC_REFLECT` (finding 40).** `FC_REFLECT` field order *is* wire order, so appending `block_pq_signing_key` to `witness_*_operation` changed the serialized form of operations that exist since genesis, and a node could no longer sync mainnet from block 0. Fix: hand-written gated `pack`/`unpack`; keep the field reflected (JSON/API still see it) but gate the binary encoding. **Steem's `witness_set_properties`/witness objects need the same treatment** — put new witness PQ keys behind a gated encoding, not a bare new reflected field. This is the only defect that breaks the chain with no hardfork involved, and synthetic/testnet chains cannot catch it because they have no history.
- **Format-dependent values must not be cached across the hardfork (findings 34–37).** Block id, merkle root, packed size and the recovered-signer set were cached keyed only on "computed yet?", freezing them to the wrong serialization format and making the chain unjoinable after activation. Steem has the identical precomputed caches (`_block_id`, merkle root, `transaction_object`). Each cache must record the format it was built under and recompute when it changes.
- **The hardfork date is part of the serialization format.** Two binaries compiled with different PQ hardfork times disagree about the id of block 1. The date must be agreed before it is compiled into anything that produces blocks.
- **Don't change a wallet/RPC method's arity (finding 41).** Appending a parameter to an existing API call breaks every existing caller; expose PQ capability under new method names instead.
- **Multi-node activation and mainnet block-log replay are mandatory tests.** Four defects were invisible to single-process tests and only appeared when two nodes crossed activation; the worst (finding 40) only showed up replaying real mainnet blocks. Steem should budget for both, not just unit tests on a fresh-genesis testnet.

### 12.4 Measured costs (corroborates §4.5)

BitShares measured PQ cost on one core, `-O2` (`pqc_load_test`), which this report could only cite as published estimates:

| | secp256k1 | ML-DSA-65 | ratio |
|---|---|---|---|
| Verify | 79 µs (a key *recovery*) | 224 µs | 2.6× |
| Sign | 53 µs | 814 µs | 15× |
| Wire bytes | 65 | 5,261 (3,309 sig + 1,952 key) | 81× |
| Transfers in a 2 MB block | 14,463 | 392 | 37× fewer |

Their conclusion matches §4.3 exactly: **the constraint is bandwidth, not CPU.** A full PQ block validates in ~0.08 s (<3% of a 3-s slot), but carries ~37× fewer transactions because every signature drags its key along. `maximum_block_size`, not transaction size, caps PQ throughput — the same finding this report reached for Steem. (These are ML-DSA-65 figures; ML-DSA-44 would be somewhat smaller.)

### 12.5 Can we use this approach?

**Yes — this is the approach, and it is now de-risked by a working implementation in a sibling codebase.** The design this report proposes is independently confirmed by #2869 down to the gating mechanism, the no-recovery signature model, the witness block-signature design, the hybrid memo, and the "derive from the root secret, retire the classical key" migration rule. Steem can reuse the `fc`-level primitives (PQClean vendoring, `pq_format` gated serialization), the hybrid memo construction, and the test methodology more or less directly, because it is the same `fc`.

Three honest caveats, straight from BitShares' own `PQ-STATUS.md`:

1. **The PR does not currently build** — the PQ primitives live in a separate `fc` branch that must be merged upstream first; the `bitshares-core` branch pins a stock `fc` that lacks them. Steem would need the equivalent `fc` work (Steem vendors its own `fc`, which is an advantage: no submodule-pin problem). The design is verified; the single-tree build is not reproducible from the PR alone today.
2. **"Implemented" is not "safe."** Everything is opt-in with no forcing mechanism; a chain where 5% of accounts migrated is not a post-quantum chain. Closing that gap is governance (a migration deadline, freezing — not forfeiting — unmigrated accounts at a date strictly before Q-day), which matches this report's §6. It cannot be solved in code.
3. **No third-party crypto audit and no side-channel analysis** of the vendored primitives yet. Same open item as this report's §9.

The practical recommendation: track #2869 (and its `fc` branch) as the upstream reference, adopt its gated-serialization mechanism and test methodology wholesale, but keep Steem's **commitment-key** storage (§3.1) instead of inline keys, and decide ML-DSA-44 vs -65 (§8) before committing to on-wire sizes.

---

## Appendix A. Inventory of elliptic-curve use

Line numbers are for `main` at `b2f85678`. Consensus: **Y** = affects block validity. Difficulty: L/M/H.

| File:line | Function / symbol | Current crypto | Required change | Diff. | Cons. |
|---|---|---|---|---|---|
| `libraries/fc/include/fc/crypto/elliptic.hpp:21,25` | `public_key_data` (33 B), `compact_signature` (65 B) | secp256k1 | Keep for classical; add PQ types | M | Y |
| `libraries/fc/src/crypto/elliptic_secp256k1.cpp:155-166` | `public_key(sig, digest)`: **key recovery** | ECDSA recover | Keep for classical; PQ uses explicit keys | H | Y |
| `libraries/fc/src/crypto/elliptic_impl_priv.cpp:88-97` | `sign_compact` | ECDSA | Add ML-DSA sign | M | N |
| `libraries/fc/src/crypto/elliptic_secp256k1.cpp:66-73` | `get_shared_secret` | ECDH | ML-KEM for memo/P2P | M | N |
| `libraries/fc/CMakeLists.txt:27,51-102` | `ECC_IMPL`, secp256k1-zkp build | — | Add PQ backend | M | — |
| `libraries/utilities/key_conversion.cpp:30-70` | `key_to_wif` / `wif_to_key` | — | PQ seed format | L | N |
| `libraries/protocol/include/steem/protocol/types.hpp:79` | `signature_type` | ECDSA | Unchanged; PQ in extension | — | Y |
| `libraries/protocol/include/steem/protocol/types.hpp:86-106` | `public_key_type` | secp256k1 | Tag-byte semantics | M | Y |
| `libraries/protocol/types.cpp:19-52` | key string / checksum | RIPEMD-160 checksum | `STQ` prefix for PQ tags | L | N |
| `libraries/protocol/include/steem/protocol/base.hpp:28-32` | `future_extensions` | — | Add `pq_signatures` variant | M | Y |
| `libraries/protocol/transaction.cpp:20-33` | `digest`, `sig_digest` | SHA-256 | Strip PQ extension | M | Y |
| `libraries/protocol/transaction.cpp:42-48` | `transaction::id` | SHA-256 → 160 bits | Strip PQ extension | M | Y |
| `libraries/protocol/transaction.cpp:50-63` | `sign` | ECDSA | Add PQ signing | L | N |
| `libraries/protocol/transaction.cpp:85-97` | `get_signature_keys` | **Recovery** | + PQ verify → commitments | H | Y |
| `libraries/protocol/transaction.cpp:101-225` | `get_required_signatures`, `minimize_…`, `verify_authority` | Recovery | Follow §3.3 | M | Y |
| `libraries/protocol/sign_state.cpp:6-110` | `sign_state` | Key matching | Unchanged | — | Y |
| `libraries/protocol/include/steem/protocol/block_header.hpp:12-23,45` | header extensions, `witness_signature` | ECDSA | Add `pq_witness_signature` | M | Y |
| `libraries/protocol/block.cpp:7-40` | `digest`, `id`, `signee`, `sign`, `validate_signee` | SHA-256 / SHA-224 / recovery | PQ path; chain id in PQ digest | H | Y |
| `libraries/protocol/block.cpp:42-67` | merkle root | SHA-256 / RIPEMD-160 | Unchanged | — | Y |
| `libraries/protocol/steem_operations.cpp:421-475` | pow / pow2 create/validate | ECDSA + recovery | Keep for replay | L | Y |
| `libraries/protocol/include/steem/protocol/steem_operations.hpp:525-545` | `witness_set_properties` `"key"` auth | — | Works; add `pq_signing_pubkey` property | M | Y |
| `libraries/protocol/include/steem/protocol/steem_operations.hpp:903-917` | `recover_account` | — | Unchanged; contingency rule optional | L | Y |
| `libraries/protocol/include/steem/protocol/config.hpp:14-17,47-51` | init key, chain id, prefix | secp256k1 | Keep; add PQ prefix and constants | L | Y |
| `libraries/protocol/hardfork.d/0-preamble.hf:15-19` | `STEEM_NUM_HARDFORKS` | — | Bump | L | Y |
| `libraries/chain/database.cpp:3646-3657` | `_apply_transaction` → `verify_authority` | Recovery | Hardfork-gated PQ path | H | Y |
| `libraries/chain/database.cpp:4132-4140` | `validate_block_header` | Recovery | PQ witness path | H | Y |
| `libraries/chain/database.cpp:897, 3360-3364` | tx/block size checks | — | Unchanged; witnesses raise size | L | Y |
| `libraries/chain/database.cpp:736-752` | checkpoints | — | Ship a PQ-hardfork checkpoint | L | Y |
| `libraries/chain/database.cpp:5153, 5306` | `init_hardforks`, `apply_hardfork` | — | Add the hardfork | L | Y |
| `libraries/chain/database.cpp:5347` | HF9 hard-coded `STM…` key | secp256k1 | Keep parsing classical | — | Y |
| `libraries/chain/include/steem/chain/shared_authority.hpp:88-95` | `key_auths` in shared memory | 33-B key | Unchanged (commitments) | — | Y |
| `libraries/chain/include/steem/chain/account_object.hpp:33,142-252` | `memo_key`, authority, owner history, recovery objects | — | Unchanged | — | Y |
| `libraries/chain/include/steem/chain/witness_objects.hpp:104` | `signing_key` | — | Commitment; new `witness_pq_key_object` | M | Y |
| `libraries/chain/steem_evaluator.cpp:78-264` | `witness_update` / `witness_set_properties` | — | Register PQ key; key-tag validation | M | Y |
| `libraries/chain/steem_evaluator.cpp:309-640` | account create/update evaluators | — | Key-tag validation at hardfork | L | Y |
| `libraries/chain/steem_evaluator.cpp:2721-2851` | recovery evaluators | — | Unchanged; contingency rule optional | L | Y |
| `libraries/chain/witness_schedule.cpp:150` | null signing key check | — | Unchanged | — | Y |
| `libraries/plugins/witness/witness_plugin.cpp:468, 486-495` | `private-key` config | WIF | PQ seed option | L | N |
| `libraries/plugins/witness/witness_plugin.cpp:113-164` | `check_memo` | Password → secp256k1 | Add PQ derivation | L | N |
| `libraries/plugins/witness/block_producer.cpp:44-45, 63-64` | key check, block sign | ECDSA | PQ signing | M | N |
| `libraries/plugins/chain/chain_plugin.cpp:331` | `--checkpoint` | — | Default PQ checkpoint | L | N |
| `libraries/plugins/p2p/p2p_plugin.cpp:202` | skip tx signatures on non-producers | — | Unchanged | — | N |
| `libraries/plugins/rc/resource_count.cpp:421-441` | tx-size-based RC | — | Retune / discount PQ bytes | M | N* |
| `libraries/plugins/rc/include/steem/plugins/rc/resource_sizes.hpp:34-36` | key member 35 B | — | Unchanged (commitments) | — | N* |
| `libraries/plugins/apis/database_api/database_api.cpp:1601-1707` | signature APIs; `verify_signatures` recovery | Recovery | Explicit keys | M | N |
| `libraries/plugins/apis/block_api/include/steem/plugins/block_api/block_api_objects.hpp:21` | `signing_key = signee()` | Recovery | Use stored commitment | L | N |
| `libraries/plugins/account_by_key/include/steem/plugins/account_by_key/account_by_key_objects.hpp:18-57` | key index | — | Unchanged (commitments) | — | N |
| `libraries/plugins/debug_node/debug_node_plugin.cpp:205-252` | debug block signing | WIF / ECDSA | PQ option | L | N |
| `libraries/wallet/wallet.cpp:106-113, 996-1024` | `derive_private_key`, brain keys | SHA-512/SHA-256 → secp256k1 | HKDF → ML-DSA | M | N |
| `libraries/wallet/wallet.cpp:1215-1221` | password keys | SHA-256 → secp256k1 | HKDF → ML-DSA (§3.7) | M | N |
| `libraries/wallet/wallet.cpp:1812-1844, 2146-2186` | memo encrypt/decrypt | ECDH + AES | ML-KEM-768 | M | N |
| `libraries/wallet/include/steem/wallet/wallet.hpp:23-66` | `memo_data`, keystore | — | New formats | M | N |
| `libraries/net/stcp_socket.cpp:51-69` | P2P key exchange | ECDH + AES-CBC (no MAC) | ML-KEM + AEAD | M | N |
| `libraries/net/node.cpp:1938-1941, 4382-4385` | hello sign/recover | ECDSA | ML-DSA with explicit key | M | N |
| `libraries/net/include/graphene/net/core_messages.hpp:48,199-200` | `node_id_t`, `signed_shared_secret` | — | New hello format | M | N |
| `programs/util/get_dev_key.cpp`, `sign_transaction.cpp`, `sign_digest.cpp` | dev tools | ECDSA | PQ variants | L | N |
| `tests/db_fixture/database_fixture.cpp:231-237` | `generate_private_key` | secp256k1 | PQ fixtures | M | N |

\* The RC plugin is not part of block validity rules, but block producers enforce it (`rc_plugin.cpp:274-279`).

## Appendix B. Measurement method

- **Source:** public RPC `api.steemit.com`, read-only, on 2026-12-03. The node reported `blockchain_version` 0.23.0, revision `5feab9b7` (the 0.23.x branch).
- **Calls used:** `condenser_api.get_dynamic_global_properties`, `get_account_count`, `get_witness_count`, `get_block`, `get_transaction_hex`.
- **Sizes:** exact serialized sizes from `get_transaction_hex`. The 78-byte overhead formula was checked against one real vote (136 B predicted, 136 B actual).
- **Samples:** the basis is a 24-hour window — 4,800 blocks sampled every 6th block across blocks 111,829,214–111,858,008, ending at the LIB on 2026-12-03T09:31Z (9,325 transactions). Two earlier single-hour runs (1,200 consecutive blocks each, ending at 111,857,708 and 111,851,238) and a 96-block spread sample were used as cross-checks; they differ materially hour-to-hour (§4.1), which is why the day-scale figures are taken from the 24-hour sample rather than any single hour.

## Appendix C. Glossary

| Term | Meaning |
|---|---|
| ML-DSA | Module-Lattice Digital Signature Algorithm (FIPS 204, formerly Dilithium). ML-DSA-44 is the smallest parameter set (NIST category 2) |
| ML-KEM | Module-Lattice Key Encapsulation Mechanism (FIPS 203, formerly Kyber). Replaces ECDH |
| SLH-DSA | Stateless hash-based signatures (FIPS 205, formerly SPHINCS+). Security rests only on hashes |
| Falcon / FN-DSA | Lattice signature scheme with small signatures (FIPS 206, not final at the time of writing) |
| Commitment | `tag ‖ sha256(public key)`. Binds an account to a PQ key without storing the key |
| Key recovery | Deriving the signer's public key from an ECDSA signature. Steem relies on it everywhere today; PQ schemes don't support it |
| Q-day | The day a quantum computer can break secp256k1 in practice |
| Hedged signing | Signing with fresh randomness mixed in (FIPS 204 default) |
| LIB | Last irreversible block: blocks at or below it are final |
| RC | Resource credits: Steem's rate limit, based on Steem Power |

## Appendix D. Quantum attack demonstration (toy scale)

To make §2's threat model concrete and checkable, the study includes a small,
self-contained prototype under `docs/pq-migration/prototype/`. It is research
only: it does not touch, import, or build with the Steem C++ source, and is not
wired into CMake or CI.

**What it does.** It runs a genuine Shor's-algorithm discrete-log attack on a
Qiskit + Aer quantum simulator, against a toy elliptic curve that mirrors
Steem's scheme (public key `Q = d·G`, only `Q` published, ECDSA signing). From
the public key alone it recovers the private scalar, forges a transfer
signature, and that signature passes normal ECDSA verification against the
victim's public key — the full `public key → private key → forged signature →
accepted` chain.

**Method.** For `Q = d·G`, the function `f(a,b) = a·G + b·Q = (a + b·d) mod r`
has a period that encodes `d`. Putting `a,b` into uniform superposition over
`Z_r`, computing `f` into a third register, and applying the `r`-point QFT to the
`a` and `b` registers yields measurement outcomes `(y1,y2)` with
`y2 ≡ d·y1 (mod r)`. Because `r` is a small prime, any shot with `y1 ≠ 0` gives
`d = y2·y1⁻¹ mod r` exactly. The oracle uses only the public points `G` and `Q`.

**Setup.** The curve is chosen automatically: `y² = x³ + 2x + 1 (mod 5)`, base
point `G = (0,1)`, prime subgroup order `r = 7`, private-key space `d ∈ 1..6`.
Circuit size: `3 × ⌈log₂ r⌉ = 9` qubits (registers `a`, `b`, output).
Simulator: `qiskit-aer` AerSimulator, 256 shots. Pinned: `qiskit==1.2.4`,
`qiskit-aer==0.15.1`, `numpy==1.26.4`, on `python:3.12-slim`.

**Results [measured 2026-12-03, in-container].**

- Fixed seed 42: victim public key `Q = (0,4)`; Shor recovered `d = 6` (match);
  forged op "transfer 1000000 STEEM from victim to attacker" signed `(1,2)`;
  verification **ACCEPTED**; account COMPROMISED. Full run ≈1.7 s (build cached).
- The 7 measured peaks were exactly `(0,0)` and `(y1, 6·y1 mod 7)` for
  `y1 = 1..6` — the clean period-finding signature, with 219/256 shots informative.
- Robustness: recovery succeeded on every one of 8 seeds, covering the full key
  space `d ∈ 1..6`.
- Classical baseline (baby-step giant-step) solved the same toy key in ~4 steps
  (`≈√r`); at secp256k1 scale that is `2¹²⁸` steps — infeasible — which is why
  classical Steem is safe today.

**Scale caveat.** The attack ran on 9 qubits because `r = 7`. secp256k1's
`r ≈ 2²⁵⁶` would require on the order of a few thousand fault-tolerant logical
qubits and billions of gates: not executable on any machine in 2026, and not
simulable classically. The demo proves the attack is *complete and correct in
principle*; it does **not** imply real Steem keys can be broken today. Full
method, code, and captured output are in `docs/pq-migration/prototype/README.md`
and `RESULTS.txt`.
