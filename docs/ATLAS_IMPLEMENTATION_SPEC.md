# ATLAS — Implementation Specification

**Autonomous Portfolio Management & Compliance System**
Yubi Engineering Campus Challenge — Problem 5

| Field | Value |
|---|---|
| Document | `ATLAS_IMPLEMENTATION_SPEC.md`, version 1.0 |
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
- Chain: `hash_n = sha256(PREFIX_LEDGER || hash_{n-1}_bytes || canonical_bytes(record_without_hash))`. The genesis `hash_0 = sha256(PREFIX_LEDGER || b"GENESIS" || canonical_bytes(run_header))`.

### 3.6 Identifiers

Readable, deterministic, derived from stable inputs:

| Entity | Format |
|---|---|
| Account | `C001`..`C050` (generated), fixtures `EDGE01`..`EDGE08` |
| Basket | `B-{session:04d}-{account}-{agent}-{n:03d}`, `n` increments per (session, account, agent) |
| Approval | `A-{session:04d}-{account}-{n:03d}` assigned by the gate in sorted basket order |
| Nonce | first 32 hex chars of `sha256(master_seed || approval_id)` (uniqueness only; authenticity comes from the signature) |
| Reservation | `R-{session:04d}-{instrument}-{side}-{account}` |
| Market snapshot | `M-{session:04d}` |
| Case | `CASE-{session:04d}-{account}-{n:02d}` |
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

### 5.1 Enumerations

```python
class AssetClass(StrEnum):
    GSEC
    TBILL
    CORP_BOND
    NCD
    FD
    DEBT_FUND
    LIQUID_FUND
    EQUITY
    GOLD


class Side(StrEnum):
    BUY
    SELL


class Purpose(StrEnum):
    REBALANCE
    DEPLOY_CASH
    RAISE_CASH
    CURE
    EXIT


class InstrumentStatus(StrEnum):
    ACTIVE
    SUSPENDED
    GATED
    DEFAULTED
    MATURED  # GATED = sells suspended (fund redemption gate)


class PriceState(StrEnum):
    FRESH
    STALE
    MISSING
    INVALID


class RuleStatus(StrEnum):
    PASS
    BREACH
    UNKNOWN


class ComplianceState(StrEnum):
    COMPLIANT
    AT_RISK
    BREACH_DETECTED
    CURING
    INFEASIBLE
    ESCALATED


class BreachOrigin(StrEnum):
    TRADE_INDUCED
    MARKET_INDUCED
    PROFILE_INDUCED
    FLOW_INDUCED
    RULE_INDUCED
    OPERATIONAL


class OnChange(StrEnum):
    GRANDFATHER
    CURE
    EXIT


class PriceBasis(StrEnum):
    PER_100_FACE
    PER_UNIT_PAISE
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
    rating_applicable: bool  # False for EQUITY, GOLD
    initial_rating_ord: int | None  # None means unrated
    risk_level: int  # 1..6
    liquidity_tier: int  # 1 (same-day) .. 4 (illiquid)
    is_growth: bool  # EQUITY, GOLD
    issuer_exempt: bool  # exempt from R12/R13 (default True for GSEC, TBILL)
    instrument_exempt: bool  # exempt from R14 and R15 (default True for GSEC, TBILL)
    face_value_paise: int  # 0 for PER_UNIT_PAISE instruments
    lot_size: int  # units
    min_ticket_paise: int
    issue_date: date | None
    maturity_date: date | None  # None for funds, equity, gold
    coupon_rate: Decimal | None  # annual, 8 dp
    coupon_frequency: int  # 0 (zero or discount), 1, 2, 4, 12
    day_count: Literal["30/360", "ACT/365F"] | None
    fd_rate: (
        Decimal | None
    )  # FD receipt model: value per 100 face = 100 * (1 + fd_rate * days_since_issue / 365)
    fd_premature_penalty_bps: int | None  # haircut on proceeds when an FD is sold
    fund_model: (
        FundModel | None
    )  # modeled_duration_milli, modeled_spread_duration_milli, credit_quality_ord
```

