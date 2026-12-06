> Extracted from docs/ATLAS_IMPLEMENTATION_SPEC.md (Version 1.1).

## Implementation status of the independent verifier (2026-12-06)

This section records what `atlas verify` actually checks. It takes precedence over the plan
text below wherever they differ. Source: `src/atlas/verifier/`; tamper tests:
`tests/independent_verification/test_verifier.py`. V4 and V9 to V11 are in
`src/atlas/verifier/evidence_checks.py`; `market_snapshots.jsonl` is a required evidence file.

| Check | Status | What is actually verified | Tamper tests |
|---|---|---|---|
| V1 | Implemented | Gap-free sequence, `prev_hash` linkage, every record hash recomputed with the verifier's own canonical encoder | altered, dropped and swapped records |
| V2 | Implemented | `run_manifest.key_id == sha256(public_key)[:16]`; every `CHECKPOINT` record has a matching `checkpoints.jsonl` entry; each Ed25519 signature verifies (verifier-owned wrapper over `cryptography`); `through_hash` equals the chain hash at `through_seq`; the last ledger record is a checkpoint covering the tail | altered signature, deleted last checkpoint, re-chained edit without the key |
| V3 | Implemented | Each `APPROVAL`: unique id and nonce, `payload_hash` recomputed, envelope present with the run `key_id`, signature valid, recorded in its issued session. Each `TXN`: a valid prior approval for the same account and basket, single use, executed inside `issued..expires`, legs equal the approved legs, execution price within the limit price. Recomputes `unauthorized_executions` | altered approval signature, TXN without approval, reused approval |
| V4 | Implemented (scoped) | For every `TXN`: the approval names the same account and basket; its legs equal the `VERDICT`'s allocated basket in instrument, side and quantity; its limit price is never looser than the basket's (the gate binds the approval to its modelled execution price, so the two are not equal); `account_version` equals the account's version rebuilt from the `version_after` fields of earlier records (start 1); `version_after = account_version + 1`; `ruleset_hash` is the ruleset active in that session (`rules.json`, `RULESET_ACTIVATED`); `market_snapshot_id` is that session's `SESSION_OPEN` snapshot | insider re-signs an approval with a stale account version; with another ruleset's hash; verdict legs differ from the approval |
| V5 | Implemented (scoped) | `state_reconstruction.py`. Every account rebuilt from `initial_state.json` (opening state checked against `initial_hashes`) by applying, in ledger order, `EVENT_APPLIED` (deposits, withdrawals, profile updates, settlement delays), `RULESET_ACTIVATED` (grandfather baselines), `SWEEP` (compliance state, streak, baseline decay), `STATE_TRANSITION`, `TXN` (positions, carrying value, cash, receivables with their settlement lag), `SETTLEMENT`, `COUPON`, `MATURITY`, `RECOVERY_PAYMENT` and `VALUATION`, with the verifier's own account model and hash. Compares every recorded `state_hash_after` and `version_after`, the activation hashes and each `SESSION_CLOSE` account hash and trial balance. A settlement must name a receivable the account holds, for its exact amount; a sell needs the position; a valuation's cash, receivables and set of positions must equal the rebuilt ones, and its holdings value the sum of its positions. Re-pricing: every position whose quote in that session's published snapshot is `FRESH` and priced that session is re-valued from the rebuilt quantity and the dirty price (the formula V6 uses); value and new carrying value must match (34,248 position valuations on the sample); a valuation whose positions were all re-priced must report no markdown and no uncertainty. Coupon and maturity cash recomputed: quantity equal to the rebuilt holding, times `half_even(face * rate / frequency)`, plus face value at maturity (121 payments on the sample). A record type V5 does not rebuild that carries a state hash is a failure, not a skip. Identities I1 to I7 checked on the rebuilt journal and state at every close; with re-pricing, I6 also pins each mark posting. **Not verified:** positions valued on a stale, missing or invalid quote (their markdown follows the data-quality policy and is taken from the record; no shipped run has one), recovery payments, and whether a coupon or maturity was due in its session | settlement amount edited with both posting legs; dropped settlement (V6 passes); valuation with 1 paisa of invented cash and NAV; valuation of a position not held; edited `SESSION_CLOSE` hash; edited `TXN` state hash; sell of more than held; edited opening balance; position marked 1 paisa off the published price with holdings and NAV adjusted; markdown reported on a fully fresh valuation; coupon raised by 1 paisa with both posting legs; a state hash on a record type V5 does not rebuild; malformed opening state fails closed |
| V6 | Implemented (scoped) | Every posting balances (I1; the record contract already rejects an unbalanced posting when the ledger is read). Each `TXN` leg: gross recomputed from quantity and execution price (verifier-owned valuation formula), `net = gross + fee` for buys and `net = gross - fee - penalty` for sells. `TXN` postings re-derived from the legs: holdings debit equals buy gross, cash credit equals buy net, receivables debit equals sell net, fees debit equals fees plus penalties, P&L equals sell gross minus the carrying value credited to holdings. Each settlement posts its amount, once per receivable. I7 on the journal: receivables never negative. I2 to I6 are checked by V5 on the rebuilt state, which also covers the cash movements of events (recorded without postings). **Not verified:** the fee schedule | fee that does not add up; balanced but wrong `TXN` posting; unbalanced settlement (rejected when the ledger is read) |
| V7 | Implemented (scoped) | For every executed basket: approving verdict bound to the signed approval through a recomputed evidence hash; pre-trade components equal the same-session sweep; mode re-derived (R24); decision re-derived from the recorded components with verifier-owned normal-mode and 6.4 cure-criterion logic; component self-consistency. Recomputes `executed_unsuitable_trades`. **Not verified:** the post-trade rule measures themselves (exposures, NAV, liquid amount) are taken from the gate's verdict; V5 rebuilds the state but the rules are not re-run on it. Measure correctness is covered by the differential tests (engine versus `compliance/reference.py`), not by the verifier | insider with the run key forges an approval whose post-trade state breaches R14 (V1 to V3 pass, V7 fails); verdict edited without re-signing; wrong mode |
| V8 | Implemented (scoped) | From recorded `SWEEP` results (the sweep is not re-run on the V5 state): a sweep with failing or unknown components leaves the account in a breach state in the same session; episodes stay un-escalated no longer than the R25 deadline, recomputed by the verifier from `rules.json`, the versioned profiles and the episode origin; every `ESCALATED` sweep has a case record in the same session. Recomputes `unmanaged_passive_breaches` and `passive_breach_sessions` | breach not detected; breach kept past a 1-session window |
| V9 | Implemented | Every `LIQUIDITY_CLEARED` record recomputed with the verifier's own copy of the 8.4 algorithm: at most one clearing per (instrument, side, session); capacity equals the snapshot quote's (zero unless ACTIVE, FRESH and priced); `cursor_before` equals the previous `cursor_after` for that (instrument, side); pro-rata shares rounded down to the lot, leftover lots by cursor rotation, and `cursor_after` recomputed; total within capacity; an allocation may differ from the recomputation only by being zeroed below the minimum ticket at the half-spread execution price (the whole-position sell exemption needs holdings, so below the ticket both outcomes are accepted); every executed leg was cleared and is within its allocation. The 500-session sample has 39 over-capacity clearings and 53 cursor moves | execution above its allocation; capacity that differs from the snapshot; rewritten cursor; differential test against production clearing on 400 seeded cases, and a one-lot shift between accounts is caught |
| V10 | Implemented (scoped) | Every snapshot in `market_snapshots.jsonl` hashes (verifier-owned canonical JSON) to its `snapshot_hash`, one per session, equal to the session's `SESSION_OPEN` id, hash and date; every ruleset in `rules.json` hashes to its recorded hash, and those equal the `RUN_HEADER` hashes; every activated ruleset is one of them. **Not verified:** that the published quotes follow from the hidden market path (V5 checks that valuations on fresh quotes used them) | edited quote; edited ruleset |
| V11 | Implemented (scoped) | Every quote's `price_as_of_session` and `rating_available_session` are at most its snapshot's session; every `EVENT_APPLIED` event has `available_session` at most the record's session; every `PROPOSAL` is based on its own session's snapshot and on no later account version than the one rebuilt at that point; every `APPROVAL` is issued in its record's session for that session's snapshot. **Not verified:** what an agent read inside its decision step (only what it recorded) | proposal based on a later snapshot; event applied before it was available; resealed snapshot showing a rating before publication |
| V12 | Implemented | Manifest logical hash equals the ledger tail; `summary.json` counters (`unauthorized_executions`, `executed_unsuitable_trades`, `unmanaged_passive_breaches`, `passive_breach_sessions`, `escalated_accounts`, `infeasible_accounts`) and `ledger_records` equal the verifier's recomputation | misreported counter |

