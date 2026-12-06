> Extracted from docs/ATLAS_IMPLEMENTATION_SPEC.md (Version 1.1).

## 8. System architecture

### 8.1 Session lifecycle (the contract; FROZEN order)

All steps run in the main process unless noted. Within a step every collection is processed in sorted order (D3).

| Step | Name | What happens | Ledger records |
|---|---|---|---|
| 0 | Open | Orchestrator opens the session with snapshot id and hash | `SESSION_OPEN` |
| 1 | Opening events | In order: ruleset activation, settlements due, coupons, maturities, recoveries, then external events (deposits, withdrawals, profile updates, instrument and rating events) sorted by `(event_session, type order, event_id)` | `RULESET_ACTIVATED`, `SETTLEMENT`, `COUPON`, `MATURITY`, `RECOVERY_PAYMENT`, `EVENT_APPLIED` |
| 2 | Availability update | Build the `AgentView` (facts with `available_session <= session`); apply data-fault events | `EVENT_APPLIED` |
| 3 | Mark to market | Value every account under the valuation policy (6.9); post `MARK` | `VALUATION` |
| 4 | Passive sweep | Evaluate hard state rules; update baselines; state machine transitions; timers (R25); open or update cases | `SWEEP`, `STATE_TRANSITION`, `CASE_OPENED`, `CASE_UPDATED` |
| 5 | Decisions (parallel per account) | Profiling, allocation (if triggered), risk, rebalancing or cure planning produce baskets; the main process collects results, sorts them and selects at most one basket per account (8.10) | `PROPOSAL` (with `selected` flag), `SOFT_ALERT` |
| 6 | Prefilter | Non-authoritative eligibility filter on selected baskets | `PREFILTER_DROP` |
| 7 | Liquidity clearing | Pro-rata clearing per `(instrument, side)` on the surviving baskets (8.4) | `LIQUIDITY_CLEARED` |
| 8 | Final gate | Authoritative evaluation of the exact allocated baskets, reservation, signed approval | `VERDICT`, `APPROVAL` |
| 9 | Prepare execution | Executor validates each approval (R05), computes candidate transactions on a copy-on-write overlay in `approval_id` order, checks accounting invariants | none |
| 10 | Durable commit | Append all `TXN` and `EXEC_REJECTED` records, fsync per policy, then apply them to live state through `projection.apply_record` and verify each `state_hash_after` | `TXN`, `EXEC_REJECTED` |
| 11 | Close | Reconcile (accounting identities, trial balance), write `SESSION_CLOSE`; every `checkpoint_every_sessions` (default 25) write a signed checkpoint | `SESSION_CLOSE`, `CHECKPOINT` |

### 8.2 Commit protocol and ledger (FROZEN)

**Single mutation path.** Live account state changes only through `ledger/projection.apply_record(state, record)`, the same function replay uses. The live run computes the records of a step on an overlay copy of the state by calling `apply_record`, then commits. Therefore live state always equals the replay of the ledger.

**Protocol for any state-mutating step (1, 3, 4, 10):**

1. Validate inputs (approval and current account state for step 10).
2. Build the complete records, including balanced accounting postings, on the overlay, **without** modifying committed state.
3. Validate compliance, cash and accounting invariants against the overlay result.
4. Serialize records canonically with their resulting `state_hash_after`.
5. Append to `ledger.jsonl`; flush; fsync according to `fsync_policy`.
6. Only after the durable append, apply the records to the live state via `apply_record`.
7. Assert each live `state_hash` equals the recorded `state_hash_after`; mismatch is an `InvariantViolation`.

`fsync_policy`: `every_record` (fsync after each record; used by crash tests), `per_batch` (one fsync per lifecycle step; used by `make run`), `none` (benchmarks only; reported as such).

**Prefix closure.** Because each record in a step was validated against the overlay containing the previous ones, any prefix of a step's records is itself a consistent state. A torn tail therefore never leaves an inconsistent state.

**Record envelope:** `{seq, session, type, payload, prev_hash, hash}`. `seq` is gap-free from 1. `hash = sha256(PREFIX_LEDGER || raw_prev_hash_32_bytes || canonical_bytes(record without "hash"))`; `prev_hash` and `hash` are lowercase hex in the file.

**Recovery.**