An `InstrumentBook` is a mapping `instrument_id -> Instrument`, loaded and validated once; iteration order is sorted by id.

Valuation by class: bonds and T-bills from yield (section 7.4); FD by the accreted-value formula above (a deterministic receipt model, not a retail FD simulation); funds, equity and gold from simulated NAV or price per unit.

### 5.3 Client profile

```python
class ScheduledWithdrawal(Frozen):
    session: int
    amount_paise: int


class ClientProfile(Frozen):
    client_id: str
    profile_version: int
    archetype: str
    effective_from_session: int
    valid_until_session: int | None
    risk_tier: int  # 1..6 (internal riskometer-style scale)
    horizon_months: int
    initial_cash_paise: int
    initial_holdings: tuple[tuple[str, int], ...]  # (instrument_id, quantity) legacy positions
    permitted_asset_classes: tuple[AssetClass, ...]
    excluded_issuers: tuple[str, ...]
    excluded_sectors: tuple[str, ...]
    min_rating_ord: int | None  # stricter = smaller number. None = no client floor
    max_tenor_months: int | None
    max_issuer_bps: int | None
    max_sector_bps: int | None
    max_instrument_bps: int | None
    max_growth_bps: int | None
    max_lowrated_bps: int | None
    max_illiquid_bps: int | None
    min_liquid_bps: int | None
    max_duration_milli: int | None
    liquidity_coverage_sessions: int  # horizon N for R17
    scheduled_withdrawals: tuple[ScheduledWithdrawal, ...]
    monthly_income_target_paise: int  # objective (soft); converted to scheduled withdrawals by the generator when the client takes income
    cvar_limit_bps: int | None  # soft (R21)
    cost_budget_bps_per_year: int | None  # soft (R22)
    cure_window_sessions: int
    exit_deadline_sessions: int
    notes: str  # free text for the optional LLM parser; never trusted
```

`None` for a limit means "no client-specific limit"; the effective limit is then the global limit from the ruleset (or the rule is not applicable if both are `None`).

### 5.4 Events

```python
class EventType(StrEnum):
    CLIENT_DEPOSIT
    CLIENT_WITHDRAWAL
    PROFILE_UPDATED
    RULESET_ANNOUNCED
    RULESET_EFFECTIVE
    RATING_CHANGED
    INSTRUMENT_SUSPENDED
    INSTRUMENT_RESUMED
    INSTRUMENT_GATED
    INSTRUMENT_UNGATED
    DEFAULT_DECLARED
    RECOVERY_PAID
    SETTLEMENT_DELAYED
    PRICE_MISSING
    PRICE_INVALID


class Event(Frozen):
    event_id: str  # "E-{event_session:04d}-{type}-{n:03d}", deterministic
    type: EventType
    event_session: int  # when it happened (applied at step 1 of this session)
    available_session: int  # when the system may know it; <= event_session for known events, == event_session for surprises, < event_session for announcements
    account_id: str | None  # None for market-wide events
    instrument_id: str | None
    payload: dict[str, int | str]  # typed per event type in contracts/events.py
```

Payload highlights: `CLIENT_DEPOSIT/WITHDRAWAL {amount_paise}`, `PROFILE_UPDATED {profile_version}` (the new profile is carried in the input data keyed by version), `RULESET_ANNOUNCED {version, effective_session}`, `RATING_CHANGED {new_rating_ord}`, `SETTLEMENT_DELAYED {receivable_filter, extra_sessions}`.

### 5.5 Account state (runtime, `domain/account.py`)