The run computes the same safety counters itself from its records
(`src/atlas/orchestration/counters.py`, production helpers); the verifier recomputes them with its
own code, and V12 fails if they differ. Neither module imports the other. An AST test
(`tests/independent_verification/test_verifier_imports.py`) asserts that `atlas.verifier` imports
nothing from `atlas` except `atlas.contracts` and itself.

## 9. Verification plan

The purpose is to produce evidence, not just passing tests. Every item below produces an artifact that is committed or printed by a command in `Makefile`.

### 9.1 Formal verification with Z3 (`formal/`, `tests/formal/`)

**Scope (stated honestly).** Z3 proves properties of the *encoded rule model*. It does not prove the Python code. Three linked layers carry the guarantee: Z3 proofs of the model, the independent reference implementation (9.2), and differential and adversarial tests that tie the model to the code (9.4).

**Encoding.** Quantities are Z3 bit-vectors of 128 bits with explicit bounds (paise values at most `2^62`, bps at most `10_000`, durations at most `2^20`) so that products such as `10_000 * E` and `limit_bps * N` cannot overflow; each proof asserts the bounds as preconditions. This keeps the problem decidable (no unbounded nonlinear integer arithmetic).

**Properties proved** (each must return `unsat` for the negation; solver time is recorded):

| ID | Property |
|---|---|
| F1 | For every ratio rule among R11 to R15 and R18, if the gate's normal-mode accept predicate holds on the candidate state then `10000*E <= L*N` holds |
| F2 | R16: normal-mode acceptance implies `10000*liquid >= L*N` |
| F3 | R02 and R01: acceptance implies `cash' >= 0` and holdings `>= 0` |
| F4 | R20: acceptance implies `DURNUM <= max_dur * N` |
| F5 | Cure criterion safety: if the criterion (6.4) holds then no component's effective violation increases and at least one violated component strictly decreases |
| F6 | Cure criterion cannot be satisfied by netting: for any two components, a decrease in one never permits an increase in the other |
| F7 | Grandfather baseline: effective violation never exceeds the previous baseline plus zero (baseline ratchets down only) |
| F8 | Sell-only restriction: if any component of `S` is UNKNOWN, the cure criterion implies the basket contains no BUY leg |
| F9 | Exact comparison: the integer cross-multiplication form is equivalent to the mathematical ratio comparison for all bounded inputs |