- On open: stream records, validate sequence and chain. A trailing partial line (no newline, invalid JSON, or hash mismatch **only** on the last record) is truncated and a `WAL_RECOVERY` record is appended. A defect anywhere else raises `LedgerCorrupt`.
- Crash recovery rule: truncate to the last `SESSION_CLOSE` and re-run the interrupted session. Determinism guarantees identical records. `atlas run --resume` implements this.
- Test: kill the process at every step of a session, resume, and assert the final logical ledger hash equals the uninterrupted run.

**Typed payloads (field names exact; `BigInt` serialized as decimal strings).**

| Type | Payload |
|---|---|
| `RUN_HEADER` | `schema_version:int, master_seed:int, config_hash:str, ruleset_hashes:{version:str}, instrument_book_hash:str, client_set_hash:str, calendar_hash:str, fsync_policy:str, num_sessions:int` (`key_id` and `public_key_hex` removed by ADR-0010; `schema_version` is 2) |
| `SESSION_OPEN` | `date:str, snapshot_id:str, snapshot_hash:str` |
| `EVENT_APPLIED` | `event:Event, account_id:str\|null, version_after:int\|null, state_hash_after:str\|null` |
| `RULESET_ACTIVATED` | `ruleset_id:str, version:int, ruleset_hash:str, baseline_changes:[{account_id, key, baseline:BigInt}], state_hash_after:{account_id:str}` |
| `SETTLEMENT` | `account_id, receivable_id, amount_paise:int, postings:[Posting], version_after:int, state_hash_after:str` |
| `COUPON`, `MATURITY`, `RECOVERY_PAYMENT` | `account_id, instrument_id, quantity:int, amount_paise:int, postings, version_after, state_hash_after` |
| `VALUATION` | `account_id, nav_paise:int, cash_paise:int, holdings_value_paise:int, receivables_paise:int, valuation_uncertain:bool, markdown_total_paise:int, positions:[{instrument_id, value_paise, carrying_value_paise_after}], mark_posting:Posting\|null, state_hash_after` |
| `SWEEP` | `account_id, state:str, origin:str\|null, failing:[str], unknown:[str], results:[RuleResult], state_hash_after` |
| `STATE_TRANSITION` | `account_id, from:str, to:str, origin:str\|null, reason:str` |
| `PROPOSAL` | `basket:TradeBasket, agent_trace:[str], selected:bool, drop_reason:str\|null` |
| `PREFILTER_DROP` | `basket_id, failing:[str]` |
| `LIQUIDITY_CLEARED` | `instrument_id, side, session_capacity_units:int, demands:[{account_id, basket_id, requested:int}], allocations:[{account_id, basket_id, allocated:int}], cursor_before:str, cursor_after:str` |
| `VERDICT` | `verdict:BasketVerdict, allocated_basket:TradeBasket` |
| `APPROVAL` | `payload:ApprovalPayload, payload_hash:str` |
| `TXN` | `approval_id, basket_id, account_id, legs:[{instrument_id, side, quantity, exec_price:str, gross_paise, penalty_paise, fee_paise, net_paise}], postings:[Posting], version_after:int, state_hash_after:str` |
| `EXEC_REJECTED` | `approval_id, basket_id, account_id, failed_check:str` |
| `SOFT_ALERT` | `account_id, rule_id, measure:BigInt, limit:BigInt, unit:str` |
| `CASE_OPENED`, `CASE_UPDATED` | `case:Case` |
| `SESSION_CLOSE` | `account_hashes:{account_id:str}, trial_balance:{debits:BigInt, credits:BigInt}, records_in_session:int` |
| `CHECKPOINT` | `through_seq:int, through_hash:str` (`key_id` removed by ADR-0010; it stays in `checkpoints.jsonl`) |
| `INCIDENT` | `kind:str, account_id:str\|null, details:str` |
| `WAL_RECOVERY` | `truncated_bytes:int, truncated_records:int` |

`Posting = {account_id, entries:[{name:str, side:"DR"\|"CR", amount_paise:int}]}`; debits equal credits within every posting.

### 8.3 Approvals and keys (FROZEN)