```python
@dataclass(slots=True)
class Position:
    instrument_id: str
    quantity: int
    carrying_value_paise: int
    acquired_session: int


@dataclass(slots=True)
class Receivable:
    receivable_id: str
    kind: str
    amount_paise: int
    due_session: int
    instrument_id: str | None


@dataclass(slots=True)
class AccountState:
    account_id: str
    version: int  # +1 on every state-changing record (below)
    profile: ClientProfile  # active profile
    cash_paise: int
    positions: dict[str, Position]  # sorted by instrument_id when hashed
    receivables: list[Receivable]  # sorted by (due_session, receivable_id) when hashed
    journal: dict[str, int]  # account name -> signed balance in paise (section 8.8)
    compliance_state: ComplianceState
    breach_origin: BreachOrigin | None
    breach_since_session: int | None
    grandfather_baseline: dict[str, int]  # key "R12|ISSUER_X" -> baseline violation (6.7)
    last_cure_attempt_session: int | None
    infeasible_streak: int
    cum_cost_paise: int  # for R22
```

`version` increments on: executed basket (`TXN`), deposit, withdrawal, profile change, coupon, maturity, recovery, settlement posting, ruleset activation affecting baselines. It does **not** increment on mark-to-market or compliance state classification.

`state_hash = sha256(PREFIX_STATE || canonical_bytes(state_for_hash))` where `state_for_hash` contains every field above in canonical form (profile referenced by `(client_id, profile_version)`).

### 5.6 Market snapshot and agent view (`domain/market.py`)

```python
class InstrumentQuote(Frozen):
    instrument_id: str
    status: InstrumentStatus
    price_state: PriceState
    price_as_of_session: int
    dirty_price: Decimal | None  # per 100 face (PER_100_FACE) or per unit in paise (PER_UNIT_PAISE)
    clean_price: Decimal | None
    accrued_per_100: Decimal | None
    yield_: Decimal | None
    mod_duration_milli: int
    rating_ord: int | None
    rating_available_session: int
    half_spread_bps: int
    capacity_buy_units: int
    capacity_sell_units: int


class MarketSnapshot(Frozen):
    snapshot_id: str  # "M-{session:04d}"
    session: int
    date: date
    quotes: tuple[InstrumentQuote, ...]  # sorted by instrument_id
    snapshot_hash: str  # sha256 of canonical public part
```

The **hidden** part (true regime label, scheduled-but-unannounced shocks) is written to `market_hidden.jsonl` for analysis only. It is never part of `snapshot_hash`, never given to agents, and a test asserts `AgentView` contains no field derived from it.

`AgentView(snapshot, session)` filters every quote and event by `available_session <= session` and exposes pending announced rule changes.

### 5.7 Trades

```python
class TradeLeg(Frozen):
    instrument_id: str
    side: Side
    quantity: int  # > 0
    limit_price: Decimal  # BUY: maximum execution price; SELL: minimum


class TradeBasket(Frozen):
    basket_id: str
    account_id: str
    agent_id: str
    purpose: Purpose
    legs: tuple[TradeLeg, ...]  # 1..20 legs
    based_on_account_version: int
    based_on_snapshot_id: str
    idempotency_key: str  # == basket_id
    trigger_codes: tuple[str, ...]  # structured reasons, for example ("DRIFT", "DOWNGRADE")
```

A basket is the unit of approval and execution: all legs execute atomically or none do. Structural rules: legs unique per `(instrument_id, side)`, no instrument on both sides, quantities positive integers.

### 5.8 Rule results and verdicts