**Negative controls** (`negative_controls.py`): for each property, a deliberately mutated model (flip `<=` to `<`, drop a clause, change a constant) must produce `sat` with a counterexample. A proof suite whose negative controls do not fail is itself failing.

**Infeasibility cores** (`infeasibility.py`): for onboarding (rule-level) infeasibility, encode the client's hard constraints and ask for any compliant non-cash portfolio over the instrument attributes; on `unsat`, report an unsat core as *a sufficient conflicting subset of constraints, not necessarily the unique or smallest explanation*. Market-capacity infeasibility is out of scope for Z3.

**Conformance** (`conformance.py`): for sampled states, the Z3 model evaluated at concrete values must equal the production engine and the reference verdict.

Run with `make prove`; results in `benchmarks/results/formal_report.json`.

### 9.2 Independent reference and differential testing

- `compliance/reference.py` (WS-B2) implements R01 to R20, R23 and R24 in the simplest scalar style, directly from sections 5 and 6, without reading the production engine.
- `verifier/independent_compliance.py` (WS-E) is a third implementation derived from the ledger formats.
- `tests/differential/` generates random valid states (clients, instruments, positions, baskets) with Hypothesis and asserts identical results for the engine, the reference and the verifier on: status per component, violation values, mode selection and the final verdict. Comparisons are exact.
- Profiles: `ci` (200 examples, derandomized) in `make test`; `deep` (5,000) in `make test-full`. Generators must hit boundaries: values exactly at, one paisa below and one paisa above each limit; zero and tiny NAV; unrated and stale data.

