# Threat model (spec 13.5)

Scope: the simulated ATLAS system in this repository. It is not a brokerage system and handles
no real money or client data; the data is synthetic.

**Assets.** Client holdings and cash records (account state, derived only from the ledger);
ledger integrity (`ledger.jsonl`, hash chain, signed checkpoints); approvals (Ed25519-signed,
single-use `ApprovalPayload`s in `signatures.jsonl`).

**Trust boundaries.** Agents propose; only the compliance gate signs approvals; only the
executor applies transactions; the independent verifier (`src/atlas/verifier`) imports only
`atlas.contracts` and itself (`tests/independent_verification/test_verifier_imports.py`) and
trusts none of the run code.

Each entry below names the attack, the control in the code, the test that exercises it, and the
risk that remains. Test paths are relative to `tests/`.

## 1. Faulty or malicious agent

| | |
|---|---|
| Attack | An agent proposes an unsuitable basket (concentration, rating below floor, excess tenor, prohibited class, short sale, oversized cash, sub-minimum ticket), proposes against a stale account version, or sends a message type it is not permitted to send. |
| Control | Agents only produce `TradeBasket` proposals. Every basket goes through the authoritative gate (25 rules, `compliance/engine.py`); an approval is minted only by `compliance.approvals.mint`, and the executor re-checks all 10 R05 conditions at execution time (`execution/validation.py`). The message bus rejects senders without permission for a message type. An exception in an agent's decision step fails closed: the account proposes nothing that session and an `INCIDENT` is written. |
| Tests | `adversarial/test_rogue_ablation.py` and `benchmarks/results/ablation.md`: 3,711 rogue baskets over 500 sessions, 0 executed with the gate, 3,283 that would have executed with a new rule breach in the gate-off sandbox. `integration/test_ws_d_orchestration.py::test_message_bus_rejects_unauthorized_sender`. `unit/test_decision_layer_regressions.py::test_step5_exception_fails_closed_with_incident`. `differential/test_compliance_differential.py` (gate against the clean-room reference). Z3: `formal/test_formal.py` (F1, F9 on the ratio-rule model). |
| Residual risk | The `ApprovedBasket` constructor guard is a Python convention, not a process boundary: code running in the main process can import the minting sentinel or the signer. The ablation does not inject baskets for another account or replayed baskets; those are covered by the R05 tests (section 3), not by the ablation. Z3 proves properties of the encoded model, not of the Python code. |

## 2. Malicious or wrong LLM output

| | |
|---|---|
| Attack | A language model parsing free-text client notes returns constraints that loosen the client's mandate (higher issuer limit, worse rating floor, removed exclusions) or values outside the schema. |
| Control | The default parser is `NullParser` (offline, no model). `RecordedParser` replays fixtures keyed by the SHA-256 of the notes. `LiveParser` raises unless explicitly enabled and given an API key. Parsed output is validated by the strict `ParsedConstraints` schema (bounded fields, extra fields forbidden). `merge_tighten` rejects the whole parse if any field loosens a limit and writes an `LLM_CONSTRAINT_LOOSENING` incident; exclusions can only be added (set union); an accepted update bumps `profile_version`. |
| Tests | `unit/test_llm_adapter.py`: loosening any one limit rejects the whole parse; a worse rating floor counts as loosening; tightening is applied with a new version; exclusions cannot be removed; out-of-range and extra fields are rejected; the live parser is off unless enabled. |
| Residual risk | A parse that *tightens* wrongly is accepted (it can only make the mandate stricter, which may cost return or force cures). The live parser path is a stub and is not exercised. |

## 3. Stale or replayed approval

| | |
|---|---|
| Attack | Reuse an approval for a second execution, execute it after the account or market moved, after a ruleset change, outside its validity window, at a worse price, with different legs, or with an edited payload. |
| Control | The approval binds account version, ruleset hash, snapshot id, legs, limit prices, validity window, reservations and a single-use nonce, and is Ed25519-signed. The executor checks, in order: payload hash, signature, legs, nonce unused, account version, ruleset hash, snapshot, validity window, reservations, limit price (`execution/validation.py`, R05 checks 1 to 10). Duplicate baskets are dropped by the idempotency registry. The verifier's V3 independently checks every approval's signature, payload hash and single use, and that every `TXN` is covered; V4 checks that each executed approval names the account version rebuilt from the ledger, the active ruleset and the session's snapshot. |
| Tests | `invariants/test_toctou_and_r05.py`: all 10 R05 failure codes and the duplicate-idempotency drop. `independent_verification/test_verifier.py::test_v3_detects_reused_approval`, `test_v3_detects_transaction_without_approval`, `test_v3_detects_altered_approval_signature`. |
| Residual risk | None found within the model; R05 is only as strong as the secrecy of the signing key (section 4). |