```python
class RuleResult(Frozen):
    rule_id: str
    rule_version: int
    key: str  # component key: issuer id, sector, instrument id, or ""
    status: RuleStatus
    applicable: bool  # False when the threshold is None; status is then PASS
    measure: int | None  # exact integer in `unit`
    limit: int | None
    violation: int  # >= 0, same unit family as measure; 0 for PASS and UNKNOWN
    unit: str  # "paise", "paise_bps", "paise_milli_years", "count"
    reason_code: str  # "{rule_id}.{CODE}", for example "R12.ISSUER_EXCEEDED"


class BasketVerdict(Frozen):
    basket_id: str
    decision: Literal["APPROVE", "REJECT"]
    cure_mode: bool
    before: tuple[RuleResult, ...]  # sorted by (rule_id, key)
    after: tuple[RuleResult, ...]  # sorted by (rule_id, key)
    failed: tuple[str, ...]  # failing "rule_id|key" components
    evidence_hash: (
        str  # sha256(canonical(before, after, ruleset_hash, account_version, snapshot_id))
    )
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
    legs: tuple[
        ApprovedLeg, ...
    ]  # instrument_id, side, quantity, limit_price (exactly as evaluated)
    reservation_ids: tuple[str, ...]
    nonce: str
    issued_session: int
    expires_session: int  # == issued_session by default
    evidence_hash: str  # links to the verdict


class SignatureEnvelope(Frozen):
    approval_id: str
    payload_hash: str  # sha256(PREFIX_APPROVAL || canonical_bytes(payload))
    signature_b64: str  # Ed25519 over the same bytes
    key_id: str
```

`ApprovedBasket` (runtime) wraps `ApprovalPayload` and the envelope. Only `compliance/approvals.py` can construct it (8.3). The signature file is separate from the ledger (D6).

### 5.10 Messages and permissions