- **Minting capability.** `ApprovedBasket` can only be constructed by `compliance/approvals.mint(...)`; its constructor requires a module-private sentinel held only in that module. An AST test asserts that no other module constructs `ApprovedBasket`, and an import-graph test asserts that `agents/` cannot import `compliance.approvals`, `execution/`, `crypto/` or `ledger/writer.py`.
- **Keys.** The run key is an ephemeral Ed25519 key from OS entropy (`crypto/keys.py`); tests inject a fixed test key. It is **never** derived from the public seed, never written to disk or logged, and has no `repr`. `key_id = sha256(public_key_raw)[:16]` (hex). The gate holds the signer; the executor and verifier hold only the public key. The public key is written to `public_key.pem`; `key_id` is in `run_manifest.json` and every signature and checkpoint envelope. Neither is in the ledger chain (ADR-0010).
- **Signing.** Approval signature over `PREFIX_APPROVAL || canonical_bytes(payload)`; stored in `signatures.jsonl` as a `SignatureEnvelope`. Checkpoints are signed over `PREFIX_CHECKPOINT || canonical_bytes({"through_seq", "through_hash"})` and stored in `checkpoints.jsonl`.
- **Two hashes.** `logical_ledger_hash` = hash of the final ledger record (excludes signatures); `evidence_hash = sha256(logical_ledger_hash_bytes || sha256(signatures.jsonl bytes) || sha256(checkpoints.jsonl bytes))`. Determinism tests compare the logical hash across runs and workers; the evidence hash may differ between runs with different keys.
- **Executor validation order (R05)**, each failure maps to `EXEC_REJECTED.failed_check`: (1) signature verifies; (2) `payload_hash` matches; (3) payload legs equal the allocated basket; (4) nonce unused; (5) `account_version` equals the live version; (6) `ruleset_hash` equals the active ruleset; (7) `market_snapshot_id` equals the current snapshot; (8) `issued_session <= session <= expires_session`; (9) reservations exist, are unconsumed and cover each leg quantity; (10) execution price within each leg's `limit_price`.
- **Idempotency.** `idempotency_key` and nonce registries (`execution/idempotency.py`) are rebuilt from the ledger. A duplicate key writes an `INCIDENT` and is dropped.

### 8.4 Shared-liquidity clearing (`liquidity/`)

Inputs: surviving selected baskets after the prefilter. For each `(instrument, side)` with capacity `C` units from the snapshot:

1. Collect demands `q_i` from the legs, in account-id order. If `sum q_i <= C`, allocate every demand in full.
2. Otherwise, with `Q = sum q_i` and lot size `L`: `a_i = ((q_i * C // Q) // L) * L` (integer arithmetic).
3. Leftover `R = C - sum a_i`. Distribute whole lots to legs with `a_i + L <= q_i`, one lot per leg per pass, in **cursor order** (accounts sorted by id, rotated to start after the persisted cursor), repeating while `R >= L` and some leg can take a lot.
4. Zero any allocation whose value is below the instrument's minimum ticket (capacity freed this way is unused today).
5. Persist the cursor as the last account that received a leftover lot (unchanged if none). The cursor is per `(instrument, side)` and part of the clearing record and run state.
6. Build the allocated basket (legs with the new quantities; legs at zero dropped; a basket with no legs is void with reason `NO_ALLOCATION`). The gate evaluates the **allocated** basket.

Reservations (`R-{session}-{instrument}-{side}-{account}`) are created at approval and consumed at execution; unused capacity expires at session close. Tests: capacity is never exceeded, no double allocation, determinism, and fairness over repeated shortages (the leftover lots rotate across accounts within one lot of equal over a long run).

### 8.5 Executor, costs and settlement (`execution/`)

- Single writer. Approvals are processed in `approval_id` order.
- Execution price: `quantize6(dirty * (1 + half_spread_bps/10000))` for buys, `(1 - ...)` for sells, from the snapshot quote.
- Per leg: `gross = position_value(instrument, quantity, exec_price)`. FD sells: `penalty = gross - half_even(gross * (10000 - fd_premature_penalty_bps) / 10000)`; `after_penalty = gross - penalty`. `fee = half_even(after_penalty * fee_bps / 10000)` (for buys the fee is on `gross`). Buys: `cash -= gross + fee`. Sells: receivable `net = after_penalty - fee` due at `session + settlement_lag(class)` (plus any `SETTLEMENT_DELAYED`).
- `fee_bps` and settlement lags come from `configs/costs_liquidity.yaml`; the spread comes only from the quote.
- A basket executes atomically or not at all. Any validation failure produces `EXEC_REJECTED`, no state change, and an `ExecutionReported` message.

