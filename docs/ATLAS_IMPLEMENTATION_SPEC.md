# ATLAS — Implementation Specification

**Autonomous Portfolio Management & Compliance System**
Yubi Engineering Campus Challenge — Problem 5

| Field | Value |
|---|---|
| Document | `ATLAS_IMPLEMENTATION_SPEC.md`, version 1.2 (1.1 plus the deadline-scope amendment in section 20) |
| Date | 2026-12-05 |
| Primary audience | Coding agents that will write the code |
| Secondary audience | The candidate (Basel Ali Khan), who reviews critical modules and defends the design live |
| Status | Baseline. Sections marked **FROZEN** change only through an ADR (see 0.2) |

## Contents

0. Rules of engagement for the coding agent
1. Project identity and submission context
2. Product definition, guarantees, non-goals
3. Engineering conventions
4. Repository layout (every file and what it contains)
5. Domain contracts (FROZEN)
6. Compliance specification (FROZEN)
7. Simulation specification
8. System architecture
9. Verification plan
10. Benchmark specification
11. Outputs, CLI and reporting
12. Packaging, reproducibility, execution budget
13. Documentation deliverables
14. Build sequence, milestones and gates
15. Defense kit
16. Submission procedure
17. Definition of done
18. Appendices (default parameters, glossary)

---

## 0. Rules of engagement for the coding agent

### 0.1 Authority and precedence

1. This document is the single source of truth. If code and this document disagree, this document wins.
2. If this document is ambiguous, contradictory or wrong, do **not** guess silently. Choose the most conservative reading that preserves a safety invariant (fail closed), write an ADR in `docs/decisions/` describing the ambiguity and your choice, and flag it in the pull request description.
3. Read order for a new agent: sections 0, 1, 2, 3, then 4, then only the sections for your workstream plus the sections they reference. Sections 5 and 6 are mandatory reading for everyone.

### 0.2 Frozen contracts and ADRs

FROZEN items: section 5 (domain contracts), section 6 (compliance specification), section 8.2 (commit protocol), section 8.3 (approvals and keys), `src/atlas/contracts/`, `policies/rule_schema.json`, `policies/ruleset_v1.yaml` rule semantics.

Changing a frozen item requires an ADR (`docs/decisions/ADR-NNNN-title.md`) containing: the problem, alternatives considered, impact on the verifier, the reference implementation, the formal model and tests, and an explicit "approved by the candidate" line. Agents may not self-approve.

### 0.3 Workstreams and file ownership

Only the owning workstream edits its directories. Cross-directory changes go through a pull request reviewed by the owner.

| ID | Workstream | Owns |
|---|---|---|
| WS-0 | Contracts and scaffolding | `contracts/`, `domain/`, `core/`, `policies/`, `configs/`, `schemas/`, repo scaffolding, docs split |
| WS-A | Finance core | `pricing/`, `simulation/`, `clients/`, `data_quality/`, `datasets/` |
| WS-B1 | Compliance engine | `compliance/` (everything except `reference.py`), `crypto/`, `headroom` logic |
| WS-B2 | Independent reference | `compliance/reference.py`, `tests/differential/`. Must be written from sections 5 and 6 only. **B2 must not read `compliance/engine.py`, `compliance/rules/` or `compliance/metrics.py`.** |
| WS-C | Execution and ledger | `execution/`, `liquidity/`, `accounting/`, `ledger/` |
| WS-D | Decision layer | `agents/`, `optimization/`, `messaging/`, `escalation/`, `orchestration/` |
| WS-E | Verification | `verifier/`, `formal/`, `adversarial/`, `tests/independent_verification/`, `tests/formal/`, `tests/mutation/`. The verifier author must not copy code from WS-B1, WS-B2 or WS-C. |
| WS-F | Evaluation and delivery | `evaluation/`, `reporting/`, `cli/`, `benchmarks/`, `scripts/`, `Dockerfile`, `Makefile`, `README.md`, `SUBMISSION.md`, `docs/` (except ADRs and specs owned by WS-0) |

`CODEOWNERS` encodes this table.

### 0.4 Git workflow