### 9.3 Independent verifier (`atlas verify results/`)

Inputs: the evidence package of 5.12. It imports nothing from `compliance/`, `accounting/`, `execution/`, `liquidity/`, `simulation/` or `agents/`; an AST import test enforces this. Shared data models are allowed from `contracts/` only. It has its own canonical encoder and hasher (`independent_canonical.py`).

| Check | What is verified |
|---|---|
| V1 | Ledger chain: sequence gap-free, `prev_hash` linkage, every record hash recomputed |
| V2 | Checkpoints: signatures valid under the public key, `through_hash` equals the recomputed chain hash at `through_seq` |
| V3 | Approvals: each `APPROVAL` has a valid signature envelope; `payload_hash` recomputed; every `TXN` references an approval; nonce unique; approval issued and executed in the allowed sessions |
| V4 | Binding: approval legs equal the allocated basket; `account_version`, ruleset hash and snapshot id match the state and run at execution |
| V5 | State reconstruction: rebuild every account from `initial_state.json` by applying `EVENT_APPLIED`, `SETTLEMENT`, `COUPON`, `MATURITY`, `RECOVERY_PAYMENT`, `VALUATION` and `TXN` with the verifier's own valuation and execution arithmetic; compare each recorded `state_hash_after` and each `SESSION_CLOSE` hash |
| V6 | Accounting: re-derive postings for every `TXN`; identities I1 to I7 at each close |
| V7 | Compliance: for every executed basket re-evaluate hard rules (verifier implementation) on the candidate state: executed baskets must satisfy normal mode or the cure criterion; counters `executed_unsuitable_trades` and `unauthorized_executions` are recomputed |
| V8 | Passive breaches: re-run the sweep per session; every breach must have been detected in the same session and be cured or escalated within the window (`unmanaged_passive_breaches`) |
| V9 | Liquidity: `sum(allocated) <= capacity` per `(instrument, side, session)`; allocations equal a recomputation of the clearing algorithm; the cursor sequence is consistent |
| V10 | Market consistency: quotes referenced by each session match `snapshot_hash`; `rules.json` hashes match |
| V11 | Look-ahead: no decision record references a fact with `available_session` later than its session |
| V12 | Summary consistency: counters and key totals in `summary.json` equal recomputed values |

Output: a `VerificationReport` (JSON and printed text) with PASS/FAIL per check, counts, and the first failing record with its sequence number. Exit code 0 only if all checks pass. Tamper tests alter a record, drop a record, swap two records, alter a signature, alter a snapshot and delete the last checkpoint; each must fail the correct check.

The verifier trusts the market snapshot as an *input* (it recomputes valuation from quoted prices, not pricing from yields); pricing correctness is covered by pricing fixtures.

### 9.4 Adaptive adversary, rogue agents, boundary and malformed inputs