## 4. Operator who edits the ledger

| | |
|---|---|
| Attack | Alter, drop, reorder or insert ledger records; re-chain the hashes after an edit; forge or delete a checkpoint; edit a verdict; as an insider holding the key, re-sign an approval for an unsuitable basket; misreport a summary counter. |
| Control | SHA-256 hash chain from genesis (V1); Ed25519-signed checkpoints every 25 sessions, last record must be a signed checkpoint (V2); approval signatures and single use (V3); every executed basket must be bound to an `APPROVE` verdict whose pre-trade state equals the sweep and whose mode and decision re-derive (V7); passive breaches managed within the R25 window (V8); summary counters equal the recomputed counters (V12). The logical ledger hash excludes key material, so it is reproducible and can be published (`benchmarks/golden/sample_logical_hash.txt`). |
| Tests | `independent_verification/test_verifier.py`: altered, dropped and swapped records (V1); altered checkpoint signature, deleted last checkpoint, re-chained edit by an outsider (V2); altered approval signature, transaction without approval, reused approval (V3); insider-forged unsuitable approval, edited verdict, wrong mode (V7); undetected breach, breach kept past its window (V8); misreported counter (V12); stale account version, other ruleset, legs differing from the verdict (V4); fee that does not add up, balanced but wrong posting (V6); execution above its allocation, capacity differing from the snapshot, rewritten cursor (V9); edited quote, edited ruleset (V10); proposal on a later snapshot, event applied early, rating shown before publication (V11); missing evidence file fails closed. `integration/test_safety_counters.py`: a forged execution is counted. |
| Residual risk | **A process holding the signing key can sign anything.** An operator who rewrites the entire ledger and recomputes every hash and signature with the key is detectable only against an external trusted checkpoint or a published logical hash. V7 takes post-trade rule measures from the gate's recorded verdict, and V8 checks the recorded sweeps without re-running them. V5 rebuilds every account, checks every state hash and re-prices positions on fresh quotes, but takes the markdown of positions on stale or missing quotes from the `VALUATION` records. |

## 5. Corrupt or missing market data

| | |
|---|---|
| Attack | A missing quote, a stale price, an insane price, an instrument with inconsistent master data, or a rating not yet published at decision time. |
| Control | Instruments with inconsistent master data are quarantined at book load. Quotes pass sanity and freshness checks; stale prices are marked down per session up to a cap; missing prices are valued under the data-quality policy and make the affected rule components UNKNOWN. The gate rejects anything not PASS, so UNKNOWN blocks buys; a sell-only cure is still allowed. Agents see only ratings already published (`rating_available_session`). The verifier recomputes every snapshot hash (V10) and checks that no snapshot, event, proposal or approval uses a later fact (V11). |
| Tests | `unit/test_contracts_and_domain.py::test_instrument_and_book_quarantine_and_immutability`. `unit/test_data_quality.py::test_quote_sanity_and_freshness`, `test_stale_markdown_valuation_policy_and_cap`. `unit/test_domain_valuation_and_apply.py::test_value_account_fresh_stale_and_missing_policies`. `data_quality/test_compliance_data_quality.py::test_unknown_rating_allows_sell_cure_and_blocks_buy`. `independent_verification/test_verifier.py` V10 and V11 tamper tests. Z3 negative control `NC-F1-unknown` shows that treating UNKNOWN as PASS would break F1. |
| Residual risk | **Synthetic data is not market data.** Plausible but wrong prices that pass the sanity checks are accepted. |

## 6. Crashed process

| | |
|---|---|
| Attack (failure) | The process dies mid-session: a partially written ledger tail, a transaction appended but state not applied, or state applied but not durable. |
| Control | Ledger-first commit: the executor appends the `TXN`, fsyncs, then applies state, so state is always derivable from the ledger. On restart a torn tail is truncated back to the last signed checkpoint and a `WAL_RECOVERY` record is written; account state is rebuilt by replay. |
| Tests | `determinism/test_ledger_replay_and_recovery.py::test_ledger_recovery_torn_tail_and_replay_parity` (torn tail truncated, recovery record written, replayed state equals live state). `determinism/test_cli_logical_hash.py` (identical ledgers across worker counts and keys). |
| Residual risk | A crash at every one of the 12 session steps followed by `--resume` is not tested; only the torn-tail case is. The default `fsync_policy` is `per_batch`; durability under other policies is not tested. |

## Explicit residual risks (spec 13.5)

1. A process holding the signing key can sign anything.
2. An operator who rewrites the entire ledger and recomputes all hashes is detectable only
   against an external trusted checkpoint or a published logical hash.
3. Synthetic data is not market data.