### 8.6 Agents (`agents/`)

Every agent is a pure function of its inputs (immutable account snapshot, `AgentView`, constraint set, config, seed streams) and returns messages with a rationale trace. Agents never see the signing key, the ledger writer or hidden state.

| Agent | Inputs | Output | Logic |
|---|---|---|---|
| Profiling | active profile, pending notes | `ConstraintSetPublished` | Resolve effective limits (stricter of client and global), derive objective weights from risk tier and horizon, run the optional parser; extracted constraints can only tighten (`merge_tighten`) |
| Allocation | constraint set, account, view, scenarios | `TargetPortfolioProposed` | CVaR LP (8.7) when triggered; heuristic fallback on solver failure; never runs in cure mode |
| Risk | account, view, scenarios | `RiskAssessmentPublished`, soft results | Utilization per ratio component, DV01, scenario CVaR in integer bps (`ceil`), liquidity coverage; emits trigger codes |
| Rebalancing | target, account, view, headroom | `TradeBasketProposed` | Convert targets to lot quantities with a no-trade band (default 200 bps per instrument), size buys with `max_buy_quantity`, limit buys to cash available now, sells first, one basket. For `cvar` and `mean_variance`, reserve cash for announced withdrawals due in the next 3 sessions and add fast-settling SELL legs if cash is short (ADR-0011) |
| Cure planner | account in cure mode, view | `TradeBasketProposed` (CURE or EXIT) | Deterministic greedy: choose SELL legs from components with `v_c > 0` (largest contribution first, ties by instrument id), size to available sell capacity, verify with the gate's dry-run against criterion 6.4, return the best basket; no basket satisfying the criterion for `infeasible_after_sessions` consecutive sessions means INFEASIBLE |
| Escalation (service) | cases | `CaseOpened` / `CaseUpdated` | 8.10 |

### 8.7 Optimizer (`optimization/`)

**Scenario matrix.** `S = 300` scenarios over horizon `H = 21` sessions, generated once per decision session from stream `("opt", "scenarios", session)` and shared by all accounts that day. The agent does not observe the true regime; it uses an assumed mixture of regimes (`assumed_regime_mix` in `optimizer.yaml`) for yield, spread, equity and gold shocks and for default probabilities. Per-instrument scenario return `r_{s,j} = carry_j * H/252 - D_j * dy_s - SD_j * dspread_s(rating_j) - 1[default_s,j] * LGD + equity_or_gold_shock_s,j` (rates and spreads in return units). Defaults and recoveries are inside the scenarios, so expected return is the scenario mean and **no separate expected-credit-loss deduction is made** (avoiding double counting with CVaR).

**LP** (HiGHS). Variables: `w_j >= 0` (share of NAV per eligible instrument), `w_cash`, `z` (free), `u_s >= 0`, `d_j^+, d_j^- >= 0`. Constraints (all linear; limits tightened by `safety_margin_bps`, default 1% of the limit, caps scaled down and floors scaled up):

- `sum_j w_j + w_cash = 1`; `w_j - w0_j = d_j^+ - d_j^-`.
- Eligibility: `w_j` exists only for instruments passing R04, R06 to R10, R23 for this account.
- Exposure caps: per instrument, per issuer, per sector, growth, low-rated, illiquid (R11 to R15, R18).
- Liquid buffer and coverage: `w_cash + sum_{tier<=2} w_j (1 - h_tier) >= max(min_liquid, OBL/NAV)` (R16, R17).
- Duration: `sum_j w_j * dur_j <= max_dur` (R20).
- CVaR epigraph: `u_s >= -sum_j w_j r_{s,j} - z` for all `s`.

Objective (maximize): `sum_j mu_j w_j - lambda * (z + 1/((1-alpha) S) * sum_s u_s) - sum_j c_j (d_j^+ + d_j^-) - eta * sum_j illiquidity_j w_j`, with `mu_j` the scenario mean, `alpha = 0.95`, `lambda` by risk tier (tier 1: 8.0, 2: 6.0, 3: 4.0, 4: 3.0, 5: 2.0, 6: 1.5), `c_j` the round-trip cost fraction (fee plus half-spread), `eta` from the config. **Hard rules are constraints, never penalties.** The LP output is advisory: it is rounded and re-verified by the gate.