```python
class AgentMessage(Frozen):
    message_id: str
    causation_id: str | None
    account_id: str | None
    account_version: int | None
    session: int
    sender_role: Role  # PROFILING, ALLOCATION, RISK, REBALANCING, CURE_PLANNER, GATE, EXECUTOR, ESCALATION, ORCHESTRATOR
    type: MessageType
    schema_version: int
    payload: dict
    trace: tuple[str, ...]  # decision rationale codes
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
| `EVENT_APPLIED` | the applied `Event`, resulting account version |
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
| `SETTLEMENT`, `COUPON`, `MATURITY`, `RECOVERY` | postings and receivable ids |
| `SESSION_CLOSE` | per-account `state_hash`, trial balance totals, record count |
| `CHECKPOINT` | seq, hash, key id (signature in the checkpoint file) |
| `INCIDENT` | kind, details |
| `RECOVERY` | torn-tail truncation details |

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
- Eligibility rules (R06 to R10): one component per held instrument; violation = `V_i` if ineligible else 0.

### 6.3 Candidate state for a basket (deterministic)

1. Validate structure (5.7). Failure returns `REJECT` with reason `STRUCT.INVALID`.
2. Order legs: SELL legs by `instrument_id`, then BUY legs by `instrument_id`.
3. For each leg compute execution price `exec = quantize6(dirty * (1 +/- half_spread_bps / 10000))` (plus for buys, minus for sells), leg value `= position_value(instrument, quantity, exec)`, fee `= half_even(value * fee_bps / 10000)` with `fee_bps` by class from config.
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
  3. there exists a component `c` with `v_c(S) > 0` and `v_c(S') < v_c(S)` (strict improvement of at least one violated component);
  4. no component is `UNKNOWN` in `S'` that was not `UNKNOWN` in `S`.
- No weighted distance, no normalization across units, no netting between components. This is deliberate: a large improvement in one component can never mask the worsening of another. A basket that makes `S'` fully compliant satisfies conditions 2 and 3 automatically when `S` had a violation.
- An account with `UNKNOWN` on any hard component is frozen: criterion 3 cannot hold (violation 0), so no approvals are issued until the data is available.

### 6.5 Rule catalogue

Notation: `E` exposure, `L` limit in bps, `N` NAV. "Stricter of" for a threshold means: for caps the minimum, for floors the maximum, for rating ordinals the minimum. `global_*` values come from `policies/ruleset_vN.yaml`. Component key in brackets. Prefilter = included in the non-authoritative prefilter (6.8).

| ID | Name | Phase | Class | Prefilter | Check | Threshold source | Missing or invalid data |
|---|---|---|---|---|---|---|---|
| R01 | No shorting | trade | hard | no | for every SELL leg, `quantity <= position.quantity`; resulting holdings `>= 0` | none | position unknown: BREACH |
| R02 | Cash non-negative | trade | hard | no | `cash' >= 0` after buy values and fees (6.3) | none | n/a |
| R03 | Lot size and minimum ticket | trade | hard | no | `quantity % lot_size == 0` and `leg_value >= min_ticket_paise`; a SELL that liquidates the entire position is exempt from both | instrument attributes | invalid instrument: BREACH |
| R04 | Tradable instrument with usable price | trade | hard | yes (instrument part) | `status = ACTIVE` (SELL also requires status not `GATED`, `SUSPENDED`, `DEFAULTED`), `price_state = FRESH`, price present and positive | stale limits in config | missing, invalid or stale price: UNKNOWN, treated as reject |
| R05 | Approval validity | execution | hard | n/a | signature, binding, version, ruleset hash, snapshot, nonce unused, not expired (8.3) | none | any failure: reject |
| R06 | Permitted asset class [instrument] | trade, state | hard | yes | `asset_class in profile.permitted_asset_classes`; violation `V_i` if not | `permitted_asset_classes` | n/a |
| R07 | Excluded issuer or sector [instrument] | trade, state | hard | yes | `issuer_id not in excluded_issuers` and `sector not in excluded_sectors`; violation `V_i` if excluded | `excluded_*` | n/a |
| R08 | Minimum rating [instrument] | trade, state | hard | yes | for `rating_applicable`: `rating_ord <= threshold`; violation `V_i` if worse | stricter of `min_rating_ord` and `global_min_rating_ord` | rating `None` on a rating-applicable instrument: UNKNOWN |
| R09 | Maximum remaining tenor [instrument] | trade, state | hard | yes | for instruments with `maturity_date`: `remaining_days * 12 > max_tenor_months * 365` is a breach (integer arithmetic); violation `V_i` | stricter of `max_tenor_months` and `global_max_tenor_months` | invalid date: UNKNOWN |
| R10 | Risk-level ceiling [instrument] | trade, state | hard | yes | `risk_level <= profile.risk_tier`; violation `V_i` if above | `risk_tier` | n/a |
| R11 | Growth-asset cap | trade, state | hard | no | `10000 * E_growth <= L * N` | stricter of `max_growth_bps` and `global_max_growth_bps` | any growth position with price UNKNOWN: UNKNOWN |
| R12 | Issuer exposure [issuer] | trade, state | hard | no | `10000 * E_issuer(k) <= L * N` | stricter of `max_issuer_bps` and `global_max_issuer_bps` | position price UNKNOWN: UNKNOWN for that issuer |
| R13 | Sector exposure [sector] | trade, state | hard | no | `10000 * E_sector(s) <= L * N` | stricter of `max_sector_bps` and `global_max_sector_bps` | as R12 |
| R14 | Single-instrument exposure [instrument] | trade, state | hard | no | `10000 * V_i <= L * N` for non-exempt instruments | stricter of `max_instrument_bps` and `global_max_instrument_bps` | as R12 |
| R15 | Low-rated bucket cap | trade, state | hard | no | `10000 * E_lowrated <= L * N` | stricter of `max_lowrated_bps` and `global_max_lowrated_bps` | rating `None` on a rating-applicable position: UNKNOWN |
| R16 | Liquid buffer | trade, state | hard | no | `10000 * liquid >= L * N` (lower bound) | stricter (larger) of `min_liquid_bps` and `global_min_liquid_bps` | position price UNKNOWN: UNKNOWN |
| R17 | Liquidity coverage | trade, state | hard | no | `OBL <= liquid`, where `OBL` = sum of scheduled withdrawals due within `liquidity_coverage_sessions` sessions (only withdrawals already available) | `liquidity_coverage_sessions` | n/a |
| R18 | Illiquid share cap | trade, state | hard | no | `10000 * E_illiquid <= L * N` | stricter of `max_illiquid_bps` and `global_max_illiquid_bps` | as R12 |
| R19 | Shared capacity | clearing | hard | n/a | for each `(instrument, side, session)`: `sum(allocated) <= capacity`; the gate verifies each leg `quantity <= reserved quantity` | market snapshot capacity | capacity missing: reject |
| R20 | Portfolio modified duration | trade, state | hard | no | `DURNUM <= max_duration_milli * N` | stricter of `max_duration_milli` and `global_max_duration_milli` | duration missing for a position: UNKNOWN |
| R21 | Tail-risk (CVaR) limit | state | **soft** | no | CVaR in bps of NAV from the scenario model `<= cvar_limit_bps`; computed by the Risk agent, recorded as an integer; alert and optimizer re-trigger on breach | `cvar_limit_bps` | n/a (advisory) |
| R22 | Cost budget | state | **soft** | no | `cum_cost_paise * 10000 <= cost_budget_bps_per_year * avg_nav * years_elapsed_scaled` (exact integer form in code) | `cost_budget_bps_per_year` | n/a (advisory) |
| R23 | Profile validity | trade | hard | yes | active profile version, `effective_from_session <= session <= valid_until_session`, no pending unconfirmed material update | profile | invalid: reject |
| R24 | Cure-only mode | trade | hard | yes (BUY legs of non-CURE baskets in cure mode) | mode selection and criterion of 6.4 | none | n/a |
| R25 | Escalation timer | lifecycle | hard | no | an account in `BREACH_DETECTED`, `CURING` or `INFEASIBLE` longer than `cure_window_sessions` (or `exit_deadline_sessions` for EXIT rules) moves to `ESCALATED` and a case is opened | profile | n/a |

Soft rules (R21, R22) are never evaluated by the gate and are not re-evaluated by the verifier; their recorded values are advisory outputs of the Risk agent.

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

### 6.10 Explanations

`compliance/explain.py` renders any `RuleResult` as a one-line human-readable string including rule id, key, measure, limit and unit, used in verdicts, case files and the HTML report. Reason codes follow `{rule_id}.{CODE}`; the full code list lives in `contracts/results.py` and `docs/data_dictionary.md`.

<!--NEXT-->


---

# TEMPORARY EXECUTION AUTHORIZATION — VERSION 1.0

**IMPORTANT: This document is intentionally incomplete and will be continued.**

The current implementation specification contains Sections 0–6. Sections 7–18, including the complete simulation, architecture, verification, benchmarking, packaging and submission specifications, will be added in subsequent revisions.

Until the complete specification is provided and approved, coding agents are authorized to execute **WS-0 (Foundation and Contracts) only**.

### Authorized work

1. Repository scaffolding and directory creation according to Section 4.
2. Python project setup, dependency management and reproducible locking.
3. Implementation of deterministic core utilities defined in Section 3.
4. Implementation of fully specified and unambiguous domain contracts from Section 5.
5. Pydantic validation and JSON Schema generation where specifications are complete.
6. Unit tests for domain models, serialization, deterministic IDs, hashing, numeric utilities and validation.
7. Strict typing, linting, test configuration and basic CI setup.
8. Workstream ownership and Git branch setup.
9. A specification-gap register documenting ambiguities, contradictions and missing definitions.

### Restrictions

- Do not implement WS-A, WS-B1, WS-B2, WS-C, WS-D, WS-E or WS-F yet.
- Do not independently invent missing financial, compliance, simulation or architectural behaviour.
- Do not modify any FROZEN contract or rule semantics.
- Do not resolve specification contradictions without an approved ADR.
- Do not start compliance implementation or formal proofs until the candidate has confirmed the complete rule catalogue.
- Do not claim that the project is fully functional, complete or submission-ready.

### Continuation protocol

When subsequent sections are supplied, coding agents must read the complete updated specification before beginning their assigned workstreams.

The latest approved specification supersedes incomplete implementation assumptions, and all work must remain consistent with its frozen contracts.

**The objective of this initial execution is to establish a clean, tested and reliable engineering foundation, not to prematurely implement an incompletely specified system.**