- **Rogue agents** (`adversarial/rogue_agents.py`): replace the allocator and rebalancer with agents that deliberately propose: excess issuer exposure, short sales, prohibited classes and issuers, ratings below floor, excess tenor and duration, sub-minimum tickets, oversized cash use, duplicate and replayed baskets, baskets for another account, stale versions. Run the full simulation with the gate **enabled and disabled** (the unconstrained sandbox in `evaluation/unconstrained_sandbox.py`, never connected to the production executor). Report actual counts: rogue proposals, rejections by rule, and executed violations in each mode. If the gate-on count is not zero the run fails; if the gate-off count is zero the experiment is invalid and must be investigated.
- **Adaptive attack search** (`attack_generator.py`): Hypothesis strategies generate `(account state, instrument table, basket)`; the objective passed to `hypothesis.target()` is the utilization of the most-binding hard component among baskets the gate **accepts**, steering the search toward the boundary; the oracle is the reference implementation, and any accepted basket the oracle rejects is a counterexample. Record number of attacks, examples run, runtime and findings.
- **Planted bugs** (`mutants.py`): a catalogue of defects (flipped comparison in R12, dropped R08 check, ignored version in R05, allowed negative quantity, skipped NAV reconciliation, off-by-one in lot size, cure criterion using sums). The attack search and the test suite are run against each; the report lists time-to-find and which test killed each, so "zero findings on the real gate" is meaningful.
- **Boundary and malformed inputs** (`fuzz_inputs.py`): exactly at limit, one paisa either side, zero NAV, tiny NAV, negative and zero quantities, NaN-like strings, missing prices, invalid instrument ids, invalid ratings, invalid dates, over-long baskets.

### 9.5 Mutation testing (`adversarial/mutation_runner.py`)

An AST-based runner (no external mutation tool) copies `src/atlas` once per worker, applies one mutation per run, and runs the targeted tests for that module (rule modules: unit, differential, data-quality, rule-change and `tests/mutation/` tests; `liquidity/pro_rata.py`: liquidity clearing, V9 differential and `tests/mutation/test_cure_and_pro_rata.py`; `accounting/*`: the accounting property tests and `tests/mutation/test_accounting_ledger.py`; `ledger/*`: the ledger replay and recovery tests and `tests/mutation/test_accounting_ledger.py`; `execution/validation.py`: the R05 invariant, approval crypto and `tests/mutation/test_r05_order.py` tests). A test failure, collection error or timeout counts as killed. Operators: `<=`/`<`/`>=`/`>` and `==`/`!=` swaps, `+`/`-` swaps, `and`/`or` swaps, removal of one conjunct, integer constant plus or minus one, and return-PASS (a BREACH or UNKNOWN status, or a returned R05 failure code, replaced by a pass). Implemented targets: the twenty-one modules `compliance/rules/{eligibility,exposure,lifecycle,liquidity,risk,trade}_rules.py`, `compliance/rules/registry.py`, `compliance/cure_validation.py`, `liquidity/pro_rata.py`, `execution/validation.py`, `accounting/{postings,reconciliation,journal,nav}.py` `ledger/{records,reader,recovery,writer,checkpoints,replay}.py` and `core/money.py`. Not targeted: `ledger/projection.py` (pure delegation to `domain/apply.py`) and `domain/apply.py` itself. Survivors are reviewed and either killed with a new test or recorded in the runner's `EQUIVALENT` table with a one-line justification. Report: `benchmarks/results/mutation_report.json` with score `killed / (total - equivalent - errors)`. Result: 1,049 mutants: 874 killed, 0 survived, 0 timeouts, 175 equivalent (114 marked by a structural rule: a constant passed as `violation=` to `make_result` with a literal PASS or UNKNOWN status, which `make_result` zeroes; 61 reviewed by hand, each with its reason in the runner). Adjusted score 874/874 = 100 % on every module; raw score killed/total = 83.3 %. `--audit-equivalent` reruns all 175 labelled mutants with the labels ignored: none is killed (`benchmarks/results/mutation_equivalence_audit.json`). Equivalence cannot be proved by running tests; the audit only shows no label is contradicted by the current tests.

### 9.6 Approval and TOCTOU tests (`tests/invariants/`, `tests/adversarial/`)

Executor rejects each of: account version changed after approval, snapshot changed, execution price outside limit, reservation expired or consumed, ruleset changed, approval expired, approval replayed, quantity or instrument modified after signing, signature altered, two approvals competing for the same capacity, forged `ApprovedBasket` constructed outside the minting module.

### 9.7 Accounting property tests (`tests/property/`)