**Solver settings (D7).** `highspy` with `solver=simplex`, `simplex_strategy=1` (serial dual), `threads=1`, `random_seed=0`, `presolve=on`, primal and dual feasibility tolerances `1e-9`, no output. If the status is not optimal, use the heuristic baseline and record `solver_status` in the proposal trace. Fallback: `scipy.optimize.linprog(method="highs-ds")`.

**Rounding (`rounding.py`).** `target_value_j = floor(w_j * NAV)` paise; target quantity `= floor(target_value_j / unit_value_j / lot) * lot`; deltas per instrument; deterministic and integer after the float stage.

**Triggers (`triggers.py`).** Scheduled every `rebalance_every_sessions = 21`, staggered by `account_index % 21`; plus `PROFILE_UPDATED`, ruleset announcement or activation, `RATING_CHANGED` or default on a held issuer, inflow of at least 5% of NAV, drift of at least 200 bps from target, utilization at or above `at_risk_bps`, an R21 breach, and settlement of cash needed for a pending purpose.

**Baselines (`baselines.py`).** (a) Heuristic: archetype policy mix over asset classes (config) spread equally within class over eligible instruments, water-filled to respect caps. (b) Mean-variance: maximize `mu'w - (gamma/2) w'Sigma w` with Ledoit–Wolf shrinkage (identity target, implemented in numpy and cross-checked against a reference in tests) under the same linear constraints, solved with `scipy.optimize.minimize(method="SLSQP")`; falls back to (a) on failure. (c) Static: initial policy portfolio held, never rebalanced. All variants submit through the same gate.

### 8.8 Accounting (`accounting/`)

Chart of accounts per client: assets `CASH`, `HOLDINGS_MV`, `RECEIVABLES` (debit-normal); `FEES_EXPENSE` (debit-normal); `CLIENT_CAPITAL`, `PNL` (credit-normal). Balances are stored in the normal direction. `NAV = CASH + HOLDINGS_MV + RECEIVABLES = CLIENT_CAPITAL + PNL - FEES_EXPENSE`.

| Event | Postings |
|---|---|
| Deposit | DR CASH, CR CLIENT_CAPITAL |
| Withdrawal | DR CLIENT_CAPITAL, CR CASH |
| Buy | DR HOLDINGS_MV (`gross`), DR FEES_EXPENSE (`fee`), CR CASH (`gross + fee`) |
| Sell | DR RECEIVABLES (`net`), DR FEES_EXPENSE (`fee + penalty`), CR HOLDINGS_MV (carrying value of units sold), CR or DR PNL (`gross - carrying`) |
| Settlement | DR CASH, CR RECEIVABLES |
| Coupon | DR CASH, CR HOLDINGS_MV (coupon amount; dirty values drop by the coupon) |
| Maturity | DR CASH (principal plus final coupon), CR HOLDINGS_MV (carrying), CR or DR PNL (difference) |
| Default | DR PNL (loss), CR HOLDINGS_MV (to the recovery mark) |
| Recovery payment | DR CASH, CR HOLDINGS_MV |
| Mark | DR HOLDINGS_MV, CR PNL for a gain; the reverse for a loss. Amount is `sum(V_i now) - HOLDINGS_MV` |

Sell postings balance: debits `net + fee + penalty` equal credits `carrying + (gross - carrying)`; in terms of the formulas in 8.5, `gross = net + fee + penalty`. Position-level `carrying_value_paise` is updated per position by marks; `sum(carrying) = HOLDINGS_MV`.

**Identities checked at every session close and every TXN (`reconciliation.py`):** I1 trial balance (debit-normal sum equals credit-normal sum); I2 `CASH + HOLDINGS_MV + RECEIVABLES` from the journal equals `cash + sum(V_i) + RECV` from positions; I3 `NAV = CLIENT_CAPITAL + PNL - FEES_EXPENSE`; I4 cash `>= 0`; I5 every holding `>= 0`; I6 `sum(position carrying) = HOLDINGS_MV`; I7 every receivable `>= 0`. A failure is an `InvariantViolation`.