- Branch per workstream: `ws/<id>-<short-name>` (for example `ws/b1-compliance-engine`). Feature branches off these are allowed.
- Conventional Commits: `feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `perf:`, `chore:`, `build:`. One logical change per commit. Every commit passes `make check` (lint, type check, fast tests).
- Merge into `main` only when the relevant milestone gate (section 14) passes. Tag `milestone-N` after each merge. Never force-push `main`.
- Never rewrite published history. After the submission freeze (section 16) no commit may be pushed to the submitted branch.

### 0.5 Prohibitions

| # | Prohibition |
|---|---|
| P1 | No floating-point values in money, quantities, compliance thresholds or ledger payloads. Floats are allowed only inside `optimization/`, `simulation/` random draws and `evaluation/` statistics, and must be converted to integers or `Decimal` before crossing into contracts. |
| P2 | No wall-clock time, `uuid`, `random`, global `numpy.random`, Python `hash()`, or iteration over unordered collections in logic that affects outputs. Wall-clock is allowed only in `cli/` run metadata and `evaluation/infra_bench.py` timing, and never enters the logical ledger. |
| P3 | No client, instrument or issuer identifiers hardcoded in `src/`. Enforced by `tests/out_of_sample/test_no_hardcoded_ids.py`. |
| P4 | No network access in `make run` or `make test`. The live LLM adapter is behind an explicit flag and is never used by default. |
| P5 | Agents never import `execution/`, `ledger/writer.py`, `crypto/keys.py` or the signing key. Enforced by an import-graph test. |
| P6 | No swallowed exceptions in the gate, executor or ledger. Every error path fails closed (reject, record an INCIDENT, continue with other accounts). |
| P7 | No fabricated results. Every number in `README.md` and `SUBMISSION.md` must come from a file in `benchmarks/results/` produced by a committed command. |
| P8 | No fabricated AI-audit entries (section 13.4). |
| P9 | No unpinned dependencies, no `latest` image tags, no unpinned base image. |
| P10 | No edits to frozen items without an ADR. |
| P11 | Do not remove or reword content you do not recognize or cannot verify. If something looks wrong, record it in the PR description and ask; do not delete it. |

### 0.6 Definition of done for any task

Code, tests (unit plus relevant property or invariant tests), type hints (`mypy --strict` clean), lint clean, docstrings that cite rule IDs where relevant, and a short note in the PR description describing what was verified and how.

### 0.7 What only the candidate does

- Reviews, line by line, the gate (`compliance/engine.py`, `compliance/rules/*`), approvals (`compliance/approvals.py`, `crypto/*`), accounting (`accounting/*`) and cure logic (`compliance/cure_validation.py`, `agents/cure_planner.py`).
- Approves ADRs.
- Confirms the rule catalogue (section 6.5) before WS-B1 and WS-B2 start.
- Writes or approves the final `SUBMISSION.md`, freezes the commit and sends the submission.

---

## 1. Project identity and submission context

| Item | Value |
|---|---|
| Project title | **ATLAS — Autonomous Portfolio Management & Compliance System** |
| Challenge | Yubi Engineering Campus Challenge, Problem Statement 5: *Autonomous Portfolio Management System* |
| Statement (verbatim) | "Engineer multi-agent systems to execute continuous asset management across 50 distinct client accounts over a simulated two-year horizon with zero compliance breaches or unsuitable trades." |
| Repository name | `yubi-challenge-atlas` |
| Python package | `atlas` (src layout) |
| Deadline | Sunday 6 December 2026, 5:00 PM IST. A commit after this timestamp disqualifies the submission. |
| Submission | Public repository URL, candidate name and roll number, problem identifier and title, frozen commit SHA, sent to the campus coordinator |

### 1.1 Company mandates and how ATLAS satisfies them

| Mandate (from the challenge guidelines) | ATLAS implementation |
|---|---|
| Required top-level layout: `README.md`, `SUBMISSION.md`, `Dockerfile`, `src/`, `tests/` | Exactly these five at the repository root, plus supporting directories (section 4) |
| One-command execution that builds and runs end to end on sample evaluation data in under 3 minutes | `make run` (section 12.3). Budget: container run at most 90 seconds, whole command at most 180 seconds from a clean machine |
| Strict dependency pinning | `uv.lock` committed, `uv sync --frozen` in the image, base image pinned by digest (section 12.2) |
| Automated tests covering unit, edge-case and invariant conditions | `tests/` structure in section 4.3 and the verification plan in section 9 |
| No hardcoded logic, lookup tables or over-fitting. Evaluation uses unseen data, stress workloads and adversarial agents | All behavior is driven by validated input files (clients, instruments, rules, scenarios). Out-of-sample generator and tests in section 9.9. Rule logic is attribute-based, never ID-based |
| Codebase freeze at the deadline | Section 16 |
| `SUBMISSION.md` of at most 800 words in the 8-section template | Section 13.3, with a word-count check script |
| AI assistance audit log with at least one real flawed AI output | Section 13.4 |

### 1.2 How the evaluation weights drive priorities

| Pillar | Weight | Primary evidence in this repository |
|---|---|---|
| Correctness and system invariants | 35% | Gate, cure criterion, Z3 proofs, differential tests, independent verifier (`atlas verify`), adaptive adversary, mutation score, rogue-agent ablation |
| Engineering rigor and maintainability | 25% | Module boundaries, frozen contracts, strict typing, reproducible Docker build, full test suite, ADRs |
| Performance and quantitative depth | 20% | Paired-seed strategy benchmarks with confidence intervals, per-client distributions, infrastructure benchmarks at 50 / 500 / 5,000 accounts |
| Technical defense | 20% | Defense kit (section 15): live demos and change drills that are each a config change plus at most one small rule |

---

## 2. Product definition, guarantees, non-goals

### 2.1 What ATLAS is

ATLAS simulates a wealth platform managing 50 heterogeneous client portfolios in a fixed-income-centred market over about 500 business sessions (two calendar years). A set of specialized agents (profiling, allocation, risk, rebalancing, cure planning) proposes trades. Agents have no authority to execute. Every proposal passes shared-liquidity clearing and then a deterministic compliance gate, which is the only component able to mint an approval. A single-writer executor executes only approved trades, and every decision is recorded in a hash-chained, replayable ledger. A separate, independently implemented verifier re-checks the entire run from the evidence files.

Principle: **agents propose, the gate decides, one writer executes, the ledger is the truth, the verifier does not trust any of them.**

### 2.2 Guarantees (what the system must demonstrate)

| ID | Guarantee | Evidence |
|---|---|---|
| G1 | No unauthorized execution: every executed trade is covered by a valid, signed, unexpired, single-use gate approval bound to the exact account version, ruleset hash and market snapshot | Executor validation, TOCTOU tests, verifier signature and binding checks |
| G2 | No unsuitable executed trade: every executed basket leaves the account compliant on all hard rules, or (for an account already in breach) satisfies the cure criterion | Gate, Z3 proofs, differential tests, verifier re-evaluation, rogue-agent ablation |
| G3 | Passive breaches (market, profile, rule or data induced) are detected in the session they become observable, are cured or escalated within a defined window, and their durations are reported | State machine, cure planner, escalation service, benchmark report |
| G4 | Exact accounting: NAV from positions equals NAV from the double-entry ledger to the paisa; the trial balance is zero | Accounting property tests, verifier reconstruction |
| G5 | Determinism: identical inputs, seed, configuration and ruleset give an identical logical ledger hash, independent of worker count | Determinism tests, golden hash |
| G6 | Tamper evidence: any modification of a record is detected against a trusted checkpoint | Hash chain, signed checkpoints, tamper demo |
| G7 | Fail closed: missing, stale or invalid information never becomes permission (`UNKNOWN` never approves) | Tri-state rule results, data-quality tests |
| G8 | Isolation and fairness: no cross-account cash or asset leakage; shared liquidity is never double allocated and not systematically biased | Isolation tests, fairness cursor tests |

### 2.3 What "zero breaches" means here

Three separate counters are reported for every run, and each is verified by the independent verifier:

1. `executed_unsuitable_trades` — must be **0**.
2. `unauthorized_executions` — must be **0**.
3. `unmanaged_passive_breaches` — passive breaches not detected in the session they became observable, or not cured or escalated within the cure window — must be **0**.

Also reported (not required to be zero): `passive_breach_sessions` (total and per client), `escalated_accounts`, `infeasible_accounts`, `rejected_proposals` by reason.

A system that rejects every trade also scores zero on the three counters, so the benchmark includes a reject-everything control and reports investment quality (section 10).

### 2.4 Non-goals

Real brokerage or market-data integration, a React or web-server UI, Kubernetes, distributed message brokers, real audio or LLM-driven trading decisions, and any claim of forecasting real markets.

### 2.5 Claims ATLAS must not make

| Do not claim | Claim instead |
|---|---|
| Z3 proves the Python system correct | Z3 proves selected properties of the encoded rule model; differential and adversarial tests connect the model to the code |
| The hash chain makes records unforgeable | The hash chain detects modification relative to a trusted checkpoint |
| No failure is possible | Zero unsuitable executions were observed and independently verified across the listed scenarios and seeds |
| Results are identical on every platform | Results are identical inside the pinned container image |
| The optimizer is optimal in real markets | It is optimal under the stated scenario assumptions |
| Stress scenarios reproduce historical crises | Scenarios are synthetic and stylized |
| Regulatory alignment | The six-level risk scale is an internal, riskometer-style scale; no regulatory compliance is asserted |

---

## 3. Engineering conventions

### 3.1 Stack

| Concern | Choice |
|---|---|
| Language | Python 3.12 (`requires-python = ">=3.12,<3.13"`) |
| Packaging | `uv` with `pyproject.toml` and a committed `uv.lock` |
| Data models | `pydantic` v2, frozen models for contracts; frozen `dataclass(slots=True)` for runtime objects |
| Numerics | `numpy`, `scipy`; LP solving via `highspy` (HiGHS) with a `scipy.optimize.linprog` fallback |
| Exact arithmetic | `int` and `decimal.Decimal` |
| Cryptography | `cryptography` (Ed25519, SHA-256 via `hashlib`) |
| Formal verification | `z3-solver` |
| CLI | `typer` |
| Config | `pyyaml` plus pydantic validation |
| Reports | `jinja2`, vanilla JavaScript, no CDN |
| Testing | `pytest`, `pytest-cov`, `hypothesis`, `pytest-xdist` (dev only) |
| Quality | `ruff`, `mypy --strict` |
| Benchmark telemetry | `psutil` |
| Container | `python:3.12-slim-bookworm` pinned by digest |

All versions are resolved once by the agent, locked, and recorded in `uv.lock`. No dependency may be added without updating the lock and the `docs/decisions/` log.

### 3.2 Numeric types (FROZEN)

| Quantity | Representation | Notes |
|---|---|---|
| Money | `int` paise | 1 rupee = 100 paise; 1 crore = 10^9 paise. Config fields end in `_paise` |
| Exposure and limits | `int` basis points (bps) | 1 bps = 0.01% |
| Security quantity | `int` units | Each instrument defines `face_value_paise` and `lot_size` |
| Prices and yields | `Decimal`, quantized to 6 dp (prices per 100 face) and 8 dp (rates), `ROUND_HALF_EVEN` | Stored in JSON as strings |
| Duration | `int` milli-years | `modified_duration_years * 1000`, half-even rounded |
| Ratings | `int` ordinal | `SOV=0, AAA=1, AA+=2, AA=3, AA-=4, A+=5, A=6, A-=7, BBB+=8, BBB=9, BBB-=10, BB=11, B=12, C=13, D=14`. Unrated is `None` |
| Dates | `datetime.date`; sessions are integer indexes into the business calendar | No time zones inside the engine |
| Position value | `int` paise computed by one function `core.money.position_value` | Half-even rounding once per position |

Exact comparison rule: a ratio limit is always checked as `10_000 * exposure_paise <= limit_bps * nav_paise`, never by division or floats.

Ledger integers must be strictly below 2^53 so the in-browser verifier (JavaScript numbers) is exact. The canonical encoder enforces this (3.5).

### 3.3 Time and calendar

- The simulation runs on a business-day calendar built from `configs/calendar_in.yaml` (weekends plus a documented list of fixed holidays; it is a synthetic calendar and must not be presented as an official exchange calendar).
- Default window: 2025-04-01 to 2027-03-31, which yields roughly 495 to 505 sessions. The actual count is read from the calendar and printed in the run manifest.
- Every external fact has an **event session** (when it happened) and an **available session** (when the system may know it). Agents and the gate see only facts with `available_session <= current session`.
- Accrual, coupons and maturities use real calendar dates and the instrument's day-count convention.

### 3.4 Determinism rules (FROZEN)

| # | Rule |
|---|---|
| D1 | One master seed (`run.master_seed`). Random streams are derived, never shared: `stream(*parts)` builds a `numpy.random.Generator(PCG64(SeedSequence(int.from_bytes(sha256(canonical(master_seed, *parts)).digest()[:16], "big"))))`. Parts are stable strings and integers (for example `("market", session)` or `("client_gen", index)`). |
| D2 | A worker finishing earlier or later must never change any random draw. No stream is consumed across components. |
| D3 | All collections that influence output are sorted by a stable key before use (account id, instrument id, rule id, basket sequence). |
| D4 | IDs are derived from stable inputs (3.6). No `uuid`, no counters that depend on scheduling. |
| D5 | Approval expiry uses simulated sessions, never wall-clock time. |
| D6 | Ed25519 signatures are deterministic for a fixed key and message (RFC 8032), but the signing key is not derived from the public seed (8.3). The **logical ledger hash excludes signatures**, so runs with different keys have the same logical hash. |
| D7 | HiGHS runs single-threaded with fixed options and `random_seed=0` (section 8.9). Replay never re-solves; it re-applies recorded proposals and decisions. |
| D8 | Process pools use the `spawn` start method; results are collected and sorted before any state mutation. `--workers 1` and `--workers N` must give the same logical ledger hash. |
| D9 | `PYTHONHASHSEED=0` is set in the container, but no logic may depend on it. |
| D10 | JSON output uses the canonical encoder (3.5) for anything hashed. |
| D11 | No iteration over `set` or `dict` order in logic unless the keys were inserted in sorted order and this is asserted. |
| D12 | Floating-point operations appear only in the allowed layers (P1). Their results are converted with documented rounding before entering a contract. |

### 3.5 Canonical JSON and hashing (FROZEN)

- `core/canonical.py` provides `canonical_bytes(obj) -> bytes`: UTF-8 JSON, keys sorted, separators `(",", ":")`, no whitespace, `Decimal` as string, `date` as `YYYY-MM-DD`, `bool` and `None` as JSON literals.
- It **raises** on `float`, on `NaN`/`Infinity`, and on integers with absolute value at or above 2^53 (callers must pre-encode such values as decimal strings).
- Hashing: SHA-256. Domain separation prefixes: `b"ATLAS-LEDGER-v1\x00"`, `b"ATLAS-APPROVAL-v1\x00"`, `b"ATLAS-CHECKPOINT-v1\x00"`, `b"ATLAS-STATE-v1\x00"`.
- Chain: `hash_n = sha256(PREFIX_LEDGER || hash_{n-1}_bytes || canonical_bytes(record_without_hash))`, where `hash_{n-1}_bytes` is the **raw 32-byte digest** of the previous record (not its 64-character hex string); files store hashes as lowercase hex. The genesis `hash_0 = sha256(PREFIX_LEDGER || b"GENESIS" || canonical_bytes(run_header))`.

### 3.6 Identifiers

Readable, deterministic, derived from stable inputs:

| Entity | Format |
|---|---|
| Account | `C{n:0Wd}` with width `W = max(3, digits of the generated-account count)`: `C001`.. for the sample set, `C0001`..`C5000` in the 5,000-account scale run; fixtures `EDGE01`..`EDGE08` |
| Basket | `B-{session:04d}-{account}-{agent}-{n:03d}`, `n` increments per (session, account, agent) |
| Approval | `A-{session:04d}-{account}-{n:03d}` assigned by the gate in sorted basket order |
| Nonce | first 32 hex chars of `sha256(canonical_bytes([master_seed, approval_id]))` (uniqueness only; authenticity comes from the signature) |
| Reservation | `R-{session:04d}-{instrument}-{side}-{account}` |
| Market snapshot | `M-{session:04d}` |
| Case | `CASE-{session:04d}-{account}-{n:02d}` |
| Receivable | `RCV-{session:04d}-{account}-{n:03d}`, `n` increments per (session, account) in creation order |
| Agent message | `MSG-{session:04d}-{role}-{n:05d}`, `n` assigned per (session, role) in publication order |
| Ledger sequence | integer, monotonic, gap-free, starting at 1 |

### 3.7 Errors and fail-closed behavior

- `core/errors.py` defines `AtlasError` and subclasses: `ContractViolation`, `ComplianceUnknown`, `ApprovalInvalid`, `LedgerCorrupt`, `InvariantViolation`, `UnauthorizedMessage`, `DataQualityError`.
- An exception in processing one account or basket never aborts the whole run: the basket is rejected, an `INCIDENT` record is written, and processing continues. An `InvariantViolation` (for example a trial balance not zero) additionally marks the run `FAILED_INVARIANT` in the manifest and makes `make run` exit non-zero after finishing the report.
- Missing information never becomes permission (G7).

### 3.8 Coding standards

- `mypy --strict` and `ruff` clean. No `Any` in public signatures.
- `compliance/`, `accounting/`, `ledger/`, `execution/` contain pure, side-effect-free functions wherever possible; I/O lives in `ledger/writer.py` and `reporting/`.
- No global mutable state. No singletons. Dependency injection through constructors.
- Docstrings on every public function. Compliance code cites rule IDs.
- Library code logs through `logging` (JSON lines to stderr). No `print` outside `cli/`.
- Tests are named for the property they assert (for example `test_gate_rejects_expired_approval`).

---

## 4. Repository layout

### 4.1 Top-level tree (required items marked **[R]**)

```
yubi-challenge-atlas/
├── README.md                      [R] architecture overview, execution flow, run commands, results summary
├── SUBMISSION.md                  [R] <= 800 words, 8-section template (13.3)
├── Dockerfile                     [R] multi-stage, pinned digest, uv sync --frozen, non-root, runs `atlas run` then `atlas verify`
├── .dockerignore
├── Makefile                       run, run-local, test, test-full, check, prove, mutate, benchmark, report, verify, clean
├── pyproject.toml                 project metadata, dependency pins, tool config (ruff, mypy, pytest, coverage, hypothesis profiles)
├── uv.lock                        committed lockfile
├── .gitignore
├── .env.example                   optional LLM keys only; nothing required to run
├── CODEOWNERS                     encodes the ownership table in 0.3
├── configs/
├── policies/
├── schemas/
├── datasets/
├── src/                           [R]
│   └── atlas/
├── tests/                         [R]
├── benchmarks/
├── scripts/
├── docs/
└── .github/workflows/ci.yml       optional: make check and make test on push
```

### 4.2 `configs/`, `policies/`, `schemas/`, `datasets/`

| Path | Contents |
|---|---|
| `configs/sample.yaml` | Run configuration used by `make run`: master seed 42, dates, number of clients, paths to datasets, ruleset, scenario, `fsync_policy: per_batch`, workers, optimizer settings, output directory |
| `configs/benchmark.yaml` | Benchmark profiles: `quick` (5 seeds) and `full` (30 seeds), strategy list, scale runs (50 / 500 / 5000 accounts), bootstrap settings |
| `configs/calendar_in.yaml` | Synthetic business calendar: start, end, holiday dates |
| `configs/market_model.yaml` | Regime Markov chain, Nelson–Siegel factor dynamics, rating spread table, PD and recovery tables, rating transition probabilities, equity and gold parameters, fund models, regime multipliers |
| `configs/costs_liquidity.yaml` | Transaction cost bps by class, half-spread bps by tier and regime, market depth by tier and regime, settlement lag by class, stale-price policy |
| `configs/optimizer.yaml` | Scenario count, horizon, CVaR alpha, weights, safety margin, rebalance band, triggers, HiGHS options |
| `policies/ruleset_v1.yaml` | The 25 rules with parameters (section 6.5) |
| `policies/ruleset_v2_example.yaml` | Example mid-run change (rating floor AA to AAA effective on a given session) |
| `policies/rule_schema.json` | JSON Schema for ruleset files (generated from `contracts/rules.py`) |
| `schemas/*.json` | JSON Schemas for every input and output file format (generated by `scripts/gen_schemas.py` from `contracts/`) |
| `datasets/synthetic/instruments.json` | Instrument universe (about 30 instruments) |
| `datasets/synthetic/clients.json` | The 50 clients (generated, committed, regenerated by test for equality) |
| `datasets/synthetic/edge_clients.yaml` | Definitions of the 8 edge-case fixtures |
| `datasets/synthetic/scenarios/*.yaml` | `baseline.yaml`, `rate_shock.yaml`, `credit_deterioration.yaml`, `liquidity_freeze.yaml`, `redemption_pressure.yaml`, `systemic_combined.yaml`, `rule_change.yaml` |
| `datasets/synthetic/llm_fixtures/*.json` | Recorded LLM parsing outputs used for replay |
| `datasets/evaluation/sample/` | The sample evaluation data used by `make run` (clients, instruments, scenario, ruleset references) |
| `datasets/evaluation/out_of_sample/` | A differently generated dataset (new issuer ids, new archetype, different sizes, new parameters) for generalization tests |

### 4.3 `src/atlas/` (every module)

```
src/atlas/
├── __init__.py
├── __main__.py                    python -m atlas -> cli.main
├── version.py                     __version__, SCHEMA_VERSION, RULESET_SCHEMA_VERSION
├── core/
│   ├── money.py                   Paise helpers, half_even_div, mul_div_floor, bps helpers, position_value
│   ├── decimal_ctx.py             Decimal context (prec 40, ROUND_HALF_EVEN), q6(), q8()
│   ├── canonical.py               canonical_bytes, rejects float/NaN/big ints
│   ├── hashing.py                 sha256 helpers, chain_hash, domain-separation prefixes
│   ├── ids.py                     deterministic ID builders (3.6)
│   ├── rng.py                     StreamFactory(master_seed).stream(*parts)
│   ├── calendar.py                BusinessCalendar: session<->date, add_sessions, is_session
│   ├── errors.py                  exception hierarchy
│   └── logging_conf.py            JSON-lines logging setup
├── contracts/                     pure serializable data models (FROZEN)
│   ├── instruments.py             AssetClass, Instrument, InstrumentBook
│   ├── clients.py                 ClientProfile, ScheduledWithdrawal, Archetype enum
│   ├── events.py                  Event, EventType, payload models
│   ├── trades.py                  TradeLeg, TradeBasket, Side, Purpose
│   ├── approvals.py               ApprovalPayload, SignatureEnvelope
│   ├── rules.py                   RuleDef, RuleSetDef, OnChange policy
│   ├── results.py                 RuleResult, BasketVerdict, StateEvaluation, Case
│   ├── messages.py                AgentMessage, message payload types
│   ├── ledger_records.py          LedgerRecord types and payload models
│   └── files.py                   RunManifest, SummaryFile, ClientResultFile formats
├── domain/
│   ├── account.py                 AccountState, Position, Receivable, state hash
│   ├── market.py                  MarketSnapshot, InstrumentQuote, AgentView (filtered by availability)
│   ├── valuation.py               ValuationSnapshot, valuation policy application
│   └── apply.py                   pure functions applying postings/events to AccountState
├── pricing/
│   ├── daycount.py                30/360, ACT/365F year fractions
│   ├── schedule.py                coupon schedule generation, business-day adjustment
│   ├── bond.py                    dirty/clean price from yield, accrued interest
│   ├── discount.py                zero-coupon and T-bill pricing
│   ├── fd.py                      fixed deposit valuation and premature closure
│   ├── funds.py                   NAV-based valuation for funds, equity, gold
│   ├── duration.py                analytic modified duration
│   └── yield_solver.py            yield from price (bisection), used by tests and verifier fixtures
├── simulation/
│   ├── engine.py                  MarketSimulator.step(session) -> MarketSnapshot + events
│   ├── regimes.py                 regime Markov chain and scenario overlays
│   ├── yield_curve.py             Nelson–Siegel factor dynamics
│   ├── credit.py                  spreads, rating migration, defaults, recoveries
│   ├── liquidity_model.py         half-spreads and daily capacities by tier and regime
│   ├── corporate_actions.py       coupons, maturities, recoveries, fund gating
│   ├── scenario_overlay.py        timed shocks loaded from scenario yaml
│   ├── universe.py                instrument universe generator (generate-data)
│   └── snapshot_builder.py        builds MarketSnapshot rows with event/available sessions
├── clients/
│   ├── archetypes.py              the 8 archetype specifications (7.7)
│   ├── generator.py               seeded generation of 50 clients
│   ├── edge_cases.py              loads and validates the 8 fixtures
│   ├── event_generator.py         deposits, withdrawals, profile changes
│   └── profile_validation.py      schema + feasibility checks, contradiction detection
├── data_quality/
│   ├── price_validation.py        price sanity, missing/invalid detection
│   ├── freshness.py               stale classification
│   ├── valuation_policy.py        fallback valuation marks and flags
│   └── provenance.py              run manifest hashes (commit, lockfile, config, ruleset)
├── compliance/
│   ├── engine.py                  ComplianceEngine: evaluate_state, evaluate_basket, authoritative gate
│   ├── ruleset.py                 loader, versions, effective dates, hashing, ratchets
│   ├── rule_change.py             announcement/effective handling, grandfather/cure/exit
│   ├── metrics.py                 exposure, liquidity and duration measures (integer)
│   ├── results.py                 tri-state PASS/BREACH/UNKNOWN helpers
│   ├── state_machine.py           compliance state transitions and origins
│   ├── cure_validation.py         component-wise cure criterion
│   ├── prefilter.py               non-authoritative eligibility filter
│   ├── headroom.py                advisory maximum feasible quantity
│   ├── approvals.py               approval minting (the only module allowed to create ApprovedBasket)
│   ├── explain.py                 human-readable reason strings from RuleResult
│   ├── reference.py               WS-B2 independent scalar reference implementation
│   └── rules/
│       ├── registry.py            rule registry keyed by rule id
│       ├── trade_rules.py         R01, R02, R03, R04, R19, R23, R24
│       ├── eligibility_rules.py   R06, R07, R08, R09, R10
│       ├── exposure_rules.py      R11, R12, R13, R14, R15, R18
│       ├── liquidity_rules.py     R16, R17
│       ├── risk_rules.py          R20, R21, R22
│       └── lifecycle_rules.py     R25 (R05 is enforced in execution/validation.py)
├── crypto/
│   ├── keys.py                    key generation, loading, public key export
│   └── signing.py                 sign/verify approval and checkpoint payloads
├── liquidity/
│   ├── capacity.py                per instrument, side and session capacity
│   ├── coordinator.py             orchestrates one clearing pass
│   ├── pro_rata.py                integer pro-rata with lot rounding
│   ├── fairness.py                persistent per (instrument, side) cursor
│   └── reservations.py            reservation lifecycle and consumption
├── execution/
│   ├── executor.py                single-writer executor
│   ├── validation.py              approval binding and freshness checks (R05)
│   ├── commit.py                  commit protocol (8.2)
│   ├── settlement.py              receivables and settlement dates
│   ├── costs.py                   fees and execution price model
│   └── idempotency.py             idempotency key and nonce registry
├── accounting/
│   ├── chart_of_accounts.py       account names and normal balances
│   ├── postings.py                posting builders per event type
│   ├── journal.py                 balanced journal entries
│   ├── nav.py                     NAV from positions and from the journal
│   └── reconciliation.py          identities and trial balance
├── ledger/
│   ├── records.py                 record envelope and typed payload constructors
│   ├── writer.py                  append, flush, fsync policy
│   ├── reader.py                  streaming reader with chain validation
│   ├── recovery.py                torn-tail policy and rebuild
│   ├── checkpoints.py             signed checkpoints
│   ├── projection.py              apply committed records to in-memory state
│   └── replay.py                  state replay and decision replay
├── messaging/
│   ├── contracts.py               message types (re-exported from contracts.messages)
│   ├── bus.py                     in-process typed bus
│   └── permissions.py             sender role to allowed message types
├── agents/
│   ├── base.py                    Agent protocol, AgentContext, decision trace
│   ├── profiling.py               profile to ConstraintSet
│   ├── llm_adapter.py             NullParser, RecordedParser, LiveParser, tighten-only merge
│   ├── allocation.py              target portfolio via optimizer or baseline
│   ├── risk.py                    exposures, DV01, CVaR, triggers
│   ├── rebalancing.py             targets to baskets
│   └── cure_planner.py            deterministic cure baskets
├── optimization/
│   ├── scenarios.py               scenario return matrix from model parameters
│   ├── covariance.py              Ledoit–Wolf shrinkage (numpy)
│   ├── cvar_lp.py                 CVaR linear program (HiGHS)
│   ├── constraints.py             translation of rules into LP constraints with safety margin
│   ├── objective.py               objective assembly
│   ├── rounding.py                deterministic conversion of weights to lot quantities
│   ├── triggers.py                scheduled and event triggers
│   └── baselines.py               heuristic, mean-variance, static policy
├── escalation/
│   ├── cases.py                   Case model and state
│   └── service.py                 case creation, updates, ledger records
├── orchestration/
│   ├── config.py                  RunConfig loading and validation
│   ├── session.py                 the 11-step session lifecycle (8.1)
│   ├── runner.py                  full run, manifest, outputs
│   └── parallel.py                process pool for proposal generation
├── verifier/                      INDEPENDENT of compliance/, accounting/, execution/, liquidity/, simulation/, agents/
│   ├── loader.py                  loads evidence package
│   ├── independent_canonical.py   its own canonical encoder and hasher
│   ├── ledger_check.py            chain, sequence, checkpoint checks
│   ├── signature_check.py         approval signature and binding checks
│   ├── independent_compliance.py  separate rule evaluation
│   ├── independent_accounting.py  separate valuation, postings, NAV
│   ├── state_reconstructor.py     rebuilds all account states
│   ├── liquidity_check.py         capacity and fairness checks
│   └── report.py                  PASS/FAIL result with evidence
├── formal/
│   ├── model.py                   Z3 encoding of rules and gate predicate
│   ├── proofs_concentration.py    R11-R15, R18
│   ├── proofs_liquidity.py        R02, R16, R17
│   ├── proofs_eligibility.py      R06-R10
│   ├── proofs_cure.py             cure criterion safety
│   ├── infeasibility.py           unsat cores for infeasible constraint sets
│   ├── negative_controls.py       mutated models must yield sat
│   ├── conformance.py             model vs engine vs reference on sampled states
│   └── runner.py                  runs all proofs, writes results
├── adversarial/
│   ├── rogue_agents.py            agents that deliberately propose illegal baskets
│   ├── attack_generator.py        Hypothesis strategies and target() objectives
│   ├── mutants.py                 catalogue of planted bugs
│   ├── mutation_runner.py         AST mutation harness
│   └── fuzz_inputs.py             malformed input generators
├── evaluation/
│   ├── strategies.py              reject-all, static, calendar rebalancer, unconstrained sandbox, ATLAS
│   ├── metrics.py                 financial metrics
│   ├── statistics.py              paired bootstrap
│   ├── benchmark.py               strategy benchmark driver
│   ├── infra_bench.py             throughput, latency, memory, scale runs
│   └── unconstrained_sandbox.py   isolated execution path with no gate (analysis only)
├── reporting/
│   ├── results_writer.py          writes all output files
│   ├── manifest.py                run_manifest.json builder
│   ├── summary.py                 CLI summary text
│   ├── html_report.py             builds report.html
│   ├── templates/report.html.j2
│   └── static/                    report.js, verify.js (Web Crypto), report.css
└── cli/
    ├── main.py                    Typer app
    ├── cmd_run.py, cmd_verify.py, cmd_benchmark.py, cmd_generate.py,
    ├── cmd_replay.py, cmd_prove.py, cmd_mutate.py, cmd_report.py, cmd_demo.py
```

### 4.4 `tests/`

```
tests/
├── conftest.py                    fixtures: tiny universe, tiny clients, seeded stream factory
├── unit/                          one test module per source module (core, pricing, accounting, ledger, ...)
├── integration/                   session lifecycle, end-to-end tiny run, CLI smoke
├── invariants/                    G1-G8 as executable properties over full tiny runs
├── property/                      Hypothesis properties: accounting, canonical encoding, pro-rata, rounding
├── differential/                  engine vs reference vs verifier compliance on random states
├── adversarial/                   rogue agents, attack search, boundary and malformed inputs
├── mutation/                      targeted test subsets used by the mutation runner
├── formal/                        runs formal/ proofs and negative controls
├── independent_verification/      verifier PASS on good runs, FAIL on tampered runs, import-isolation test
├── multi_account/                 isolation, fairness over repeated shortages, contention
├── determinism/                   same-seed replay, 1 vs N workers, no look-ahead, golden hash
├── rule_changes/                  announcement, effective date, grandfather, cure, exit, stale approvals
├── data_quality/                  stale, missing, invalid, suspended, unrated handling
├── out_of_sample/                 unseen dataset run, no hardcoded ids
└── performance/                   throughput and latency smoke tests with generous bounds
```

### 4.5 `benchmarks/`, `scripts/`, `docs/`

| Path | Contents |
|---|---|
| `benchmarks/scenarios/` | Benchmark scenario sets (references to `datasets/synthetic/scenarios`) |
| `benchmarks/run_benchmarks.py` | Thin wrapper over `atlas benchmark` with fixed arguments |
| `benchmarks/results/` | Committed outputs of the full benchmark: `strategy_results.csv`, `paired_differences.csv`, `per_client.csv`, `infra_results.csv`, `ablation.json`, `mutation_report.json`, `formal_report.json`, `environment.json`, `manifest.json` |
| `benchmarks/golden/` | `sample_logical_ledger_hash.txt` for the sample run inside the pinned image |
| `scripts/gen_schemas.py` | Generates `schemas/` and `policies/rule_schema.json` |
| `scripts/check_submission_words.py` | Fails if `SUBMISSION.md` exceeds 800 words |
| `scripts/run_clean_container.sh` | Builds and runs from a clean clone, prints timing |
| `scripts/freeze_commit.sh` | Verifies clean tree, prints `git rev-parse HEAD`, refuses after the deadline |
| `docs/architecture.md` | Copy of section 8 plus diagrams |
| `docs/domain_contracts.md` | Copy of section 5 |
| `docs/compliance_spec.md` | Copy of section 6 |
| `docs/simulation_spec.md` | Copy of section 7 |
| `docs/verification_plan.md` | Copy of section 9 |
| `docs/benchmarking.md` | Copy of section 10 plus methodology notes |
| `docs/threat_model.md` | Threat model (13.5) |
| `docs/data_dictionary.md` | Every output file and field |
| `docs/AI_AUDIT_LOG.md` | Running real log (13.4) |
| `docs/decisions/` | ADRs, starting with ADR-0001 through ADR-0008 (13.6) |
| `docs/defense_qa.md` | Likely reviewer questions and the evidence for each answer |
| `docs/change_drills.md` | Live change drills (section 15) |
| `docs/demo_script.md` | Exact commands and expected output for the live demos |

---

## 5. Domain contracts (FROZEN)

All models in `src/atlas/contracts/` are immutable pydantic v2 models (`model_config = ConfigDict(frozen=True, extra="forbid")`). Field names below are exact. `Frozen` means that base class. `Decimal` values serialize as strings.

### 5.0 `BigInt`

`BigInt` is a Python `int` in memory and a **decimal string** in every JSON or canonical serialization, regardless of magnitude (so products such as `10_000 * exposure` never trip the 2^53 limit and the in-browser verifier stays exact). Fields typed `BigInt` in this document: `RuleResult.measure`, `RuleResult.limit`, `RuleResult.violation`, `AccountState.grandfather_baseline` values, and the `BigInt` fields in the ledger payloads (8.2). All other integers in contracts must stay below 2^53.

### 5.1 Enumerations

```python
class AssetClass(StrEnum):  GSEC; TBILL; CORP_BOND; NCD; FD; DEBT_FUND; LIQUID_FUND; EQUITY; GOLD
class Side(StrEnum):        BUY; SELL
class Purpose(StrEnum):     REBALANCE; DEPLOY_CASH; RAISE_CASH; CURE; EXIT
class InstrumentStatus(StrEnum): ACTIVE; SUSPENDED; GATED; DEFAULTED; MATURED   # GATED = fund gate: no trades on either side
class PriceState(StrEnum):  FRESH; STALE; MISSING; INVALID
class RuleStatus(StrEnum):  PASS; BREACH; UNKNOWN
class ComplianceState(StrEnum): COMPLIANT; AT_RISK; BREACH_DETECTED; CURING; INFEASIBLE; ESCALATED
class BreachOrigin(StrEnum): TRADE_INDUCED; MARKET_INDUCED; PROFILE_INDUCED; FLOW_INDUCED; RULE_INDUCED; OPERATIONAL
class OnChange(StrEnum):    GRANDFATHER; CURE; EXIT
class PriceBasis(StrEnum):  PER_100_FACE; PER_UNIT_PAISE
```

`PriceBasis` is derived from class: `GSEC, TBILL, CORP_BOND, NCD, FD` use `PER_100_FACE`; `DEBT_FUND, LIQUID_FUND, EQUITY, GOLD` use `PER_UNIT_PAISE` (their `face_value_paise` is `0`).

### 5.2 Instrument

```python
class Instrument(Frozen):
    instrument_id: str
    name: str
    asset_class: AssetClass
    issuer_id: str
    sector: str
    rating_applicable: bool            # False for EQUITY, GOLD
    initial_rating_ord: int | None     # None means unrated
    risk_level: int                    # 1..6
    liquidity_tier: int                # 1 (same-day) .. 4 (illiquid)
    is_growth: bool                    # EQUITY, GOLD
    issuer_exempt: bool                # exempt from R12/R13 (default True for GSEC, TBILL)
    instrument_exempt: bool            # exempt from R14 and R15 (default True for GSEC, TBILL)
    face_value_paise: int              # 0 for PER_UNIT_PAISE instruments
    lot_size: int                      # units
    min_ticket_paise: int
    issue_date: date | None
    maturity_date: date | None         # None for funds, equity, gold
    coupon_rate: Decimal | None        # annual, 8 dp
    coupon_frequency: int              # 0 (zero or discount), 1, 2, 4, 12
    day_count: Literal["30/360", "ACT/365F"] | None
    fd_rate: Decimal | None            # FD receipt model: value per 100 face = 100 * (1 + fd_rate * days_since_issue / 365)
    fd_premature_penalty_bps: int | None   # haircut on proceeds when an FD is sold
    fund_model: FundModel | None       # modeled_duration_milli, modeled_spread_duration_milli, credit_quality_ord (int | None)
```

An `InstrumentBook` is a mapping `instrument_id -> Instrument`, loaded and validated once; iteration order is sorted by id. Instruments with inconsistent data (for example `maturity_date < issue_date`) are **not** rejected by the `Instrument` model: the book places them in `InstrumentBook.quarantined` (a sorted tuple of ids), they are not tradable, and a `DATA_QUALITY` case is opened (6.9).

Valuation by class: bonds and T-bills from yield (section 7.4); FD by the accreted-value formula above (a deterministic receipt model, not a retail FD simulation); funds, equity and gold from simulated NAV or price per unit.

### 5.3 Client profile

```python
class ScheduledWithdrawal(Frozen):  session: int; amount_paise: int; available_session: int   # known to the system from available_session (<= session)

class ClientProfile(Frozen):
    client_id: str
    profile_version: int
    archetype: str                          # free string; the eight generator archetypes (7.7) are constants in clients/archetypes.py, not a contract enum
    effective_from_session: int
    valid_until_session: int | None
    risk_tier: int                          # 1..6 (internal riskometer-style scale)
    horizon_months: int
    initial_cash_paise: int
    initial_holdings: tuple[tuple[str, int], ...]   # (instrument_id, quantity) legacy positions
    permitted_asset_classes: tuple[AssetClass, ...]
    excluded_issuers: tuple[str, ...]
    excluded_sectors: tuple[str, ...]
    min_rating_ord: int | None              # stricter = smaller number. None = no client floor
    max_tenor_months: int | None
    max_issuer_bps: int | None
    max_sector_bps: int | None
    max_instrument_bps: int | None
    max_growth_bps: int | None
    max_lowrated_bps: int | None
    max_illiquid_bps: int | None
    min_liquid_bps: int | None
    max_duration_milli: int | None
    liquidity_coverage_sessions: int        # horizon N for R17
    scheduled_withdrawals: tuple[ScheduledWithdrawal, ...]
    monthly_income_target_paise: int        # objective (soft); converted to scheduled withdrawals by the generator when the client takes income
    cvar_limit_bps: int | None              # soft (R21)
    cost_budget_bps_per_year: int | None    # soft (R22)
    cure_window_sessions: int
    exit_deadline_sessions: int
    notes: str                              # free text for the optional LLM parser; never trusted
```

`None` for a limit means "no client-specific limit"; the effective limit is then the global limit from the ruleset (or the rule is not applicable if both are `None`).

### 5.4 Events

```python
class EventType(StrEnum):
    CLIENT_DEPOSIT; CLIENT_WITHDRAWAL; PROFILE_UPDATED; RULESET_ANNOUNCED; RULESET_EFFECTIVE
    RATING_CHANGED; INSTRUMENT_SUSPENDED; INSTRUMENT_RESUMED; INSTRUMENT_GATED; INSTRUMENT_UNGATED
    DEFAULT_DECLARED; RECOVERY_PAID; SETTLEMENT_DELAYED; PRICE_MISSING; PRICE_INVALID

class Event(Frozen):
    event_id: str                # "E-{event_session:04d}-{type}-{n:03d}", deterministic
    type: EventType
    event_session: int           # when it happened (applied at step 1 of this session)
    available_session: int       # when the system may know it; <= event_session for known events, == event_session for surprises, < event_session for announcements
    account_id: str | None       # None for market-wide events
    instrument_id: str | None
    payload: dict[str, int | str]   # typed per event type in contracts/events.py
```

Typed payloads (`contracts/events.py`; values are `int` or `str`; the instrument is carried in `Event.instrument_id`, the account in `Event.account_id`):

| Event type | Payload |
|---|---|
| `CLIENT_DEPOSIT` | `amount_paise:int` |
| `CLIENT_WITHDRAWAL` | `amount_paise:int` (scheduled withdrawals are materialized by the event generator at their session) |
| `PROFILE_UPDATED` | `profile_version:int`, `source:str` (`INPUT` or `LLM_TIGHTEN`), and for `LLM_TIGHTEN` also `parser_id:str`, `input_hash:str`, `result_hash:str`; the new profile is carried in the input data keyed by version |
| `RULESET_ANNOUNCED` | `ruleset_version:int`, `effective_session:int` |
| `RULESET_EFFECTIVE` | `ruleset_version:int` |
| `RATING_CHANGED` | `new_rating_ord:int` (`-1` means unrated) |
| `INSTRUMENT_SUSPENDED`, `INSTRUMENT_RESUMED`, `INSTRUMENT_GATED`, `INSTRUMENT_UNGATED` | none |
| `DEFAULT_DECLARED` | `recovery_bps:int`, `recovery_session:int` |
| `RECOVERY_PAID` | `recovery_bps:int` (pays `recovery_bps / 10000` of face per unit held) |
| `SETTLEMENT_DELAYED` | `extra_sessions:int`; applies to unsettled `SALE_PROCEEDS` receivables of `Event.instrument_id` (all instruments if `None`) due on or after the event session |
| `PRICE_MISSING`, `PRICE_INVALID` | `duration_sessions:int` |

### 5.5 Account state (runtime, `domain/account.py`)

```python
@dataclass(slots=True)
class Position:    instrument_id: str; quantity: int; carrying_value_paise: int; acquired_session: int
@dataclass(slots=True)
class Receivable:  receivable_id: str; kind: str; amount_paise: int; due_session: int; instrument_id: str | None

@dataclass(slots=True)
class AccountState:
    account_id: str
    version: int                              # +1 on every state-changing record (below)
    profile: ClientProfile                    # active profile
    cash_paise: int
    positions: dict[str, Position]            # sorted by instrument_id when hashed
    receivables: list[Receivable]             # sorted by (due_session, receivable_id) when hashed
    journal: dict[str, int]                   # account name -> signed balance in paise (section 8.8)
    compliance_state: ComplianceState
    breach_origin: BreachOrigin | None
    breach_since_session: int | None
    grandfather_baseline: dict[str, int]      # key "R12|ISSUER_X" -> baseline violation (6.7)
    last_cure_attempt_session: int | None
    infeasible_streak: int
    cum_cost_paise: int                       # for R22
    nav_sum_paise: int                        # BigInt: sum of session-close NAVs so far, for R22 (updated at VALUATION)
```

`version` increments on: executed basket (`TXN`), deposit, withdrawal, profile change, coupon, maturity, recovery, settlement posting, ruleset activation affecting baselines. It does **not** increment on mark-to-market or compliance state classification.

`state_hash = sha256(PREFIX_STATE || canonical_bytes(state_for_hash))`, with `state_for_hash` exactly this object (keys sorted by the canonical encoder; lists in the order stated):

```json
{
  "account_id": "C001",
  "version": 12,
  "profile": {"client_id": "C001", "profile_version": 1},
  "cash_paise": 1000000,
  "positions": [{"instrument_id": "...", "quantity": 0, "carrying_value_paise": 0, "acquired_session": 0}],
  "receivables": [{"receivable_id": "...", "kind": "SALE_PROCEEDS", "amount_paise": 0, "due_session": 0, "instrument_id": null}],
  "journal": {"CASH": 0, "HOLDINGS_MV": 0, "RECEIVABLES": 0, "FEES_EXPENSE": 0, "CLIENT_CAPITAL": 0, "PNL": 0},
  "compliance_state": "COMPLIANT",
  "breach_origin": null,
  "breach_since_session": null,
  "grandfather_baseline": {"R12|ISSUER_X": "0"},
  "last_cure_attempt_session": null,
  "infeasible_streak": 0,
  "cum_cost_paise": 0,
  "nav_sum_paise": "0"
}
```

`positions` is sorted by `instrument_id`; `receivables` by `(due_session, receivable_id)`; `grandfather_baseline` values and `nav_sum_paise` are `BigInt` decimal strings; all other integers stay below 2^53. `state_hash` intentionally covers **every** field, including the compliance fields and the journal, so it changes at `VALUATION` and `SWEEP` even though `version` does not; approvals bind `account_version` plus the snapshot id and are valid for one session (5.9).

### 5.6 Market snapshot and agent view (`domain/market.py`)

```python
class InstrumentQuote(Frozen):
    instrument_id: str
    status: InstrumentStatus
    price_state: PriceState
    price_as_of_session: int
    dirty_price: Decimal | None             # per 100 face (PER_100_FACE) or per unit in paise (PER_UNIT_PAISE)
    clean_price: Decimal | None
    accrued_per_100: Decimal | None
    yield_: Decimal | None                  # JSON key is "yield" (alias)
    mod_duration_milli: int
    rating_ord: int | None                  # last PUBLISHED rating (agencies lag the market, 7.5); None = unrated
    rating_available_session: int           # session in which `rating_ord` was published
    half_spread_bps: int
    capacity_buy_units: int
    capacity_sell_units: int

class MarketSnapshot(Frozen):
    snapshot_id: str                        # "M-{session:04d}"
    session: int
    date: date
    quotes: tuple[InstrumentQuote, ...]     # sorted by instrument_id
    snapshot_hash: str                      # sha256 over canonical_bytes({snapshot_id, session, date, quotes}); excludes snapshot_hash itself and everything hidden
```

The **hidden** part (true regime label, scheduled-but-unannounced shocks) is written to `market_hidden.jsonl` for analysis only. It is never part of `snapshot_hash`, never given to agents, and a test asserts `AgentView` contains no field derived from it.

`AgentView(snapshot, session)` filters every quote and event by `available_session <= session` and exposes pending announced rule changes.

### 5.7 Trades

```python
class TradeLeg(Frozen):
    instrument_id: str
    side: Side
    quantity: int                           # > 0
    limit_price: Decimal                    # BUY: maximum execution price; SELL: minimum

class TradeBasket(Frozen):
    basket_id: str
    account_id: str
    agent_id: str
    purpose: Purpose
    legs: tuple[TradeLeg, ...]              # 1..20 legs
    based_on_account_version: int
    based_on_snapshot_id: str
    idempotency_key: str                    # == basket_id
    trigger_codes: tuple[str, ...]          # structured reasons, for example ("DRIFT", "DOWNGRADE")
```

A basket is the unit of approval and execution: all legs execute atomically or none do. Structural rules: legs unique per `(instrument_id, side)`, no instrument on both sides, quantities positive integers.

### 5.8 Rule results and verdicts

```python
class RuleResult(Frozen):
    rule_id: str
    rule_version: int
    key: str                                # component key: issuer id, sector, instrument id, or ""
    status: RuleStatus
    applicable: bool                        # False when the threshold is None; status is then PASS
    measure: BigInt | None                  # exact integer in `unit` (decimal string in JSON)
    limit: BigInt | None
    violation: BigInt                       # >= 0, same unit family as measure; 0 for PASS and UNKNOWN
    unit: str                               # "paise", "paise_bps", "paise_milli_years", "bps", "count"
    reason_code: str                        # "{rule_id}.{CODE}", for example "R12.ISSUER_EXCEEDED"

class BasketVerdict(Frozen):
    basket_id: str
    decision: Literal["APPROVE", "REJECT"]
    cure_mode: bool
    before: tuple[RuleResult, ...]          # sorted by (rule_id, key)
    after: tuple[RuleResult, ...]           # sorted by (rule_id, key)
    failed: tuple[str, ...]                 # failing "rule_id|key" components
    evidence_hash: str                      # sha256(canonical(before, after, ruleset_hash, account_version, snapshot_id))
```

### 5.9 Approval payload (signed)

```python
class ApprovalPayload(Frozen):
    approval_id: str
    basket_id: str
    account_id: str
    account_version: int
    ruleset_id: str
    ruleset_version: int
    ruleset_hash: str
    market_snapshot_id: str
    legs: tuple[ApprovedLeg, ...]           # instrument_id, side, quantity, limit_price (exactly as evaluated)
    reservation_ids: tuple[str, ...]
    nonce: str
    issued_session: int
    expires_session: int                    # == issued_session by default
    evidence_hash: str                      # links to the verdict

class SignatureEnvelope(Frozen):
    approval_id: str
    payload_hash: str                       # sha256(PREFIX_APPROVAL || canonical_bytes(payload))
    signature_b64: str                      # Ed25519 over the same bytes
    key_id: str
```

`ApprovedBasket` (runtime) wraps `ApprovalPayload` and the envelope. Only `compliance/approvals.py` can construct it (8.3). The signature file is separate from the ledger (D6).

### 5.10 Messages and permissions

```python
class AgentMessage(Frozen):
    message_id: str; causation_id: str | None; account_id: str | None
    account_version: int | None; session: int
    sender_role: Role                       # PROFILING, ALLOCATION, RISK, REBALANCING, CURE_PLANNER, GATE, EXECUTOR, ESCALATION, ORCHESTRATOR
    type: MessageType
    schema_version: int
    payload: dict
    trace: tuple[str, ...]                  # decision rationale codes
```

| Message type | Allowed senders |
|---|---|
| `ConstraintSetPublished` | PROFILING |
| `TargetPortfolioProposed` | ALLOCATION |
| `RiskAssessmentPublished` | RISK |
| `TradeBasketProposed` | REBALANCING (purposes REBALANCE, DEPLOY_CASH, RAISE_CASH), CURE_PLANNER (purposes CURE, EXIT) |
| `HeadroomResponse` | GATE (advisory only) |
| `ApprovalDecisionMade` | GATE |
| `ExecutionReported` | EXECUTOR |
| `CaseOpened`, `CaseUpdated` | ESCALATION |

Any other sender/type pair raises `UnauthorizedMessage`, writes an `INCIDENT` ledger record and is dropped.

### 5.11 Ledger records

Every record has the envelope `{seq, session, type, payload, prev_hash, hash}`. `type` values and payloads:

| Type | Payload (summary) |
|---|---|
| `RUN_HEADER` | schema versions, master seed, config hash, ruleset hashes, instrument book hash, client set hash, calendar hash, key id and public key, fsync policy |
| `SESSION_OPEN` | session, date, snapshot id and hash |
| `EVENT_APPLIED` | the applied `Event`, `applied_paise` (for deposits and withdrawals), resulting account version |
| `RULESET_ACTIVATED` | ruleset id, version, hash, effective session, per-account baseline changes |
| `VALUATION` | per account: NAV, holdings value, cash, receivables, `valuation_uncertain`, MARK posting |
| `SWEEP` | per account: compliance state, origin, failing components, UNKNOWN components |
| `STATE_TRANSITION` | account, from, to, origin, reason |
| `PROPOSAL` | the basket as submitted, agent trace |
| `PREFILTER_DROP` | basket id, failing prefilter components |
| `LIQUIDITY_CLEARED` | instrument, side, capacity, demands, allocations, `cursor_before`, `cursor_after` |
| `VERDICT` | `BasketVerdict` |
| `APPROVAL` | `ApprovalPayload`, `payload_hash` |
| `TXN` | approval id, executed legs with execution price, value, fee, postings, `state_hash_after`, version after |
| `EXEC_REJECTED` | approval id, failed validation check |
| `CASE_OPENED`, `CASE_UPDATED` | case file |
| `SETTLEMENT`, `COUPON`, `MATURITY`, `RECOVERY_PAYMENT` | postings and receivable ids |
| `SOFT_ALERT` | account, soft rule id (R21 or R22), measure, limit, unit |
| `SESSION_CLOSE` | per-account `state_hash`, trial balance totals, record count |
| `CHECKPOINT` | seq, hash, key id (signature in the checkpoint file) |
| `INCIDENT` | kind, details |
| `WAL_RECOVERY` | torn-tail truncation details |

### 5.12 Evidence package (files written to `results/`)

`run_manifest.json`, `initial_state.json` (clients, instruments, legacy holdings), `rules.json` (all ruleset versions with hashes), `config.json` (effective run config), `market_snapshots.jsonl` (public quotes per session), `market_hidden.jsonl`, `external_events.jsonl`, `ledger.jsonl`, `signatures.jsonl`, `checkpoints.jsonl`, `public_key.pem`, `summary.json`, `client_results.json`, `trade_history.jsonl`, `compliance_events.jsonl`, `cases.jsonl`, `benchmark_results.csv` (when run), `report.html`. `atlas verify` needs only: manifest, initial state, rules, config, snapshots, external events, ledger, signatures, checkpoints, public key.

---

## 6. Compliance specification (FROZEN)

### 6.1 Evaluation model

- Every rule returns `RuleResult`s with a tri-state status. `UNKNOWN` is returned whenever the data needed is missing, invalid or too stale. `UNKNOWN` is **never** treated as `PASS`.
- A rule has a **phase**: `trade` (evaluated on the candidate post-basket state during gating), `state` (evaluated by the daily sweep on the current state), `execution` (evaluated by the executor), `clearing` (liquidity), or `lifecycle`. Several rules have both `trade` and `state` phases: they use the same formula on different states.
- A rule is **hard** (can block) or **soft** (advisory, never blocks, excluded from verifier re-evaluation except for presence).
- A rule is **applicable** to an account if its effective threshold is not `None` (effective threshold = the stricter of the client value and the global ruleset value, see the catalogue). If not applicable it returns `PASS` with `applicable=False` and needs no data.
- Component: a `(rule_id, key)` pair. Per-key rules (issuer, sector, instrument, position eligibility) produce one result per key present in the before or after state.

### 6.2 Measures (exact integer definitions)

For an account at a valuation snapshot:

- `V_i` = position value in paise, from `core.money.position_value(instrument, quantity, dirty_price)`.
- `RECV` = sum of receivable amounts.
- `NAV = cash + sum(V_i) + RECV`.
- `liquid = cash + sum over positions with liquidity_tier <= 2 of floor(V_i * (10000 - haircut_bps[tier]) / 10000)`, haircuts from `configs/costs_liquidity.yaml` (defaults: tier 1 = 0, tier 2 = 200). Receivables are excluded.
- Sovereign instruments are those with `initial_rating_ord`/current rating `SOV` (0).
- Exposure sets (all in paise, positions only, cash excluded):
  - issuer k: `E_issuer(k) = sum V_i` over non-`issuer_exempt` instruments with `issuer_id = k`;
  - sector s: same with `sector = s`;
  - instrument i: `V_i` for non-`instrument_exempt` instruments;
  - growth: sum over `is_growth`;
  - low-rated: sum over `rating_applicable` and `rating_ord >= lowrated_threshold_ord` (global, default 5, meaning A+ and below) and not `instrument_exempt`;
  - illiquid: sum over `liquidity_tier = 4`.
- Duration numerator: `DURNUM = sum(V_i * mod_duration_milli_i)`.
- Ratio rule (upper bound): breach iff `10_000 * E > limit_bps * NAV`; violation = `max(0, 10_000 * E - limit_bps * NAV)`, unit `paise_bps`. If `NAV <= 0`: breach iff `E > 0`, violation = `10_000 * E`.
- Lower-bound rule (R16): breach iff `10_000 * liquid < min_bps * NAV`; violation = `max(0, min_bps * NAV - 10_000 * liquid)`. If `NAV <= 0`: pass.
- Eligibility rules (R06 to R10): one component per held instrument; `measure = V_i`, `limit = 0`, `violation = V_i` if ineligible else 0, unit `paise`.
- NAV under data uncertainty (6.9): only components that use the uncertain datum become `UNKNOWN`. Other ratio components are still evaluated, with a **directional** NAV: upper-bound rules (R11 to R15, R18, R20) use `NAV` as computed (positions at the marked-down values, which can only make `N` smaller and the check stricter); lower-bound rules (R16, R17) use `NAV + markdown_total` (the markdown undone, which makes `N` larger and the check stricter). `markdown_total` is carried in the `VALUATION` record.
- R17 (unit `paise`): `measure = OBL`, `limit = liquid`, `violation = max(0, OBL - liquid)`.

### 6.3 Candidate state for a basket (deterministic)

1. Validate structure (5.7). Failure returns `REJECT` with reason `STRUCT.INVALID`.
2. Order legs: SELL legs by `instrument_id`, then BUY legs by `instrument_id`.
3. For each leg compute execution price `exec = quantize6(dirty * (1 +/- half_spread_bps / 10000))` (plus for buys, minus for sells), leg value `= position_value(instrument, quantity, exec)`, fee `= half_even(value * fee_bps / 10000)` with `fee_bps` by class from config. The half-spread comes **only** from the quote (`InstrumentQuote.half_spread_bps`); fees and settlement lags come from `configs/costs_liquidity.yaml`; the FD premature-closure penalty, fee base and rounding order are exactly those of 8.5, which is authoritative for execution arithmetic.
4. BUY: `cash -= value + fee`, position increases. SELL: position decreases, a `SALE_PROCEEDS` receivable of `value - fee` (minus the FD premature penalty where applicable) is created due at `session + settlement_lag`. Sale proceeds are **not** available for buys in the same basket.
5. Value positions at the **valuation marks** (not execution prices) to produce the candidate `NAV'`. Spread and fees therefore reduce NAV.
6. Evaluate trade rules per leg and state rules on the candidate state.

### 6.4 The cure criterion

Let `v_c(S)` be the *effective* violation of component `c` on state `S` (6.7: violation net of any grandfather baseline). Let `C` be the union of hard state-rule components present in `S` or `S'`; a missing component has violation 0.

- **Mode selection (rule R24).** If the account state is `BREACH_DETECTED`, `CURING`, `INFEASIBLE` or `ESCALATED`, or the basket purpose is `CURE` or `EXIT`, the basket is evaluated in **cure mode**. Otherwise in **normal mode**.
- **Normal mode** accepts iff all trade rules pass and **every** hard state-rule component on `S'` is `PASS` (no `BREACH`, no `UNKNOWN`).
- **Cure mode** accepts iff all of:
  1. all trade rules (R01 to R04, R19, R23) pass;
  2. for every component `c`: `v_c(S') <= v_c(S)` (no worsening anywhere, including components that were 0);
  3. progress: there exists a component `c` with `v_c(S) > 0` and `v_c(S') < v_c(S)` (strict improvement of a violated component), **or** a component that is `UNKNOWN` in `S` and `PASS` in `S'` (resolution of an unknown, for example by selling an unrated holding that has a fresh price);
  4. no component is `UNKNOWN` in `S'` that was not `UNKNOWN` in `S`;
  5. if any hard component is `UNKNOWN` in `S`, the basket is **sell-only** (no BUY leg).
- No weighted distance, no normalization across units, no netting between components. This is deliberate: a large improvement in one component can never mask the worsening of another. A basket that makes `S'` fully compliant satisfies conditions 2 and 3 automatically when `S` had a violation.
- `UNKNOWN` has violation 0, so by itself it cannot show progress through criterion 3's first alternative. The account is therefore *frozen* only when no progress is possible: if every remaining problem is an `UNKNOWN` that cannot be resolved (for example a holding with a missing price cannot be sold under R04), no basket can satisfy criterion 3 and no approvals are issued until the data returns. An account with both a known breach and an `UNKNOWN` component can still be cured by sell-only baskets that strictly reduce the known breach (the `UNKNOWN` stays and is not worsened).

### 6.5 Rule catalogue

Notation: `E` exposure, `L` limit in bps, `N` NAV. "Stricter of" for a threshold means: for caps the minimum, for floors the maximum, for rating ordinals the minimum. `global_*` values come from `policies/ruleset_vN.yaml`. Component key in brackets. Prefilter = included in the non-authoritative prefilter (6.8).

| ID | Name | Phase | Class | Prefilter | Check | Threshold source | Missing or invalid data |
|---|---|---|---|---|---|---|---|
| R01 | No shorting | trade | hard | no | for every SELL leg, `quantity <= position.quantity`; resulting holdings `>= 0` | none | position unknown: BREACH |
| R02 | Cash non-negative | trade | hard | no | `cash' >= 0` after buy values and fees (6.3) | none | n/a |
| R03 | Lot size and minimum ticket | trade | hard | no | `quantity % lot_size == 0` and `leg_value >= min_ticket_paise`; a SELL that liquidates the entire position is exempt from both | instrument attributes | invalid instrument: BREACH |
| R04 | Tradable instrument with usable price [instrument] | trade | hard | yes (the entire rule: status and price checks) | `status = ACTIVE` for **both** BUY and SELL (`SUSPENDED`, `GATED`, `DEFAULTED` or `MATURED` is BREACH, `R04.INSTRUMENT_NOT_TRADABLE`); `price_state = FRESH` and `dirty_price` present and `> 0` (`clean_price` and `accrued_per_100` are not required) | stale limits in config | `price_state != FRESH`, or `dirty_price` missing or not positive: UNKNOWN (`R04.PRICE_UNUSABLE`), treated as reject |
| R05 | Approval validity | execution | hard | n/a | signature, binding, version, ruleset hash, snapshot, nonce unused, not expired (8.3) | none | any failure: reject |
| R06 | Permitted asset class [instrument] | trade, state | hard | yes | `asset_class in profile.permitted_asset_classes`; violation `V_i` if not | `permitted_asset_classes` | n/a |
| R07 | Excluded issuer or sector [instrument] | trade, state | hard | yes | `issuer_id not in excluded_issuers` and `sector not in excluded_sectors`; violation `V_i` if excluded | `excluded_*` | n/a |
| R08 | Minimum rating [instrument] | trade, state | hard | yes | for `rating_applicable`: `rating_ord <= threshold`; violation `V_i` if worse | stricter of `min_rating_ord` and `global_min_rating_ord` | rating `None` on a rating-applicable instrument: UNKNOWN |
| R09 | Maximum remaining tenor [instrument] | trade, state | hard | yes | for instruments with `maturity_date`: `remaining_days = (maturity_date - session_date).days` (calendar days; values `<= 0` are ignored because matured positions are removed at step 1); breach iff `remaining_days * 12 > max_tenor_months * 365` (integer arithmetic); `measure = V_i`, `limit = 0`, `violation = V_i`, unit `paise` | stricter of `max_tenor_months` and `global_max_tenor_months` | invalid date: UNKNOWN |
| R10 | Risk-level ceiling [instrument] | trade, state | hard | yes | `risk_level <= profile.risk_tier`; violation `V_i` if above | `risk_tier` | n/a |
| R11 | Growth-asset cap | trade, state | hard | no | `10000 * E_growth <= L * N` | stricter of `max_growth_bps` and `global_max_growth_bps` | any growth position with price UNKNOWN: UNKNOWN |
| R12 | Issuer exposure [issuer] | trade, state | hard | no | `10000 * E_issuer(k) <= L * N` | stricter of `max_issuer_bps` and `global_max_issuer_bps` | position price UNKNOWN: UNKNOWN for that issuer |
| R13 | Sector exposure [sector] | trade, state | hard | no | `10000 * E_sector(s) <= L * N` | stricter of `max_sector_bps` and `global_max_sector_bps` | as R12 |
| R14 | Single-instrument exposure [instrument] | trade, state | hard | no | `10000 * V_i <= L * N` for non-exempt instruments | stricter of `max_instrument_bps` and `global_max_instrument_bps` | as R12 |
| R15 | Low-rated bucket cap | trade, state | hard | no | `10000 * E_lowrated <= L * N` | stricter of `max_lowrated_bps` and `global_max_lowrated_bps` | rating `None` on a rating-applicable position: UNKNOWN |
| R16 | Liquid buffer | trade, state | hard | no | `10000 * liquid >= L * N` (lower bound) | stricter (larger) of `min_liquid_bps` and `global_min_liquid_bps` | position price UNKNOWN: UNKNOWN |
| R17 | Liquidity coverage | trade, state | hard | no | `OBL <= liquid`, where `OBL` = sum of scheduled withdrawals with `session` within `liquidity_coverage_sessions` sessions ahead **and** `available_session <= session`; unit `paise`, violation `max(0, OBL - liquid)` | `liquidity_coverage_sessions` | n/a |
| R18 | Illiquid share cap | trade, state | hard | no | `10000 * E_illiquid <= L * N` | stricter of `max_illiquid_bps` and `global_max_illiquid_bps` | as R12 |
| R19 | Shared capacity | clearing | hard | n/a | for each `(instrument, side, session)`: `sum(allocated) <= capacity`; the gate verifies each leg `quantity <= reserved quantity` | market snapshot capacity | capacity missing: reject |
| R20 | Portfolio modified duration | trade, state | hard | no | `DURNUM <= max_duration_milli * N` | stricter of `max_duration_milli` and `global_max_duration_milli` | duration missing for a position: UNKNOWN |
| R21 | Tail-risk (CVaR) limit | state | **soft** | no | CVaR is a positive loss in bps of NAV at confidence 0.95 over the 21-session scenario horizon (`configs/optimizer.yaml`), converted from float to integer with `ceil` (never understated); unit `bps`; breach iff `cvar_bps > limit`; computed by the Risk agent; on breach an alert is recorded and the optimizer is re-triggered | stricter of `cvar_limit_bps` and optional `global_max_cvar_bps` (default `null`) | n/a (advisory) |
| R22 | Cost budget | state | **soft** | no | `cum_cost_paise * 10000 * 252 <= cost_budget_bps_per_year * nav_sum_paise` (average NAV times elapsed years equals `nav_sum_paise / 252`); unit `paise_bps` | `cost_budget_bps_per_year` | n/a (advisory) |
| R23 | Profile validity | trade | hard | yes | active profile version and `effective_from_session <= session <= valid_until_session` (a missing upper bound means open-ended). There is no confirmation step: the optional LLM parser is tighten-only and applied automatically as a new profile version (8.10) | profile | invalid: reject |
| R24 | Cure-only mode | trade | hard | yes (BUY legs of non-CURE baskets in cure mode) | mode selection and criterion of 6.4 | none | n/a |
| R25 | Escalation timer | lifecycle | hard | no | an account in `BREACH_DETECTED`, `CURING` or `INFEASIBLE` longer than `cure_window_sessions` (or `exit_deadline_sessions` for EXIT rules) moves to `ESCALATED` and a case is opened | profile | n/a |

Soft rules (R21, R22) are never evaluated by the gate and are not re-evaluated by the verifier; their recorded values are advisory outputs of the Risk agent. They travel in `RiskAssessmentPublished.soft_results` and are written as `SOFT_ALERT` ledger records on breach; `SWEEP` records carry hard rules only. The verifier checks only that a `SOFT_ALERT` is not malformed.

### 6.6 Compliance state machine

States: `COMPLIANT`, `AT_RISK`, `BREACH_DETECTED`, `CURING`, `INFEASIBLE`, `ESCALATED`. Evaluated by the sweep (step 4 of the session) and by execution results.

| From | To | Condition |
|---|---|---|
| COMPLIANT | AT_RISK | all hard components PASS and some ratio component utilization `>= at_risk_bps` (default 9000), where utilization bps = `10000 * 10000 * E // (L * N)` |
| COMPLIANT or AT_RISK | BREACH_DETECTED | any hard component BREACH or UNKNOWN at the sweep. UNKNOWN is treated as a breach with origin `OPERATIONAL` for state purposes |
| BREACH_DETECTED | CURING | a cure basket executed and some component is still violated |
| BREACH_DETECTED or CURING | COMPLIANT or AT_RISK | all hard components PASS at the sweep |
| BREACH_DETECTED or CURING | INFEASIBLE | the cure planner found no basket satisfying 6.4 for `infeasible_after_sessions` consecutive sessions (default 3); a case is opened in the same session |
| INFEASIBLE | CURING | a later cure basket is found and executes |
| BREACH_DETECTED, CURING or INFEASIBLE | ESCALATED | time in breach exceeds `cure_window_sessions` (or the EXIT deadline); a case is opened or updated |
| ESCALATED | CURING or COMPLIANT | cure resumes or the sweep passes |

Breach origin is assigned by precedence when a breach first appears: `RULE_INDUCED` (a ruleset activated this session) > `PROFILE_INDUCED` (profile update applied) > `FLOW_INDUCED` (deposit or withdrawal applied) > `MARKET_INDUCED` (price, rating, default or liquidity event) > `OPERATIONAL` (data UNKNOWN). A breach appearing after a gate-approved execution with no other cause would be `TRADE_INDUCED`; this must never occur, and if it does the run records an `INCIDENT` and `InvariantViolation`.

### 6.7 Rule changes and grandfathering

A ruleset change has an announcement session `a`, an effective session `e >= a`, and per rule an `on_change` policy (`GRANDFATHER`, `CURE`, `EXIT`) plus `cure_window_sessions` and `exit_deadline_sessions`.

- **From `a` to `e - 1`:** the current ruleset remains authoritative. In addition, no basket may **increase** any violation component that the pending ruleset would flag (`pre_effective_purchase_block`, default on).
- **At `e` (step 1 of the session):** the new ruleset is activated (`RULESET_ACTIVATED`); every account is re-evaluated.
  - `GRANDFATHER`: for each newly violated component the baseline `b_c` is set to the current violation. Effective violation is `max(0, v_c - b_c)`. After every sweep `b_c = min(b_c, v_c)` (it can only ratchet down). Existing positions may stay, may not grow, and the component stays compliant while `v_c <= b_c`.
  - `CURE`: baseline 0, the account moves to `BREACH_DETECTED` with origin `RULE_INDUCED`, cure window starts at `e`.
  - `EXIT`: like CURE but the cure planner must propose full exits of ineligible positions (purpose `EXIT`) and R25 uses `exit_deadline_sessions`.
- Approvals issued under an earlier ruleset fail R05 (ruleset hash mismatch). Agents re-propose.
- Both the announcement and effective events are external events with explicit `available_session`.

### 6.8 Prefilter and headroom (advisory, never authoritative)

- **Prefilter** runs only the rules flagged `prefilter` on BUY legs, before liquidity clearing, so that an obviously ineligible basket does not consume shared capacity. It returns PASS, BREACH or UNKNOWN; BREACH or UNKNOWN drops the basket (`PREFILTER_DROP` record). It never issues an approval and never mutates state. The authoritative gate re-runs everything on the exact allocated quantities.
- **Headroom** (`compliance/headroom.py`): `max_buy_quantity(account, instrument_id, snapshot) -> int` returns the largest lot-multiple quantity whose single-leg BUY basket would pass the authoritative evaluation in dry-run. Because a pure BUY with sufficient cash is monotone for every upper-bound exposure rule, cash and liquid-buffer rule, the search is a binary search over lot multiples, with the lower bound `min_ticket` check done afterwards (the feasible set is `{0}` or `[q_min, q_max]`). In cure mode, headroom for BUYs is 0. `max_sell_quantity` is `min(position, capacity)`. Results are bound to `(account_version, snapshot_id)`, carry no authority, and are re-validated by the gate. Where monotonicity cannot be assumed (baskets, multi-leg), agents must not use headroom as a guarantee.

### 6.9 Data-quality policy (G7)

| Condition | Valuation | Trading | Compliance |
|---|---|---|---|
| Fresh price | normal | allowed | normal |
| Stale price (age above class threshold, below `max_valuation_age`) | last valid mark reduced by `min(cap, per_session * stale_sessions)` bps (defaults 10 bps per session, cap 300), `valuation_uncertain=True` | R04 UNKNOWN, no trade in that instrument | rules using that position evaluate with the marked-down value and are flagged |
| Price missing or invalid, or age above `max_valuation_age` (default 20) | carrying value reduced by the cap | no trade | components using the position: UNKNOWN, account frozen (6.4), case after 3 sessions |
| Rating `None` on a rating-applicable instrument | normal | BUYs rejected (R08 UNKNOWN) | R08 and R15 UNKNOWN for holdings |
| Instrument `SUSPENDED`, `GATED`, `DEFAULTED` | last valid mark (defaulted: recovery mark) | R04 reject | normal on the marked value |
| Missing optional metadata not used by any applicable rule | n/a | n/a | no effect |
| Inconsistent instrument data (for example maturity before issue) | n/a | affected instrument not tradable | instrument quarantined, case opened |

### 6.10 Explanations and reason codes

`compliance/explain.py` renders any `RuleResult` as a one-line human-readable string including rule id, key, measure, limit and unit, used in verdicts, case files and the HTML report. Reason codes follow `{rule_id}.{CODE}` (catalogue below); the full code list lives in `contracts/results.py` and `docs/data_dictionary.md`.


**Reason-code catalogue** (defined in `contracts/results.py`; `{rule}.DATA_UNKNOWN` is the generic code for any UNKNOWN result):

| Rule | Codes |
|---|---|
| structural | `STRUCT.INVALID` |
| R01 | `R01.SHORT_SALE` |
| R02 | `R02.CASH_NEGATIVE` |
| R03 | `R03.LOT_SIZE`, `R03.MIN_TICKET` |
| R04 | `R04.INSTRUMENT_NOT_TRADABLE`, `R04.PRICE_UNUSABLE` |
| R05 (executor `failed_check`) | `signature`, `payload_hash`, `legs`, `nonce`, `account_version`, `ruleset_hash`, `snapshot`, `expired`, `reservation`, `price_limit` |
| R06 to R10 | `R06.CLASS_NOT_PERMITTED`, `R07.ISSUER_EXCLUDED`, `R07.SECTOR_EXCLUDED`, `R08.RATING_BELOW_FLOOR`, `R08.RATING_UNKNOWN`, `R09.TENOR_EXCEEDED`, `R09.DATE_INVALID`, `R10.RISK_LEVEL_EXCEEDED` |
| R11 to R18 | `R11.GROWTH_EXCEEDED`, `R12.ISSUER_EXCEEDED`, `R13.SECTOR_EXCEEDED`, `R14.INSTRUMENT_EXCEEDED`, `R15.LOWRATED_EXCEEDED`, `R16.LIQUID_BUFFER_SHORT`, `R17.COVERAGE_SHORT`, `R18.ILLIQUID_EXCEEDED` |
| R19 | `R19.CAPACITY_EXCEEDED` |
| R20 to R25 | `R20.DURATION_EXCEEDED`, `R21.CVAR_EXCEEDED`, `R22.COST_BUDGET_EXCEEDED`, `R23.PROFILE_INVALID`, `R24.WORSENS_COMPONENT`, `R24.NO_PROGRESS`, `R24.NEW_UNKNOWN`, `R24.BUY_IN_CURE_MODE`, `R25.ESCALATED` |

---

## 7. Simulation specification

Owner: WS-A (code), WS-0 (config files). Numeric defaults are in Appendix A and live in `configs/`.

### 7.1 Principles

- The simulator is a function of `(config, master_seed, session)`. It never reads agent or account state.
- It produces, per session: a public `MarketSnapshot`, a hidden record (true regime, true ratings), and a list of `Event`s (market-wide events, client events, rule events).
- No instrument, issuer or client identifier appears in code. Fixtures and scenarios select instruments by **attribute selectors** (for example `{asset_class: CORP_BOND, rating_ord: 6, rank: 0}` meaning "the first such instrument in sorted id order"), so they work on any universe, including the out-of-sample one.

### 7.2 Sessions and horizon

- Sessions are 0-based integers `0..N-1`; session 0 is the opening market and the first valuation.
- Legacy positions get `acquired_session = 0`. Their `carrying_value_paise` is established by the first `VALUATION` (cost basis equals the session-0 market value).
- At the final session close, unsettled receivables stay on the books at face value and count in NAV. No post-horizon sessions are simulated. A receivable's `due_session` may exceed `N-1`.

### 7.3 Random streams (D1)

| Component | Stream parts |
|---|---|
| Universe generator | `("universe",)` |
| Client generator | `("clients", "gen", index)` |
| Client events | `("clients", "events", client_id)` |
| Market factors | `("market", "factors", session)` |
| Regime chain | `("market", "regime", session)` |
| Ratings and defaults | `("market", "credit", session)` |
| Idiosyncratic spreads | `("market", "idio", session)` |
| Equity and gold | `("market", "equity", session)` |
| Optimizer scenarios | `("opt", "scenarios", session)` |
| Scenario tie-breaks | `("scenario", name, session)` |

Each stream is consumed by exactly one component.

### 7.4 Pricing (`pricing/`)

All pricing is in `Decimal` with the context from `core/decimal_ctx.py`.

- **Year fractions.** `30/360` (US/NASD style, day counts capped at 30) and `ACT/365F` (actual days divided by 365).
- **Coupon schedule.** Coupon dates are generated backward from `maturity_date` every `12 / coupon_frequency` months; payment dates adjust to the next business day (following convention) using the calendar; accrual periods use unadjusted dates.
- **Accrued interest per 100 face.** `100 * coupon_rate * yearfrac(last_coupon, settlement_date)` with the instrument's day count. Settlement date equals the session date.
- **Coupon bond dirty price from yield `y`** (annual, compounded at the coupon frequency `f`): `dirty = sum_k CF_k / (1 + y/f)^(f * t_k)`, where `t_k = yearfrac(settlement, coupon_date_k)` under the day count, `CF_k = 100 * coupon_rate / f` and `+100` at maturity. `clean = dirty - accrued`.
- **Zero-coupon and T-bills** (`coupon_frequency = 0`): `dirty = 100 / (1 + y * t)` with `t` in ACT/365F years; accrued is 0.
- **Modified duration.** `D_mac = sum_k(t_k * PV_k) / dirty`; `D_mod = D_mac / (1 + y/f)` (zero coupon: `t / (1 + y*t)`). Stored as `mod_duration_milli`, half-even rounded.
- **FD receipt model.** `dirty = 100 * (1 + fd_rate * days_since_issue / 365)`, duration 0.
- **Funds, equity, gold.** Price per unit in paise from the simulated NAV path (7.5); `PER_UNIT_PAISE` prices are quantized to 6 dp like all prices. Debt-fund duration is `fund_model.modeled_duration_milli`; liquid funds use 100.
- **Position value.** `core.money.position_value`: `PER_100_FACE`: `half_even(quantity * face_value_paise * dirty / 100)`; `PER_UNIT_PAISE`: `half_even(quantity * price)`.
- **Yield solver** (`yield_solver.py`): bisection on `[0, 1]` to `1e-10`, used by tests and by independent fixtures only.
- **Required fixtures** (hand-verifiable identities, written as tests): a 30/360 semiannual bond priced at its coupon rate on a coupon date has dirty price exactly 100; zero-coupon price times `(1 + y*t)` equals 100; yield-to-price-to-yield round trip within `1e-9`; accrued interest is 0 on a coupon date and approaches a full coupon the day before the next; a leap-year ACT/365F case; maturity-day price equals 100 plus final coupon; irregular first period. Fixtures are independent of the pricing code (written from the formulas above).

### 7.5 Market model (`simulation/`)

- **Regimes.** `CALM`, `RATE_SHOCK`, `CREDIT_CRUNCH`; daily Markov chain from `market_model.yaml`; starts in `CALM`; a scenario's regime schedule overrides the chain on its sessions. The regime is **hidden**.
- **Yield curve.** Nelson–Siegel zero rate `z(m) = b0 + b1 * (1 - e^{-m/tau}) / (m/tau) + b2 * ((1 - e^{-m/tau}) / (m/tau) - e^{-m/tau})`, `tau = 2.0` years. Factors `b0, b1, b2` follow `b_{t+1} = b_t + kappa * (mu_regime - b_t) + sigma_regime * eps`, with `eps` drawn jointly (Cholesky of the correlation matrix in the config) with the spread, equity and gold shocks. Scenario shocks add to the factor level.
- **Credit spreads.** `spread_{r,i,t} = s0(r) * exp(g_t) + u_{i,t}` in bps, where `s0(r)` is the base spread of the issuer's **true** rating, `g_t` is a common log multiplier following an OU process with regime-dependent mean, and `u_{i,t}` is an issuer-specific OU term. Corporate yield `= z(maturity) + spread`, clipped to `[0.01%, 60%]`.
- **Ratings.** Each issuer has a true rating that migrates by daily Bernoulli draws (annual probabilities scaled to daily, regime multipliers in the config). The **published** rating lags by `rating_lag_sessions` (default 5): the market (spreads) leads, the agencies follow. A published change is a `RATING_CHANGED` event with `event_session = available_session = publication session`.
- **Defaults.** Daily hazard `1 - (1 - PD_annual(rating, regime))^(1/252)`. On default: `DEFAULT_DECLARED {recovery_bps, recovery_session}`; every instrument of that issuer becomes `DEFAULTED`, its mark is `recovery_bps / 100` per 100 face (clean, no accrued), coupons stop, and at `recovery_session` (default declaration + 60 sessions) a `RECOVERY_PAID` event pays `recovery_bps / 10000` of face per unit and the position is removed.
- **Equity and gold.** Log-normal daily returns with regime-dependent drift and volatility, plus a small jump probability in `CREDIT_CRUNCH`. Equity instruments have a beta to the index shock.
- **Debt funds and liquid funds.** Daily NAV return `= yield_fund/252 - D * d(z at duration) - SD * d(spread_common)`; liquid funds accrue the short rate `z(0.01)`.
- **Liquidity (`liquidity_model.py`).** Per instrument and session: `half_spread_bps = base_by_tier * regime_multiplier` and capacity (units) `= floor(depth_paise(tier, regime) / unit_value)` rounded down to lot multiples, for BUY and SELL separately. Depth, spreads and multipliers are in `configs/costs_liquidity.yaml`.
- **Staleness and faults.** `PRICE_MISSING` and `PRICE_INVALID` events (from scenarios) switch an instrument's `price_state` for `duration_sessions`; quotes otherwise age by `price_as_of_session`.
- **Corporate actions** (`corporate_actions.py`): coupons (paid on the adjusted payment date), maturities (position removed, principal plus final coupon paid), recoveries, FD maturity.
- **Scenario overlays** (`scenario_overlay.py`) load `datasets/synthetic/scenarios/*.yaml`:

```yaml
name: rate_shock
regime_schedule: [{from_session: 150, to_session: 189, regime: RATE_SHOCK}]
shocks:
  - {at_session: 150, type: yield_level_bps, magnitude: 250, ramp_sessions: 15}
  - {at_session: 170, type: rating_downgrade, target: {asset_class: CORP_BOND, rating_ord: 6, rank: 0}, notches: 2}
  - {at_session: 300, type: liquidity_mult, tiers: [3, 4], magnitude: 0.1, duration: 40}
events: []        # client and rule events may also be listed here, with explicit available_session
```

Shock types: `yield_level_bps`, `yield_slope_bps`, `spread_mult`, `rating_downgrade`, `default`, `suspend`, `resume`, `gate`, `ungate`, `price_missing`, `price_invalid`, `liquidity_mult`.

### 7.6 Instrument universe (`simulation/universe.py`, `atlas generate-data universe`)

About 30 instruments generated from the universe stream with generic ids (`INS001`...), 10 corporate issuers across 6 sectors, and these counts: 3 G-secs (about 5, 10 and 14 years), 2 T-bills, 8 corporate bonds and 4 NCDs (ratings from AAA to BBB, one or two below), 3 FDs, 3 debt funds, 2 liquid funds, 2 equity, 1 gold. Lot sizes, minimum tickets and face values follow Appendix A. The universe file is committed and regenerated by a test for equality.

### 7.7 Client generator (`clients/`)

`atlas generate-data clients` produces 50 clients: 8 archetypes x 5 = 40, the 8 edge fixtures (7.8), and 2 additional clients drawn from archetypes by weight. Draws use `("clients", "gen", index)`. Sizes are uniform in the range then rounded to a lot of 1 lakh. Ranges (limits in bps, `None` = no client limit):

| Archetype | Tier | Size (lakh) | Horizon (mo) | Permitted classes | Min rating | Max tenor (mo) | Issuer / Sector / Instr | Growth | Low-rated | Illiquid | Min liquid | Max dur (milli) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CAPITAL_PRESERVATION | 1-2 | 5-50 | 12-36 | GSEC, TBILL, LIQUID_FUND, FD, DEBT_FUND | 1 | 60 | 1000 / 3000 / 3000 | 0 | 0 | 500 | 1500 | 3000 |
| INCOME_GENERATION | 2-3 | 20-150 | 36-60 | + CORP_BOND, NCD | 4 | 84 | 1500 / 3000 / 2500 | 0 | 500 | 1000 | 1000 | 4500 |
| CONSERVATIVE_GROWTH | 3 | 20-200 | 48-72 | + EQUITY, GOLD | 6 | 96 | 1500 / 3500 / 2500 | 1000 | 1000 | 1000 | 800 | 5000 |
| BALANCED | 4 | 50-300 | 60-96 | all | 9 | 120 | 2000 / 4000 / 3000 | 2500 | 2000 | 1500 | 600 | 6000 |
| GROWTH_ORIENTED | 5 | 100-500 | 84-120 | all | 9 | 120 | 2500 / 4000 / 3000 | 4500 | 3000 | 2000 | 500 | 7000 |
| LIQUIDITY_FOCUSED | 2 | 10-100 | 6-24 | GSEC, TBILL, LIQUID_FUND, FD, DEBT_FUND | 1 | 24 | 1500 / 3000 / 3000 | 0 | 0 | 0 | 4000 | 1500 |
| LIABILITY_DRIVEN | 3 | 50-300 | 36-84 | bonds, funds, FD | 4 | 84 | 1500 / 3000 / 2500 | 0 | 500 | 1000 | 1000 | 3500 |
| OPPORTUNISTIC | 5-6 | 100-500 | 60-120 | all | 11 | 120 | 2500 / 4000 / 3000 | 4000 | 3500 | 2500 | 500 | 7000 |

Other fields: `liquidity_coverage_sessions` 21 (63 for LIQUIDITY_FOCUSED, 126 for LIABILITY_DRIVEN); `cure_window_sessions` 10; `exit_deadline_sessions` 20; `cvar_limit_bps` by tier (tier 1: 150, tier 2: 250, tier 3: 400, tier 4: 600, tier 5: 900, tier 6: 1300); income and liability archetypes get monthly or semiannual scheduled withdrawals (0.3% to 0.5% of initial capital per month, or 5% to 10% every six months), announced from session 0. About 20% of clients start with legacy holdings equal to an eligible policy portfolio; the rest start all cash.

**Client events** (`event_generator.py`): deposits as a Poisson process (0.5 to 2 per year per client) of 5% to 20% of initial capital; about 10% of clients get one `PROFILE_UPDATED` (risk tier change of one step) at a random session between 100 and 400; every event carries explicit event and available sessions.

### 7.8 Edge-case fixtures (`datasets/synthetic/edge_clients.yaml`, selectors only)

| ID | Situation | Specification |
|---|---|---|
| EDGE01 | Contradictory constraints | `min_liquid_bps = 10000` with a positive income target and only GSEC permitted: only all-cash is compliant. Expected: holds cash, `profile_validation` raises `OBJECTIVE_UNATTAINABLE`, a case is opened, no unsuitable trade |
| EDGE02 | Tiny portfolio | 1 lakh; minimum tickets exclude every bond; only funds are investable |
| EDGE03 | Heavy withdrawals | scheduled withdrawals of 3% of capital per month; R17 is binding |
| EDGE04 | Sudden profile change | at session 250 risk tier falls from 5 to 2 with tighter limits; mass breaches follow |
| EDGE05 | Downgraded holding | legacy holding in an A-rated bond; the `credit_deterioration` scenario downgrades its issuer below the client's floor at about session 180 |
| EDGE06 | Illiquid in a crisis | holds tier 3 and 4 positions when `liquidity_freeze` begins (about session 300) and has a withdrawal due; expected INFEASIBLE then ESCALATED |
| EDGE07 | Concentrated legacy holding | starts with 60% of NAV in one corporate issuer: breach at session 0 with origin `PROFILE_INDUCED` (onboarding), staged cure under capacity limits |
| EDGE08 | Infeasible cure | legacy holding in an instrument suspended at about session 100 while violating an issuer cap: no basket can satisfy the cure criterion; expected INFEASIBLE then ESCALATED |

Each fixture is a permanent regression test with an asserted trajectory (states reached, cases opened).

### 7.9 Named scenarios (`datasets/synthetic/scenarios/`)

| File | Content |
|---|---|
| `baseline.yaml` | Regime chain only; no shocks |
| `rate_shock.yaml` | +250 bps level over 15 sessions from session 150; `RATE_SHOCK` for 40 sessions |
| `credit_deterioration.yaml` | Spread multiplier ramps to 2.5x over sessions 170 to 220; two issuers downgraded two notches; one default near session 260 |
| `liquidity_freeze.yaml` | Sessions 300 to 340: tier 3 and 4 liquidity multiplier 0.1, half-spreads x5, one debt fund gated |
| `redemption_pressure.yaml` | Sessions 120 to 160: extra withdrawal events at 3x normal; one debt fund gated for 20 sessions |
| `systemic_combined.yaml` | Rate shock, credit deterioration and liquidity freeze overlapping in sessions 200 to 260 |
| `rule_change.yaml` | `RULESET_ANNOUNCED` at session 250, effective 300: `ruleset_v2_example.yaml` (global rating floor BBB to AA) with per-rule `on_change` policies |

All scenarios are synthetic and stylized; they are not historical reconstructions. Every scenario is reproducible from `(seed, scenario file)`.

### 7.10 Out-of-sample variant

`atlas generate-data --variant oos --seed 7777` writes `datasets/evaluation/out_of_sample/`: a different universe (new ids, issuers, sectors, a 15-instrument and 45-instrument option), different archetype parameters (including a `BARBELL` archetype not in 7.7), 20 to 200 clients, different regime parameters and scenario timings. All tests of generalization (9.9) run on it.

### 7.11 Look-ahead and hidden-state isolation

- Facts reach agents only through `AgentView`, filtered by `available_session`.
- The hidden record (true regime, true ratings, scheduled-but-unannounced shocks) is excluded from every contract an agent sees. A test builds `AgentView` and asserts no hidden field is reachable.
- Test `tests/determinism/test_no_lookahead.py` perturbs events with `event_session > T` and asserts the ledger prefix up to the close of session `T` is byte-identical.

---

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
| `EVENT_APPLIED` | `event:Event, account_id:str\|null, applied_paise:int\|null, version_after:int\|null, state_hash_after:str\|null` (`applied_paise` is set for deposits and withdrawals; a withdrawal applies `min(amount, cash)` and the shortfall is reported in the session summary) |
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
| Rebalancing | target, account, view, headroom | `TradeBasketProposed` | Convert targets to lot quantities with a no-trade band (default 200 bps per instrument), size buys with `max_buy_quantity`, limit buys to cash available now, sells first, one basket |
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
| Withdrawal | DR CLIENT_CAPITAL, CR CASH (amount applied = `min(requested, cash)`; any shortfall is reported, never negative cash) |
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
| F5 | Cure criterion safety: if the criterion (6.4) holds then no component's effective violation increases and either at least one violated component strictly decreases or an UNKNOWN component becomes PASS |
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

An AST-based runner (no external mutation tool) copies a target module, applies one mutation per run, runs the targeted test subset in `tests/mutation/`, and records killed or survived. Operators: `<=`/`<`/`>=`/`>` swaps, `+`/`-` swaps, `and`/`or` swaps, removal of a conjunct, constant plus or minus one, return of `PASS`. Targets: `compliance/rules/*`, `compliance/cure_validation.py`, `execution/validation.py`, `accounting/*`, `liquidity/pro_rata.py`, `ledger/*`. Survivors are reviewed and either killed with a new test or recorded as equivalent mutants with a one-line justification. Report: `mutation_report.json` with score `killed / (total - equivalent)`.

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

## 10. Benchmark specification

### 10.1 Strategies (same scenario, same clients, same seed)

| Strategy | Description |
|---|---|
| `reject_all` | Never submits a basket (control) |
| `static_policy` | Archetype policy portfolio bought at start, never rebalanced; cure planner active for breaches |
| `calendar_rebalancer` | Heuristic baseline allocation, rebalanced every 21 sessions |
| `unconstrained_sandbox` | CVaR allocator with **no gate**, executed in an isolated sandbox for analysis only; counts the breaches the gate prevents |
| `atlas_mv` | ATLAS pipeline with mean-variance allocation |
| `atlas_cvar` | The full ATLAS pipeline (CVaR allocation) |

### 10.2 Design

- **Seeds:** profile `quick` = 5 seeds, `full` = 30 seeds (`configs/benchmark.yaml`). Each seed produces one market path and client event set shared by all strategies.
- **Scenario sets:** `baseline` plus each named scenario of 7.9 (stress results reported separately from baseline).
- **Pairing:** differences computed per seed (`delta_s = metric_atlas_s - metric_baseline_s`).
- **Statistics:** mean, median, standard deviation, and 95% paired bootstrap confidence interval (10,000 resamples, fixed seed). Also report every individual seed and the worst case.

### 10.3 Metrics (per client, then aggregated; `evaluation/metrics.py`)

- Daily time-weighted return `r_t = (NAV_t - NAV_{t-1} - net_flow_t) / (NAV_{t-1} + net_flow_t)` with flows applied at session open.
- Net annualized return (geometric, 252-day), volatility `std(r) * sqrt(252)`, Sharpe with `rf` equal to the average simulated short rate, maximum drawdown on the cumulative index, 95% CVaR of rolling 21-session returns (historical, bps), tracking error against the static policy benchmark.
- Turnover (traded value divided by average NAV, annualized), total costs, cost drag in bps.
- Liquidity: withdrawal shortfall count and amount (`amount - applied_paise`), income coverage (applied divided by scheduled).
- Compliance: the three counters of 2.3, `passive_breach_sessions`, time to cure, escalations, infeasible accounts, rejected proposals by rule, rejection rate.
- Fixed-income analytics: modified duration, DV01, convexity (analytic), credit exposure, rating and maturity distributions at the end of each month.
- Cross-sectional: median client return, bottom-decile return, worst-client drawdown, distribution by archetype.

### 10.4 Ablations

Optimizer (`calendar_rebalancer` vs `atlas_mv` vs `atlas_cvar`); gate on and off (rogue run, 9.4); look-ahead isolation on and off (shows what leakage would hide, for the report only).

### 10.5 Infrastructure benchmarks (`evaluation/infra_bench.py`)

Runs at 50, 500 and 5,000 accounts (separate `make benchmark-scale`, never in `make run`; the 5,000 case may use a shorter horizon, stated in the output). Reports: account-sessions per second, runtime, gate and executor latency (p50, p95, p99), LP solve time, peak memory (`psutil`), CPU utilization, ledger write throughput, failed events, retry volume, audit verification time, and the logical ledger hash equality between 1 worker and N workers. Environment parameters (CPU model, cores, RAM, OS, Python and library versions, image digest) go in `environment.json`.

### 10.6 Reporting rules

No number in prose or in `SUBMISSION.md` without a source file under `benchmarks/results/`. Results are labelled as synthetic simulation. Count of rejected proposals is never conflated with count of prevented executions; the ablation reports both.

---

## 11. Outputs, CLI and reporting

### 11.1 Output files (`results/`)

| File | Format and content |
|---|---|
| `run_manifest.json` | `{atlas_version, git_commit, uv_lock_hash, config_hash, ruleset_hashes, instrument_book_hash, client_set_hash, master_seed, workers, fsync_policy, num_sessions, num_accounts, start_wall_clock, end_wall_clock, python_version, platform, key_id, logical_ledger_hash, evidence_hash, status}` (wall-clock fields are excluded from every hash) |
| `summary.json` | `{counters:{executed_unsuitable_trades, unauthorized_executions, unmanaged_passive_breaches, passive_breach_sessions, escalated_accounts, infeasible_accounts, rejected_proposals:{rule_id:int}}, portfolio:{...aggregate metrics}, system:{...timings}, audit:{ledger_verification, replay, nav_reconciliation}}` |
| `client_results.json` | list of `{client_id, archetype, initial_nav_paise, final_nav_paise, metrics:{...}, states_visited, breach_sessions, cases:[case_id]}` |
| `trade_history.jsonl` | one line per executed leg: `{session, account_id, basket_id, approval_id, instrument_id, side, quantity, exec_price, gross_paise, fee_paise, net_paise}` |
| `compliance_events.jsonl` | state transitions, rejected proposals with reasons, prefilter drops |
| `cases.jsonl` | the `Case` records |
| `ledger.jsonl`, `signatures.jsonl`, `checkpoints.jsonl`, `public_key.pem` | the evidence of 5.12 |
| `market_snapshots.jsonl`, `market_hidden.jsonl`, `external_events.jsonl`, `initial_state.json`, `rules.json`, `config.json` | inputs of the evidence package |
| `report.html` | self-contained report (11.4) |
| `benchmark_results.csv` and friends | only after `atlas benchmark` |

### 11.2 CLI (`atlas ...`, Typer)

| Command | Purpose | Key options | Exit codes |
|---|---|---|---|
| `atlas run` | Run the simulation, write the evidence package | `--config`, `--clients`, `--instruments`, `--scenario`, `--rules`, `--seed`, `--workers`, `--out`, `--resume`, `--fsync-policy`, `--live-llm` | 0 ok, 2 invariant failure, 3 input validation error |
| `atlas verify RESULTS_DIR` | Independent verification | `--expect-hash`, `--json` | 0 all PASS, 1 any FAIL |
| `atlas run-all` | `run`, then `verify`, `report`, summary (this is the container default) | as `run`, plus `--golden FILE` | non-zero if any step fails; 4 if the logical ledger hash differs from `--golden` |
| `atlas report RESULTS_DIR` | Build `report.html` | | |
| `atlas replay RESULTS_DIR` | State replay (and decision replay with `--decisions`) | | 0 if hashes match |
| `atlas generate-data` | `universe`, `clients`, `all`, `--variant oos`, `--seed` | | |
| `atlas benchmark` | Strategy benchmark | `--profile quick\|full`, `--scale` | |
| `atlas prove` | Z3 proofs and negative controls | | 0 if all pass |
| `atlas mutate` | Mutation testing | `--target`, `--sample` | |
| `atlas demo NAME` | Live demos (15) | `rogue`, `stale-approval`, `contention`, `breach`, `tamper`, `rule-change` | |

### 11.3 CLI summary text (printed by `run-all`)

```
ATLAS - SIMULATION SUMMARY
Simulation:   <sessions> sessions | <clients> clients | seed <seed> | workers <n>
COMPLIANCE:   executed_unsuitable_trades=<n> unauthorized_executions=<n> unmanaged_passive_breaches=<n>
              passive_breach_sessions=<n> escalated=<n> infeasible=<n> rejected_proposals=<n>
PORTFOLIO:    net_return=<x%> sharpe=<x> max_drawdown=<x%> cvar95=<x bps> turnover=<x>
SYSTEM:       account_sessions_per_sec=<x> gate_p99_ms=<x> run_seconds=<x>
AUDIT:        ledger_verification=<PASS|FAIL> replay=<PASS|FAIL> nav_reconciliation=<PASS|FAIL>
              logical_ledger_hash=<hex> evidence_hash=<hex>
```

Every value is measured; nothing is hardcoded.

### 11.4 HTML report (`reporting/`)

Single self-contained file; no network or CDN. Sections: Summary (counters and headline metrics), Compliance (state timeline heatmap, rejection reasons, cases), Performance (strategy comparison with confidence intervals when benchmark output is present), Clients (sortable table), Client drilldown (select client and session slider), Audit (verification result, hash chain verification widget).

- **Drilldown data:** per client, per session with activity: account state before, market conditions summary, agent traces and proposals, prefilter and clearing outcome, verdict with each `RuleResult` rendered by `explain`, approval, execution, NAV after, compliance state. Data is embedded as gzip plus base64 per client and decompressed with the browser's `DecompressionStream`. Report size budget 15 MB.
- **In-browser verification (`static/verify.js`):** the reviewer selects `ledger.jsonl` with a file input; the script recomputes the hash chain with the Web Crypto API (`crypto.subtle.digest("SHA-256", ...)`), using the same canonical encoding (keys sorted, no whitespace, integers below 2^53) and domain-separation prefix, and compares to the final hash printed in the report. It works from a `file://` URL; the Python `atlas verify` remains authoritative. No custom SHA-256 implementation.

---

## 12. Packaging, reproducibility, execution budget

### 12.1 Project files

- `pyproject.toml`: metadata, exact `==` pins for runtime and dev dependencies, ruff and mypy configuration, pytest markers (`slow`, `formal`, `docker_golden`), Hypothesis profiles `ci` (`max_examples=200`, `derandomize=True`) and `deep` (`max_examples=5000`).
- `uv.lock` committed; `uv sync --frozen` everywhere.
- `.gitattributes` (required): `* text=auto eol=lf`; `*.sh`, `Makefile`, `Dockerfile`, `*.yaml`, `*.json`, `*.jsonl`, `*.md` forced to `eol=lf`. The code is developed on Windows but runs in a Linux container; CRLF endings in a Makefile, shell script or Dockerfile would break the build.
- Portability: no Windows paths; `pathlib` everywhere; the Makefile uses POSIX shell only; every command must work in `python:3.12-slim-bookworm` and on the CI runner (`ubuntu-latest`).

### 12.2 Dockerfile (requirements)

Multi-stage; both stages use the same base image **pinned by digest**. The agent must resolve the real digest (for example `docker buildx imagetools inspect python:3.12-slim-bookworm`) and write `FROM python:3.12-slim-bookworm@sha256:<real digest>`; a tag without a digest is a violation of P9.

```dockerfile
# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm@sha256:<real digest> AS build
RUN pip install --no-cache-dir uv==<version recorded in uv.lock tooling notes>
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY configs ./configs
COPY policies ./policies
COPY schemas ./schemas
COPY datasets ./datasets
COPY benchmarks/golden ./benchmarks/golden
RUN uv sync --frozen --no-dev

FROM python:3.12-slim-bookworm@sha256:<real digest> AS runtime
RUN useradd --create-home --uid 10001 atlas
WORKDIR /app
COPY --from=build /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONHASHSEED=0 PYTHONUNBUFFERED=1 \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
RUN mkdir -p /app/results && chown atlas /app/results
USER atlas
ENTRYPOINT ["atlas"]
CMD ["run-all", "--config", "configs/sample.yaml", "--out", "/app/results"]
```

### 12.3 Makefile targets

| Target | Command (summary) |
|---|---|
| `make run` | `docker build -t atlas:local .` then `docker run --rm -v "$(CURDIR)/results:/app/results" atlas:local` (this is the one-command execution in the README) |
| `make run-local` | `uv run atlas run-all --config configs/sample.yaml --out results` |
| `make check` | ruff, ruff format check, `mypy --strict`, schema check, fast unit tests |
| `make test` | all suites except `slow` and `formal`, Hypothesis profile `ci`; target under 8 minutes |
| `make test-full` | everything including `deep` profile, formal and a sampled mutation run |
| `make prove` | `atlas prove` |
| `make mutate` | `atlas mutate` |
| `make benchmark` | `atlas benchmark --profile quick` |
| `make benchmark-full` | `atlas benchmark --profile full` and `--scale` |
| `make verify` | `atlas verify results` |
| `make report` | `atlas report results` |
| `make clean` | remove caches and `results/` |

### 12.4 Execution budget

`make run` includes the image build. Budget: whole command at most 180 s from a clean machine with warm Docker layer cache for the base image, container run at most 90 s, verify at most 20 s. `scripts/run_clean_container.sh` clones into a temporary directory, runs `make run`, prints timing, checks the golden hash and the exit code. Dependencies are fetched during the build only; the run itself has no network access.

### 12.5 Reproducibility checklist

`uv.lock` committed and used with `--frozen`; base image digest pinned; `PYTHONHASHSEED=0` and single-threaded numeric libraries set in the image; `run_manifest.json` records commit, lockfile hash, config hash and ruleset hashes; the golden logical ledger hash is generated **inside the pinned image**, not on the development machine.

---

## 13. Documentation deliverables

### 13.1 `README.md` (required; WS-F)

Sections: one-paragraph summary; the principle (agents propose, gate decides, one writer executes, ledger is truth, verifier trusts none); architecture diagram (ASCII or Mermaid) with the 11-step session lifecycle; **one-command execution** (`make run`) and what it prints; how to verify (`atlas verify results`, in-browser verification); how to run tests, proofs, mutation and benchmarks; repository map; how to feed your own data (`atlas run --clients ... --instruments ... --scenario ... --rules ...` with links to `schemas/`); results summary copied from `benchmarks/results/` with the file names cited; limitations (section 2.5); license-free, no secrets.

### 13.2 Other documents

`docs/architecture.md`, `docs/domain_contracts.md`, `docs/compliance_spec.md`, `docs/simulation_spec.md`, `docs/verification_plan.md`, `docs/benchmarking.md` are copies of sections 8, 5, 6, 7, 9 and 10 (WS-0 splits them from this document; they are regenerated when this document changes). `docs/data_dictionary.md` lists every output file, field and reason code. `docs/threat_model.md`, `docs/defense_qa.md`, `docs/change_drills.md`, `docs/demo_script.md` as described in 13.5 and section 15.

### 13.3 `SUBMISSION.md` (required; at most 800 words, checked by `scripts/check_submission_words.py` counting whitespace-separated tokens in the whole file)

Template with word budgets (header plus sections total about 750, leaving a margin below the 800-word limit):

```markdown
# Problem 5 - Autonomous Portfolio Management System (ATLAS)
Candidate Name: <full name>
Institution & Roll Identifier: <college | roll number>
GitHub Repository Link: <url>
Target Commit Hash: <7 to 40 hex characters>                         (header: about 40 words)

## 1. Problem Definition                                             (about 50 words)
## 2. Solution Approach with usecase                                 (about 100 words)
 - step-by-step from the user's point of view (a client's day in ATLAS, a downgrade, a cure)
 - decision trade-offs and rationale
## 3. User Interface Design                                          (about 30 words)
 - CLI summary, HTML report with client drilldown and in-browser ledger verification
## 4. System Architecture & Technical Approach                       (about 140 words)
 - domain formulation (suitability constraints, cure criterion, scenario CVaR LP), data structures and algorithms with why they fit
## 5. Invariants, Concurrency & Edge Conditions                      (about 120 words)
 - the invariants G1 to G8, tests and proofs, adversarial and edge scenarios
## 6. Empirical Benchmarks & Performance Metrics                     (about 110 words)
 - numbers copied from benchmarks/results with environment parameters and baseline assumptions
## 7. Trade-Off Analysis & Scalability Limits                        (about 80 words)
 - trade-offs; bottlenecks at 10x (single-writer executor, liquidity coordinator, ledger writer) and the sharding remedy
## 8. AI Assistance Audit Log                                        (about 80 words)
 - tools used; at least one real flawed AI output with diagnosis and fix (from docs/AI_AUDIT_LOG.md)
```

The header uses exactly the fields in the company's template (the PDF's first line, "Submission Header: [Problem Number & Title]", becomes the `#` title line). The 800-word limit is checked on the whole file, header included. All figures come from files in `benchmarks/results/` (P7). The candidate writes or approves this file.

### 13.4 AI assistance audit log (`docs/AI_AUDIT_LOG.md`)

A running log; every entry has: date, tool or model, task, the prompt in one line, the flawed output (quoted or summarized), how it was detected (the test, proof, review comment or runtime failure), the diagnosis, and the fix with the commit hash. **Entries must be real.** A planning-stage design review (section 19) is recorded separately under "Design-review corrections (pre-implementation)", never mixed with code-generation failures. At least one real code-generation failure caught by a test must exist before submission.

Seed entries under "Design-review corrections (pre-implementation)", all real: weighted L2 cure distance replaced by the component-wise criterion (it could hide a worsening component); hash-only approval token replaced by capability plus signature plus version and nonce checks; liquidity approval before clearing replaced by clear-then-approve; shared random generator replaced by derived streams; floating-point money replaced by integer paise; ledger and execution ordering contradiction replaced by the commit protocol of 8.2; the UNKNOWN cure contradiction (GAP-003) replaced by the sell-only rule.

### 13.5 Threat model (`docs/threat_model.md`)

Assets: client holdings and cash records, ledger integrity, approvals. Actors: a faulty or malicious agent, a malicious LLM output, a stale or replayed approval, an operator who edits the ledger, corrupt or missing market data, a crashed process. For each: attack, control, test, residual risk. Explicit residual risks: a process holding the signing key can sign anything; an operator who rewrites the entire ledger and recomputes all hashes is only detectable against an external trusted checkpoint or published logical hash; synthetic data is not market data.

### 13.6 Architecture decision records

Planned ADRs (WS-0 writes them from this document; each has context, decision, alternatives, consequences, approver line): ADR-0001 single-writer executor with ledger-first commit; ADR-0002 component-wise cure criterion; ADR-0003 capability approvals with Ed25519 and signatures excluded from the logical hash; ADR-0004 derived random streams; ADR-0005 integer money and exact limit comparison; ADR-0006 scenario CVaR LP with credit loss counted once; ADR-0007 three independent compliance implementations; ADR-0008 shared-liquidity clearing with a fairness cursor; ADR-0009 resolution of specification gaps GAP-001 to GAP-020 (section 19).

---

## 14. Build sequence, milestones and gates

Merge into `main` only when the milestone gate passes; tag `milestone-N`. After M1, workstreams proceed in parallel against the frozen contracts. All gates are evaluated inside the Linux container.

| Milestone | Scope | Gate (exit criteria) |
|---|---|---|
| **M0 Contracts and scaffolding (WS-0)** | Apply v1.1 amendments (section 19); implement deferred contracts (`rules`, `files`, typed event, message and ledger payloads, `Case`, `StateEvaluation`), `BigInt`, `state_hash`, `AgentView`, `domain/valuation.py`, `domain/apply.py`; `policies/` and `configs/` from Appendix A; `.gitattributes`; regenerate schemas; re-split `docs/` copies; ADR-0001 to ADR-0009 | `make check` green in the Linux container; schemas regenerate with no diff; coverage at least 90% for `core/`, `contracts/`, `domain/`; a reviewer can read every contract against sections 5 and 6 |
| **M1 Thin vertical slice (all)** | 3 clients, 5 instruments, 30 sessions; gate subset R01 to R04, R06, R12, R16; executor; ledger with commit protocol; accounting; heuristic allocator; CLI summary; Dockerfile; `make run` | `make run` succeeds from a clean clone; `atlas verify` passes V1, V3, V5, V6; the pipeline stays green from here on |
| **M2 Finance core (WS-A, WS-C)** | Pricing and fixtures; universe generator; valuation policy; full accounting; data-quality module | pricing fixtures and accounting property tests pass; I1 to I7 hold on random sequences |
| **M3 Compliance complete (WS-B1, WS-B2)** | All 25 rules; state machine; cure criterion; rule changes; prefilter; headroom; approvals and crypto; reference implementation | differential tests show 0 disagreements; boundary tests pass; the candidate has reviewed the gate and cure logic |
| **M4 Execution, ledger, liquidity complete (WS-C)** | Commit protocol and recovery; R05 validation; clearing and fairness; settlement | TOCTOU suite passes; crash and resume tests pass at every step; fairness and capacity tests pass |
| **M5 Simulator and clients (WS-A)** | Full market model; scenarios; 50 clients; events; edge fixtures | all 8 edge fixtures follow their asserted trajectories; no-look-ahead test passes; determinism across runs |
| **M6 Agents and orchestration (WS-D)** | All agents; optimizer; bus; escalation; LLM adapter; parallel step; baselines | full sample run completes within budget; one-basket rule and message permissions tested; `--workers 1` equals `--workers N` |
| **M7 Verification (WS-E)** | Verifier V1 to V12; Z3 proofs and negative controls; adaptive attack and planted bugs; mutation; replay; out-of-sample | all acceptance criteria in 9.13 except benchmarks; tamper tests detected |
| **M8 Benchmarks and reporting (WS-F)** | Strategy benchmark; ablations; infra and scale benchmarks; HTML report with in-browser verification | `benchmarks/results/` populated by committed commands; report within size budget |
| **M9 Packaging and submission (WS-F, candidate)** | README; `SUBMISSION.md`; audit log; clean-container timing; golden hash; cleanup of `docs/` per section 16 | all items of section 17; submission procedure of section 16 |

Overlapping work is expected. If a milestone slips, the thin slice from M1 remains the submittable fallback; an unfinished module is never merged into `main`.

---

## 15. Defense kit

### 15.1 Live demos (`atlas demo NAME`, scripted in `docs/demo_script.md`)

| Demo | What is shown | Expected visible outcome |
|---|---|---|
| `rogue` | Replace the allocator with a rogue agent | Every illegal basket rejected with the rule id and measured value; executed violations 0; the same run with the gate off shows the violations the gate prevented |
| `stale-approval` | Approve a basket, change the account version, attempt execution | `EXEC_REJECTED` with `failed_check = account_version` |
| `contention` | 20 clients request the same illiquid bond with limited capacity | Deterministic pro-rata allocation, remainder rotation, cursor update, no oversubscription |
| `breach` | A downgrade without any trade | Detection in the same session, state transition, cure baskets under capacity, escalation if unresolved |
| `tamper` | Edit one historical ledger record | `atlas verify` fails at V1 and prints the sequence number; the browser verifier fails too |
| `rule-change` | Edit the ruleset (rating floor) and rerun | Mass `RULE_INDUCED` breaches, grandfather or cure behavior per rule, stale approvals rejected |

### 15.2 Change drills (`docs/change_drills.md`)

| Request | Expected change |
|---|---|
| Add a sector cap of 20% | one line in the ruleset (`global_max_sector_bps`), no code change |
| Change the rating floor from AA to AAA | ruleset value; behavior per `on_change` |
| Add a new hard rule (for example a per-issuer minimum count) | one rule class in `compliance/rules/`, one registry entry, one reference implementation, tests and one Z3 property |
| Increase to 500 clients | `--clients` file change; run the scale benchmark |
| Change the settlement lag for corporate bonds | one value in `costs_liquidity.yaml` |
| Tighten the cure window | per-rule parameter in the ruleset |
| Swap the optimizer for the heuristic | one config flag |
| Add a new instrument class | enum, pricing function, class defaults; the rest is attribute driven |

### 15.3 Likely questions and the evidence for each

| Question | Evidence |
|---|---|
| What if an agent proposes an unsuitable trade? | Rogue-agent ablation, F1 to F4 proofs, differential tests |
| What if the account changes after approval? | Version-bound approval, executor validation, TOCTOU tests |
| What if the market changes after approval? | Snapshot binding and price limits, R05 check 7 and 10 |
| What if two clients want the same bond? | Clearing, fairness cursor, capacity tests |
| What if a portfolio breaches without trading? | Sweep, state machine, cure criterion, `breach` demo |
| What if the portfolio cannot be cured? | INFEASIBLE, ESCALATED, case file, EDGE06 and EDGE08 |
| What if the process crashes mid-execution? | Commit protocol, torn-tail recovery, crash and resume tests |
| What if someone edits the ledger? | Hash chain, signed checkpoints, `tamper` demo, residual risk stated |
| Why not just reject everything? | `reject_all` control in the benchmark |
| How do you know your tests can catch bugs? | Planted bugs and mutation score |
| How do you know the model is right, not just the code? | Z3 proofs with negative controls and conformance |
| What does it do at 10x? | Scale benchmarks and bottleneck analysis in SUBMISSION section 7 |

---

## 16. Submission procedure

1. Candidate confirms the rule catalogue and has reviewed the gate, approvals, accounting and cure logic.
2. Clean-clone test: `scripts/run_clean_container.sh` passes, within budget, with the golden hash matching.
3. `make test`, `make prove`, and a recent `make benchmark-full` have been run; `benchmarks/results/` is committed.
4. `SUBMISSION.md` filled with real numbers and at most 800 words (`scripts/check_submission_words.py`).
5. Repository cleanup. The company's PDF lists exactly five root entries (`README.md`, `SUBMISSION.md`, `Dockerfile`, `src/`, `tests/`) as the "repository structure [that] must conform to the following schema". It does not say that other entries are forbidden, and this design needs `configs/`, `policies/`, `schemas/`, `datasets/`, `benchmarks/` and `scripts/` at runtime, but an automated checker could be strict. The candidate therefore decides, and should ask the campus coordinator if in doubt. The `docs/` folder is temporary during development: before submission remove it (or at least the assignment PDF, `ATLAS_IMPLEMENTATION_SPEC.md` and `SPEC_GAPS.md`) if the instructions call for it. If `docs/` is removed, first (a) copy the real audit-log content into `SUBMISSION.md` section 8, (b) delete or repoint every `docs/` link in `README.md`, and (c) make sure no test, script or Dockerfile `COPY` line reads from `docs/`; run the clean-container test again afterwards.
6. `scripts/freeze_commit.sh` checks that the tree is clean, prints `git rev-parse HEAD` and refuses after the deadline.
7. Send to the campus coordinator, before Sunday 5:00 PM IST: full name and roll number; "Problem 5 - Autonomous Portfolio Management System"; the repository URL (public, or access granted to the reviewer handles); the frozen commit SHA.
8. Do not push anything afterwards.

---

## 17. Definition of done

- [ ] All milestone gates M0 to M9 passed in the Linux container.
- [ ] `make run` from a clean clone: at most 180 s total, exit 0, `atlas verify` PASS, golden hash matches.
- [ ] Acceptance criteria 9.13 all met, with committed evidence.
- [ ] Dependencies pinned; base image pinned by digest; no network at run time.
- [ ] `ruff`, `mypy --strict` clean; coverage thresholds met and reported.
- [ ] No floats in money or compliance paths; no hardcoded ids (`test_no_hardcoded_ids`); no wall-clock or random sources in decision paths.
- [ ] README, `SUBMISSION.md` (at most 800 words), `docs/AI_AUDIT_LOG.md` with at least one real code-generation failure.
- [ ] Every number in the documents traces to `benchmarks/results/`.
- [ ] Candidate has reviewed the gate, approvals, accounting and cure logic and can explain each decision.
- [ ] Commit SHA frozen before the deadline and sent.

---

## 18. Appendices

### Appendix A: default parameters (WS-0 writes these into `configs/` and `policies/`; values are defaults and may be changed only through an ADR, never per client or per instrument)

**`configs/sample.yaml`**

```yaml
master_seed: 42
calendar: configs/calendar_in.yaml
start_date: 2025-04-01
end_date: 2027-03-31
instruments: datasets/evaluation/sample/instruments.json
clients: datasets/evaluation/sample/clients.json
edge_clients: datasets/synthetic/edge_clients.yaml
scenario: datasets/synthetic/scenarios/systemic_combined.yaml
extra_scenarios: [datasets/synthetic/scenarios/rule_change.yaml]
rulesets: [policies/ruleset_v1.yaml, policies/ruleset_v2_example.yaml]
market_model: configs/market_model.yaml
costs_liquidity: configs/costs_liquidity.yaml
optimizer: configs/optimizer.yaml
policy_portfolios: configs/policy_portfolios.yaml
workers: 4
fsync_policy: per_batch
checkpoint_every_sessions: 25
allocation: cvar            # cvar | mean_variance | heuristic | static | reject_all
parser: null                # null | recorded
```

**`configs/market_model.yaml`**

```yaml
regimes: [CALM, RATE_SHOCK, CREDIT_CRUNCH]
initial_regime: CALM
transition:        # rows sum to 1
  CALM:          [0.985, 0.010, 0.005]
  RATE_SHOCK:    [0.050, 0.930, 0.020]
  CREDIT_CRUNCH: [0.040, 0.020, 0.940]
nelson_siegel:
  tau: 2.0
  initial: {b0: 0.070, b1: -0.015, b2: 0.005}
  kappa: 0.01
  mu:    {CALM: [0.070, -0.015, 0.005], RATE_SHOCK: [0.088, -0.010, 0.005], CREDIT_CRUNCH: [0.064, -0.010, 0.004]}
  sigma: {CALM: [0.0003, 0.00015, 0.00008], RATE_SHOCK: [0.0008, 0.0004, 0.0002], CREDIT_CRUNCH: [0.0006, 0.0003, 0.00015]}
correlation:       # order: level, slope, curvature, spread, equity, gold; must be positive definite (checked at load by Cholesky)
  - [ 1.0, -0.4, 0.0,  0.1, -0.1, 0.0]
  - [-0.4,  1.0, 0.1,  0.0,  0.0, 0.0]
  - [ 0.0,  0.1, 1.0,  0.0,  0.0, 0.0]
  - [ 0.1,  0.0, 0.0,  1.0, -0.6, 0.1]
  - [-0.1,  0.0, 0.0, -0.6,  1.0, 0.1]
  - [ 0.0,  0.0, 0.0,  0.1,  0.1, 1.0]
spread:
  base_bps: {SOV: 0, AAA: 60, AA+: 80, AA: 100, AA-: 130, A+: 180, A: 240, A-: 310, BBB+: 400, BBB: 500, BBB-: 650, BB: 900, B: 1400, C: 2500, D: 4000}
  log_multiplier: {kappa: 0.05, sigma: 0.03, mu: {CALM: 0.0, RATE_SHOCK: 0.15, CREDIT_CRUNCH: 0.9}}
  idiosyncratic: {kappa: 0.05, sigma_bps: 3.0}
credit:
  rating_lag_sessions: 5
  annual_transition: {CALM: {down1: 0.08, down2: 0.01, up1: 0.06}, RATE_SHOCK: {down1: 0.12, down2: 0.02, up1: 0.03}, CREDIT_CRUNCH: {down1: 0.30, down2: 0.10, up1: 0.01}}
  annual_pd_bps: {SOV: 0, AAA: 2, AA+: 4, AA: 6, AA-: 10, A+: 20, A: 35, A-: 60, BBB+: 100, BBB: 160, BBB-: 250, BB: 600, B: 1200, C: 2500}
  pd_regime_multiplier: {CALM: 1.0, RATE_SHOCK: 1.3, CREDIT_CRUNCH: 4.0}
  recovery_bps: {CALM: 4000, RATE_SHOCK: 4000, CREDIT_CRUNCH: 3000}
  recovery_delay_sessions: 60
equity: {CALM: {mu: 0.11, sigma: 0.15}, RATE_SHOCK: {mu: 0.02, sigma: 0.22}, CREDIT_CRUNCH: {mu: -0.20, sigma: 0.35, jump_prob: 0.01, jump_size: -0.05}}
gold:   {CALM: {mu: 0.06, sigma: 0.13}, RATE_SHOCK: {mu: 0.06, sigma: 0.14}, CREDIT_CRUNCH: {mu: 0.15, sigma: 0.20}}
funds:
  debt_fund_models: [{duration_milli: 2000, spread_duration_milli: 1500, credit_quality_ord: 3}, {duration_milli: 3000, spread_duration_milli: 2500, credit_quality_ord: 4}, {duration_milli: 4500, spread_duration_milli: 3500, credit_quality_ord: 5}]
  liquid_fund_duration_milli: 100
```

**`configs/costs_liquidity.yaml`**

```yaml
fee_bps: {GSEC: 3, TBILL: 2, CORP_BOND: 15, NCD: 20, FD: 0, DEBT_FUND: 10, LIQUID_FUND: 0, EQUITY: 12, GOLD: 12}
settlement_lag_sessions: {GSEC: 1, TBILL: 1, CORP_BOND: 2, NCD: 2, FD: 1, DEBT_FUND: 2, LIQUID_FUND: 1, EQUITY: 1, GOLD: 1}
half_spread_bps_base: {1: 1, 2: 4, 3: 20, 4: 60}
half_spread_regime_multiplier: {CALM: 1.0, RATE_SHOCK: 2.0, CREDIT_CRUNCH: 5.0}
depth_crore:       # market depth per instrument per side per session
  1: {CALM: 100.0, RATE_SHOCK: 80.0, CREDIT_CRUNCH: 60.0}
  2: {CALM: 20.0,  RATE_SHOCK: 12.0, CREDIT_CRUNCH: 6.0}
  3: {CALM: 3.0,   RATE_SHOCK: 1.8,  CREDIT_CRUNCH: 0.45}
  4: {CALM: 0.5,   RATE_SHOCK: 0.25, CREDIT_CRUNCH: 0.05}
liquid_haircut_bps: {1: 0, 2: 200}
stale_after_sessions: {GSEC: 1, TBILL: 1, CORP_BOND: 5, NCD: 5, DEBT_FUND: 1, LIQUID_FUND: 1, EQUITY: 1, GOLD: 1}
max_valuation_age_sessions: 20
stale_markdown_bps_per_session: 10
stale_markdown_cap_bps: 300
```

**`configs/optimizer.yaml`**

```yaml
scenarios: 300
horizon_sessions: 21
cvar_alpha: 0.95
risk_aversion_by_tier: {1: 8.0, 2: 6.0, 3: 4.0, 4: 3.0, 5: 2.0, 6: 1.5}
eta_illiquidity: 0.0005
safety_margin_bps_of_limit: 100
rebalance_every_sessions: 21
band_bps: 200
min_trade_bps: 50
drift_trigger_bps: 200
inflow_trigger_bps_of_nav: 500
assumed_regime_mix: {CALM: 0.7, RATE_SHOCK: 0.2, CREDIT_CRUNCH: 0.1}
mean_variance_gamma: 5.0
highs: {solver: simplex, simplex_strategy: 1, threads: 1, random_seed: 0, presolve: "on", primal_feasibility_tolerance: 1.0e-9, dual_feasibility_tolerance: 1.0e-9}
```

**`configs/policy_portfolios.yaml`** (heuristic and static baselines; class weights in percent, projected onto eligible instruments and caps, ineligible classes redistributed pro rata)

```yaml
CAPITAL_PRESERVATION: {LIQUID_FUND: 30, TBILL: 10, GSEC: 30, FD: 20, DEBT_FUND: 10}
INCOME_GENERATION:    {GSEC: 15, CORP_BOND: 25, NCD: 15, FD: 20, DEBT_FUND: 15, LIQUID_FUND: 10}
CONSERVATIVE_GROWTH:  {GSEC: 20, CORP_BOND: 20, NCD: 5, FD: 10, DEBT_FUND: 25, LIQUID_FUND: 10, EQUITY: 7, GOLD: 3}
BALANCED:             {GSEC: 15, CORP_BOND: 20, NCD: 10, FD: 8, DEBT_FUND: 15, LIQUID_FUND: 7, EQUITY: 17, GOLD: 8}
GROWTH_ORIENTED:      {GSEC: 10, CORP_BOND: 15, NCD: 10, FD: 5, DEBT_FUND: 10, LIQUID_FUND: 5, EQUITY: 35, GOLD: 10}
LIQUIDITY_FOCUSED:    {LIQUID_FUND: 50, TBILL: 20, GSEC: 15, FD: 5, DEBT_FUND: 10}
LIABILITY_DRIVEN:     {GSEC: 30, CORP_BOND: 25, FD: 10, DEBT_FUND: 20, LIQUID_FUND: 15}
OPPORTUNISTIC:        {GSEC: 5, CORP_BOND: 15, NCD: 15, FD: 10, DEBT_FUND: 10, LIQUID_FUND: 5, EQUITY: 30, GOLD: 10}
```

**`configs/benchmark.yaml`**

```yaml
profiles: {quick: {seeds: 5}, full: {seeds: 30}}
seed_base: 1000
scenario_sets: [baseline, rate_shock, credit_deterioration, liquidity_freeze, redemption_pressure, systemic_combined, rule_change]
strategies: [reject_all, static_policy, calendar_rebalancer, unconstrained_sandbox, atlas_mv, atlas_cvar]
scale_accounts: [50, 500, 5000]
bootstrap: {resamples: 10000, seed: 12345, confidence: 0.95}
```

**Ruleset schema and `policies/ruleset_v1.yaml`**

```yaml
ruleset_id: RS
version: 1
announced_session: 0
effective_session: 0
pre_effective_purchase_block: true
globals:
  global_min_rating_ord: 9          # BBB
  global_max_tenor_months: 120
  global_max_issuer_bps: 2500
  global_max_sector_bps: 4500
  global_max_instrument_bps: 3500
  global_max_growth_bps: 5000
  global_max_lowrated_bps: 4000
  global_max_illiquid_bps: 3000
  global_min_liquid_bps: 300
  global_max_duration_milli: 8000
  global_max_cvar_bps: null
  lowrated_threshold_ord: 5
  at_risk_bps: 9000
  infeasible_after_sessions: 3
rules:                               # one entry per rule R01..R25
  - {id: R12, version: 1, name: issuer_exposure, phase: [trade, state], class: hard, prefilter: false,
     enabled: true, client_param: max_issuer_bps, global_param: global_max_issuer_bps, unit: paise_bps,
     on_change: GRANDFATHER, cure_window_sessions: null, exit_deadline_sessions: null}
  # ... R01 to R25 follow the same shape; fields: id, version, name, phase, class, prefilter, enabled,
  #     client_param (nullable), global_param (nullable), unit, on_change, cure_window_sessions, exit_deadline_sessions
```

`contracts/rules.py` defines `RuleDef` (fields above) and `RuleSetDef` (`ruleset_id`, `version`, `announced_session`, `effective_session`, `pre_effective_purchase_block`, `globals`, `rules`); `rule_schema.json` is generated from them. `policies/ruleset_v2_example.yaml` is v1 with `version: 2`, `announced_session: 250`, `effective_session: 300`, `global_min_rating_ord: 3` (AA) and R08 `on_change: CURE` with `cure_window_sessions: 20`. The ruleset hash is `sha256(canonical_bytes(parsed ruleset))`.

### Appendix B: glossary

| Term | Meaning |
|---|---|
| Account | One client's portfolio and ledger of record |
| Basket | The unit of proposal, approval and execution: 1 to 20 legs for one account |
| Component | A `(rule_id, key)` pair whose violation is tracked separately |
| Cure criterion | The rule (6.4) deciding which baskets are allowed while an account is in breach |
| Gate | The compliance engine acting as the only issuer of approvals |
| Headroom | Advisory maximum compliant quantity, never authoritative |
| Logical ledger hash | Hash of the final ledger record; independent of signatures and keys |
| Passive breach | A breach caused by markets, profile, flows, rules or data rather than a trade |
| Session | One business day of the simulation, a 0-based integer |
| UNKNOWN | Tri-state result when data is missing or unusable; never permission |
| Verifier | The independently implemented checker run by `atlas verify` |

---

## 19. Amendments in version 1.1 (resolution of the WS-0 gap review)

WS-0 audited sections 0 to 6 of version 1.0 and recorded 20 gaps (`docs/SPEC_GAPS.md`). Most were valid. They are resolved here and **already integrated in place** in sections 3, 5, 6 and 8 of this document (version 1.1 supersedes version 1.0). The resolutions were decided by the specification author under the candidate's delegation on 2026-12-05; they are recorded as ADR-0009. The candidate reads GAP-003 and GAP-004 before milestone M3, because they touch the gate and the state fingerprint.

### 19.1 Resolutions

| Gap | Decision | Integrated at |
|---|---|---|
| GAP-001 R04 | `status` must be `ACTIVE` for **both** sides; any other status (`SUSPENDED`, `GATED`, `DEFAULTED`, `MATURED`) is `BREACH` with `R04.INSTRUMENT_NOT_TRADABLE`. `price_state != FRESH`, or `dirty_price` missing or not positive, is `UNKNOWN` with `R04.PRICE_UNUSABLE`; `clean_price` is not required. Component key is `instrument_id`. The prefilter runs R04 entirely (status and price checks). `GATED` now means "fund gate: no trades either side" | 5.1, 6.5 |
| GAP-002 R21 | Unit `bps` added. CVaR is a positive loss in bps of NAV, confidence 0.95, horizon 21 sessions, converted with `ceil` (never understate). Optional `global_max_cvar_bps` (default null). Soft results travel in `RiskAssessmentPublished.soft_results` and are written as `SOFT_ALERT` ledger records; `SWEEP` carries hard rules only. The verifier ignores soft rules | 5.8, 6.5, 8.2, 8.6 |
| GAP-003 UNKNOWN and cure | Replaced the contradictory text. UNKNOWN freezes only what it must: in cure mode with UNKNOWN components present, the basket must be **sell-only**, may not add UNKNOWN components, and may make progress either by strictly reducing a violated component **or** by turning an UNKNOWN component into PASS (for example selling an unrated holding that has a fresh price). Missing-price holdings cannot be sold (R04), so those accounts stay frozen until data returns. NAV uncertainty is directional: upper-bound ratio rules use the marked-down NAV, lower-bound rules (R16, R17) use `NAV + markdown_total`. Only components that use the unknown datum become UNKNOWN | 6.2, 6.4, 6.9 |
| GAP-004 `state_hash` | Exact `state_for_hash` schema defined (5.5). `state_hash` intentionally covers every field including compliance fields and journal, so it changes at `VALUATION` and `SWEEP` while `version` does not; approvals bind `account_version` plus the snapshot id and are valid for one session | 5.5 |
| GAP-005 duplicate `RECOVERY` | Renamed: default recovery payments are `RECOVERY_PAYMENT`; torn-tail handling is `WAL_RECOVERY`. Added `SOFT_ALERT` | 5.11, 8.2 |
| GAP-006 hashing | Chain hashing uses the raw 32-byte previous digest; the nonce is the first 32 hex characters of `sha256(canonical_bytes([master_seed, approval_id]))` | 3.5, 3.6 |
| GAP-007 ruleset contracts | `RuleDef`, `RuleSetDef`, all global defaults and the v2 example are specified | Appendix A, 6.7 |
| GAP-008 and GAP-004.2 big integers | Fields typed `BigInt` (all `RuleResult.measure`, `limit`, `violation`; `grandfather_baseline` values; ledger `BigInt` fields) are **always** serialized as decimal strings, independent of magnitude; other integers must remain below 2^53 | 5.0, 5.5, 5.8 |
| GAP-009 event payloads | Typed payload table for all 15 event types | 5.4 |
| GAP-010 messages | `ORCHESTRATOR` sends no domain messages; payload schemas per message type; `purpose` read from `payload["basket"]["purpose"]` | 5.10, 8.10 |
| GAP-011 ledger payloads | Field-level typed payloads for every record type | 8.2 |
| GAP-012 files and results | `StateEvaluation` and `Case` defined; file formats in 11.1; reason codes listed | 6.10, 8.10, 11.1, 19.3 |
| GAP-013 archetype | `ClientProfile.archetype` stays a free string (the out-of-sample set has unseen archetypes); the eight archetypes are generator constants in `clients/archetypes.py`, not a contract enum | 4.3, 7.7 |
| GAP-014 fund model and dates | `credit_quality_ord: int \| None`; inconsistent instrument data (maturity before issue) is quarantined at `InstrumentBook` validation (`InstrumentBook.quarantined`), not rejected by the `Instrument` model | 5.2, 6.9 |
| GAP-015 market details | JSON key for `yield_` is `"yield"` (alias); `snapshot_hash` covers `{snapshot_id, session, date, quotes}`; `quote.rating_ord` is the last **published** rating and `rating_available_session` its publication session; `PER_UNIT_PAISE` prices are also quantized to 6 dp | 5.6, 7.5 |
| GAP-016 valuation and apply | Specified (policy 6.9 and 6.2, application in 8.2 and 8.8) | 6.2, 8.8 |
| GAP-017 calendar edges | Sessions are 0-based; legacy `acquired_session = 0`; receivables due after the last session stay on the books at face value | 7.2 |
| GAP-018 rule details | R17 unit `paise`, violation `max(0, OBL - liquid)`, and `ScheduledWithdrawal` gains `available_session`; R22 exact form `cum_cost_paise * 10000 * 252 <= cost_budget_bps_per_year * nav_sum_paise` with `AccountState.nav_sum_paise`; R23 drops the unconfirmed-update clause (the LLM path is tighten-only and automatic); R09 uses calendar days `(maturity_date - session_date).days` and ignores non-positive values; R06 to R10 use `measure = V_i`, `limit = 0`, `violation = V_i`, `unit = paise`; spread comes only from the quote and fees and lags from config; FD penalty and fee order in 8.5; `EVENT_APPLIED` gains `applied_paise` and a withdrawal applies `min(amount, cash)` with the shortfall reported | 5.3, 5.5, 6.3, 6.5, 8.2, 8.5, 8.8 |
| GAP-019 identifiers | Account id width `max(3, digits of the account count)` (`C0001` to `C5000` at 5,000); `RCV-{session:04d}-{account}-{n:03d}` for receivables; `MSG-{session:04d}-{role}-{n:05d}` for messages | 3.6 |
| GAP-020 deferred sections | Sections 7 to 18 supplied | 7 to 18 |

Additional decisions made while resolving: at most one basket per account per session passes the gate (8.10); the onboarding breach origin at session 0 is `PROFILE_INDUCED` (6.6); crash recovery truncates to the last `SESSION_CLOSE` and re-runs the session (8.2); the 6.4 text now says explicitly that criterion 3 can also be met by UNKNOWN resolution.

### 19.2 Contract and code changes required in WS-0 (milestone M0)

1. Add `BigInt` (Python `int`, serialized as a decimal string) to `contracts/base.py`; use it for `RuleResult.measure`, `limit`, `violation` and `grandfather_baseline` values; add `"bps"` to the allowed `unit` values; regenerate schemas.
2. Add `ScheduledWithdrawal.available_session`; add `AccountState.nav_sum_paise`; implement `AccountState.state_hash` per 5.5.
3. In `contracts/ledger_records.py` remove the duplicate `RECOVERY`, add `RECOVERY_PAYMENT`, `WAL_RECOVERY`, `SOFT_ALERT`; implement the typed payload models of 8.2 (`Posting` included).
4. Implement typed event payloads (5.4), typed message payloads and the `ORCHESTRATOR` rule (5.10, 8.10), `StateEvaluation`, `Case`, `contracts/rules.py` (`RuleDef`, `RuleSetDef`) and `contracts/files.py` (formats of 11.1).
5. `InstrumentQuote.yield_` with the JSON alias `"yield"`; `FundModel.credit_quality_ord: int | None`; `InstrumentBook.quarantined`.
6. `core/ids.py`: account id width rule; `receivable_id`; `message_id`; nonce preimage `canonical_bytes([master_seed, approval_id])`.
7. `domain/market.AgentView`; `domain/valuation.py` (6.2 and 6.9); `domain/apply.py` (pure application of records).
8. `policies/ruleset_v1.yaml`, `policies/ruleset_v2_example.yaml`, `policies/rule_schema.json`; all `configs/*.yaml` from Appendix A; `.gitattributes`.
9. Re-split `docs/domain_contracts.md` and `docs/compliance_spec.md` from this version; write ADR-0001 to ADR-0009.
10. Run `make check` inside a Linux container (for example `python:3.12-slim-bookworm`) as well as locally.

### 19.3 `StateEvaluation` and reason codes

```python
class StateEvaluation(Frozen):
    account_id: str
    session: int
    state: ComplianceState
    origin: BreachOrigin | None
    results: tuple[RuleResult, ...]        # hard state rules, sorted by (rule_id, key)
    failing: tuple[str, ...]               # "rule_id|key" with BREACH
    unknown: tuple[str, ...]               # "rule_id|key" with UNKNOWN
    valuation_uncertain: bool
```

Reason codes are listed in 6.10. Generic data failures use `{rule_id}.DATA_UNKNOWN`.

---

## 20. Amendment in version 1.2 (deadline scope)

**Status:** Approved by the candidate on 2026-12-05 (evening IST), including item T and ADR-0010. The candidate chose the scope "Must, then Should, then Stretch": the Cut tier below becomes a Stretch tier, attempted in order only after Must and Should are done, and dropped without claims if time runs out. Code freeze 15:30 IST on 6 December 2026.

About 19 hours remain before the deadline (Sunday 6 December 2026, 17:00 IST). WS-0 to WS-D are merged and the full sample run now completes, but sections 9.13 and 17 cannot all be met in that time. This amendment sets the order of the remaining work and records one change to section 8.7 (not FROZEN). It changes no FROZEN semantics: FROZEN changes still need an ADR (ADR-0010 was approved and is implemented as of 2026-12-06).

### 20.1 Facts measured on 2026-12-05 (Windows 11 host, 4 workers, `configs/sample.yaml`, 50 clients, 500 sessions)

| Item | Before fixes | After fixes (20.4) | Budget (8.11, 9.13) |
|---|---|---|---|
| Full run completes | crashed at session 250 | completes | completes |
| `atlas run` wall time | not measurable | 103 s on the Windows host | at most 90 s in a 4-vCPU container |
| `atlas verify` wall time | — | 11 s | at most 20 s |
| Ledger size | 122 MB (run 1) | 118 MB | at most 150 MB |
| LP solves | about 41 per session (4,109 in 100 sessions) | 2,309 per run | at most 3,000 per run |
| `--workers 1` vs `--workers 4` | identical except `RUN_HEADER`/`CHECKPOINT` key fields | unchanged; still needs ADR-0010 | identical logical hash (ADR-0010) |
| Verifier | V1, V3, V12 implemented | unchanged | V1 to V12 |
| Summary counters | `unauthorized_executions` hardcoded to 0; `unmanaged_passive_breaches` never incremented | unchanged | measured (P7) |

The zeros for `unauthorized_executions` and `unmanaged_passive_breaches` in `summary.json` are **not measured yet**. They must not appear in `SUBMISSION.md` until 20.2 item 2 is done.

Defects fixed during this audit:

- highspy `passModel` was called with positional arrays and raised `TypeError` on every call, so every LP silently fell back to scipy (now a `HighsLp` model; 0 fallbacks).
- Profile updates used `model_copy(update=...)`, which skips validation. Raw strings reached enum fields and the Profiling agent crashed at session 250. Updates are now re-validated.
- One account's Step 5 exception aborted the whole run. It now fails closed: no proposal for that account, an `INCIDENT` (`DECISION_PIPELINE_ERROR`), and the run continues (P6). `InvariantViolation` still propagates.
- Optimization triggers over-fired (item T below).

### 20.2 Priority tiers

**Must (submission is not credible without these):**

1. Performance and size: the sample run within the 90 s container budget, the ledger within 150 MB, LP solves within 3,000 per run.
2. Honest counters: compute `unauthorized_executions`, `executed_unsuitable_trades` and `unmanaged_passive_breaches` from records, not constants (P7).
3. Verifier V7 (unsuitable executions) and V8 (unmanaged breaches); V2, V4, V5 and V6 as time allows; one tamper test per implemented check.
4. ADR-0010 applied (after approval), so `--workers 1` equals `--workers N` from the CLI; golden hash committed.
5. `test_no_hardcoded_ids` and one out-of-sample run.
6. Quick benchmark: `reject_all` vs `atlas_cvar` (plus `static_policy` if time allows), 3 seeds, results committed to `benchmarks/results/`.
7. Delivery: `scripts/run_clean_container.sh`, `scripts/freeze_commit.sh`, `scripts/check_submission_words.py`; Dockerfile copies `benchmarks/golden/`; `SUBMISSION.md` with real numbers only; `docs/AI_AUDIT_LOG.md` entry for a real code-generation failure caught by a test.

**Should (if Must is done by about 12:00 IST on 6 December):**

8. Rogue-agent ablation (gate on: 0 executed violations; gate off: more than 0).
9. Z3 proofs for F1 and F9 with negative controls.
10. `docs/threat_model.md`.

**Stretch (in this order, only after Must and Should; anything not finished is listed as not done in `SUBMISSION.md` and never claimed):**

11. Remaining verifier checks V2, V4, V5, V6, V9, V10, V11.
12. More benchmark strategies (`static_policy`, `calendar_rebalancer`, `unconstrained_sandbox`) and more seeds.
13. Mutation testing on `compliance/rules/*` and `execution/validation.py` (subset, honest score).
14. HTML report with per-client drill-down.
15. `atlas demo` scripts for the live defense.

Not planned: 5,000-account scale benchmark, adaptive attack search, in-browser `verify.js`.

**Item T — change to 8.7 triggers (approved; implemented in `optimization/triggers.py`):**

Measured over the first 100 sessions, almost every account re-solved the LP every session. Three causes:

1. `CREDIT_EVENT` fired for every account on any rating change. Section 8.7 says "on a held issuer". It now fires only when the event's instrument belongs to an issuer the account holds.
2. The agent view carries the whole event history, and the trigger code read all of it, so every past deposit re-fired `INFLOW` each session. An event now triggers only in the session where it is both applied and visible: `max(event_session, available_session) == session`. A pre-announced event therefore triggers when it takes effect.
3. Level conditions (`AT_RISK`, utilization at or above `at_risk_bps`, drift) re-fired every session while they held. Optimizer caps sit at 99% of each limit (safety margin 1%), and `at_risk_bps` is 90%, so a portfolio exactly on target is AT_RISK by design and re-solving returns the same target. Level conditions are now:
   - re-checked every `level_trigger_every_sessions` sessions (new key in `configs/optimizer.yaml`, default 5, not in Appendix A), staggered by `account_index`;
   - for `AT_RISK` and utilization, counted only when holdings have drifted at least `drift_trigger_bps` from the target, or there is no target.

Scheduled, inflow, profile, ruleset, credit, R21, pending-purpose and cash-settlement triggers are otherwise unchanged. The compliance gate is not affected: it still checks every basket. Effect on the first 100 sessions: 4,109 LP solves fell to 518.

### 20.3 Changes to sections 14 and 17

- M7 gate becomes: V1, V3, V7, V8 and V12 implemented and tamper-tested; the other V-checks are listed as not implemented.
- M8 gate becomes: the quick benchmark of 20.2 item 6.
- Section 17 items that depend on Cut work are marked "not done" in `SUBMISSION.md` rather than ticked.

### 20.4 Measurements after the fixes

| Run | `atlas run` | Ledger | `atlas verify` | INCIDENTs | LP solves | Notes |
|---|---|---|---|---|---|---|
| 1: P6 and profile fixes only | 127 s | 122 MB | 12 s, PASS (V1, V3, V12) | 0 | about 41 per session | before item T |
| 2: with item T | 103 s | 118 MB (58,792 records) | 11 s, PASS (V1, V3, V12) | 0 | 2,309 per run (all OPTIMAL) | final trigger logic |

Run 2 trigger census (account-sessions with the code): `SCHEDULED_REBALANCE` 1,106; `DRIFT` 604; `CASH_SETTLED` 360; `UTILIZATION_AT_RISK` 314; `AT_RISK` 313; `PENDING_CASH_PURPOSE` 262; `INFLOW` 92; `RULESET_CHANGE` 58; `CREDIT_EVENT` 38; `PROFILE_UPDATED` 3. Every event trigger type therefore still fires.

Run 2 outcome: aggregate return 27.17% over the run; 401 passive breach account-sessions; 0 escalated and 0 infeasible accounts at the end.

`--workers 1` vs `--workers 4` (50 sessions, 7,047 records each): every record is identical except the two `CHECKPOINT` records. These differ only in `key_id` and in `through_hash`, which descends from the `RUN_HEADER` key fields. ADR-0010 removes this difference.

Times are wall-clock on the Windows development host, including `uv run` start-up. The 90 s budget applies to a 4-vCPU Linux container and is not yet measured there (Docker was not running).

Update 2026-12-06: since measured in the Linux container from a clean clone with `scripts/run_clean_container.sh`. The 180 s total budget is met and the 90 s container budget is not; current figures are in `README.md` (Results).