Random event sequences (deposits, withdrawals, buys, sells, settlements, coupons, maturities, defaults, recoveries, marks) preserve I1 to I7; no duplicate settlement; coupon amounts equal `half_even(quantity * face * rate / f)`; maturity and default handling match the posting table; failed baskets roll back everything; money arithmetic round-trips.

### 9.8 Determinism, replay and crash tests (`tests/determinism/`)

- **State replay:** applying the ledger to the initial state reproduces every `state_hash` and the final accounts without calling agents, the optimizer or an LLM.
- **Decision replay:** with recorded inputs (snapshots, events, scenario matrices, seeds) agents reproduce the recorded proposals and verdicts.
- **Repeatability:** three runs with the same seed give the same logical ledger hash.
- **Workers:** `--workers 1` and `--workers N` give the same logical ledger hash.
- **Crash and resume:** kill at each lifecycle step, resume, and compare the final logical hash to an uninterrupted run (9.3 of the protocol).
- **Golden hash:** the sample run's logical hash is committed in `benchmarks/golden/` and checked inside the pinned image (`docker_golden` marker; skipped outside it).
- **No look-ahead:** 7.11.

### 9.9 Out-of-sample and generalization (`tests/out_of_sample/`)

Run the full pipeline on `datasets/evaluation/out_of_sample/` (new ids, new archetype, different sizes, parameters and scenarios) and assert G1 to G8 and `atlas verify` PASS. `test_no_hardcoded_ids.py` greps `src/` for every id in all dataset files and fails on any hit. Inputs load only through validated schemas.

### 9.10 Multi-account isolation and fairness (`tests/multi_account/`)

One account's cash cannot fund another's purchase; one account's holdings cannot satisfy another's sale; profiles and constraint sets do not leak (mutating account A's inputs never changes account B's baskets in a controlled test); shared capacity is never double allocated; fairness over repeated shortages (each contending account's cumulative leftover lots stay within one lot of each other over a long run, including mixed lot sizes and minimum tickets).

### 9.11 Rule-change tests (`tests/rule_changes/`)

Announcement then effective date: pre-effective purchase block; activation changes the ruleset hash; stale approvals rejected; `GRANDFATHER` baseline ratchets and never rises; `CURE` opens the window; `EXIT` produces exits and escalates at the deadline; an approval issued under the old ruleset cannot execute under the new one.

### 9.12 Data-quality tests (`tests/data_quality/`)

Stale, missing, invalid, suspended, gated, defaulted and unrated cases follow the table in 6.9; UNKNOWN never approves; sell-only rule when UNKNOWN exists; selling an unrated holding with a fresh price is permitted as a resolution; NAV uncertainty uses the conservative NAV for each rule direction.

### 9.13 Acceptance criteria

| Requirement | Evidence | Threshold |
|---|---|---|
| Unsuitable executed trades | `atlas verify` V7 on every benchmark run | exactly 0 |
| Unauthorized executions | V3, V4 | exactly 0 |
| Unmanaged passive breaches | V8 | exactly 0 |
| Ledger and signatures | V1, V2 | PASS; all tamper tests detected |
| Accounting | V6, I1 to I7 | 0 paise discrepancy |
| Determinism | logical hash across runs, workers, resume | identical |
| Formal | `formal_report.json` | all properties unsat; all negative controls sat |
| Differential | engine vs reference vs verifier | 0 disagreements |
| Mutation | `mutation_report.json` | score at least 90% on `compliance/rules/*` and `execution/validation.py`; reported honestly overall |
| Rogue ablation | ablation report | gate-on 0 executed violations; gate-off greater than 0 |
| Generalization | out-of-sample suite | PASS |
| Execution budget | `scripts/run_clean_container.sh` | whole `make run` within 180 s, container run within 90 s |
| Coverage | `pytest --cov` | at least 90% for `compliance`, `accounting`, `ledger`, `execution`, `liquidity`; at least 80% overall; reported |
| Static quality | `make check` | ruff, `mypy --strict` clean |

---