`domain/valuation.py` applies the valuation policy of 6.9 and returns a `ValuationSnapshot` (position values, markdown total, `valuation_uncertain`, NAV, `NAV_upper`); `domain/apply.py` holds the pure state-application functions used by `ledger/projection.py`.

### 8.9 Concurrency (D8)

- Step 5 only is parallel: `orchestration/parallel.py` uses a `spawn` process pool; each task receives an immutable snapshot of one account, the `AgentView`, scenario matrix and config, and returns baskets and messages. Accounts are split into contiguous sorted chunks; results are merged and sorted by account id before use.
- Steps 0 to 4 and 6 to 11 run in the main process. The ledger writer, executor and gate are single-threaded.
- `--workers 1` uses the same code path serially. `--workers N` must produce the same logical ledger hash.
- Per-account processing is isolated: a task sees only its own account, so cross-account leakage is structurally impossible; tests also attempt to cross-reference accounts.

### 8.10 Message bus, basket selection, escalation, LLM adapter

- **Bus** (`messaging/bus.py`): in-process, synchronous, deterministic publication order. `publish(msg)` checks `ALLOWED_SENDERS[(role, type)]` and for `TradeBasketProposed` also the purpose in `payload["basket"]["purpose"]`. Violations raise `UnauthorizedMessage` and write an `INCIDENT`. The `ORCHESTRATOR` role exists for traces and `INCIDENT` records and sends no domain messages. `message_id = MSG-{session:04d}-{role}-{n:05d}` with `n` assigned per `(session, role)` in publication order.
- **Payloads:** `ConstraintSetPublished {constraint_set}`; `TargetPortfolioProposed {weights_bps:{instrument_id|"CASH":int}, objective:str, solver_status:str, trigger_codes:[str]}`; `RiskAssessmentPublished {nav_paise, utilization_bps:{"rule|key":int}, dv01_paise, cvar_bps, triggers:[str], soft_results:[RuleResult]}`; `TradeBasketProposed {basket}`; `HeadroomResponse {instrument_id, side, max_quantity, account_version, snapshot_id}`; `ApprovalDecisionMade {basket_id, decision, evidence_hash, approval_id|null}`; `ExecutionReported {basket_id, approval_id, status, reason|null, state_hash_after|null}`; `CaseOpened`/`CaseUpdated {case}`.
- **One basket per account per session.** The orchestrator selects, per account, by purpose priority `CURE > EXIT > RAISE_CASH > REBALANCE > DEPLOY_CASH`, ties by `basket_id`. Others are recorded as `PROPOSAL` with `selected=false`. This prevents self-induced stale approvals.
- **Cases** (`escalation/`): `Case {case_id, account_id, type, opened_session, status, components:[str], evidence:{state_hash, nav_paise, attempted_basket_ids:[str], notes:[str]}, updates:[int]}` with `type` in `INFEASIBLE_CURE, UNRESOLVED_BREACH, DATA_QUALITY, OBJECTIVE_UNATTAINABLE, EXIT_OVERDUE, INCIDENT`. The service opens, updates and resolves cases and writes the ledger records and `cases.jsonl`.
- **LLM adapter** (`agents/llm_adapter.py`): `ProfileParser` protocol; `NullParser` (default, returns nothing), `RecordedParser` (looks up `sha256(notes)` in `datasets/synthetic/llm_fixtures/`), `LiveParser` (only with `--live-llm` and an API key; never used by `make run`). Parsed output is validated against a pydantic schema; `merge_tighten(profile, parsed)` applies it only if every changed field is stricter or equal (smaller rating ordinal, smaller cap, larger floor, union of exclusions); otherwise the whole result is rejected and an `INCIDENT` is written. An accepted result creates profile `version + 1` through a `PROFILE_UPDATED` event whose payload carries `source`, `parser_id`, `input_hash` and `result_hash`.

### 8.11 Performance budgets (targets, measured and reported)

Sample run (50 clients, about 500 sessions): `atlas run` at most 90 s and `atlas verify` at most 20 s on a 4-vCPU container; gate p99 at most 5 ms per basket; sweep average at most 0.5 ms per account-session; median LP solve at most 50 ms and at most 3,000 solves per run; ledger at most 150 MB; report at most 15 MB.

---
