# ATLAS — Execution Handoff (2026-12-05, about 23:00 IST)

> Superseded working note, kept for the record. The final state is in `README.md`,
> `SUBMISSION.md` and `WORKSTREAM_STATUS.md`.

This file is the full context for a fresh agent session. Read it first, then
`WORKSTREAM_STATUS.md`, then the spec sections it cites. Paste the prompt in section 8
into the new chat.

## 1. What we are building

**ATLAS — Autonomous Portfolio Management & Compliance System.** It is the entry for
Yubi Engineering Campus Challenge Problem 5 (`docs/VIT X Yubi Assignment  (1).pdf`).

- **Candidate:** Basel Ali Khan, VIT, roll number 23BCE1981.
- **Repository:** https://github.com/Basel205/yubi-challenge-atlas
- **Deadline:** Sunday 6 December 2026, 17:00 IST.
- **Code freeze:** 15:30 IST. Leave 90 minutes for the clean-container run, the golden hash, freezing the commit and submitting.
- **Specification:** `docs/ATLAS_IMPLEMENTATION_SPEC.md` version 1.2. Section 20 is the approved deadline scope and **overrides** sections 14 and 17 where they conflict.

### The system

- Simulates 50 client portfolios over 500 trading sessions (about 2 years, 2025-04-01 to 2027-03-31) of a synthetic Indian market: G-secs, T-bills, corporate bonds, NCDs, FDs, debt, liquid and equity funds, and gold. The market includes regimes, rating migrations, defaults and liquidity limits.
- Agents run each session for each account: Profiling, Risk, Allocation (a CVaR LP on HiGHS), Rebalancing and Cure Planner. They talk over a permissioned message bus.
- Every basket passes a **compliance gate**:
  - 25 rules (R01–R25), plus a cure criterion for accounts already in breach.
  - On approval the gate issues an Ed25519-signed approval.
  - The executor (R05) re-checks state version, snapshot and ruleset before it executes, which closes the TOCTOU gap.
- **Passive sweep** every session runs a state machine:
  - `COMPLIANT` → `AT_RISK` → `BREACH_DETECTED` → `CURING` → `INFEASIBLE` or `ESCALATED`.
  - Each breach gets an origin: RULE, PROFILE, FLOW, MARKET or OPERATIONAL.
  - Cases are opened for breaches.
- **Ledger:** a SHA-256 hash chain, append-only, with signed checkpoints.
  - The logical ledger hash must be identical across runs, worker counts and resume.
  - Money is integer paise; ratios are bps; there are no floats in money or compliance paths.
- **Independent verifier** (`atlas verify results/`) re-derives everything from the evidence files. It must show:
  - 0 unsuitable executed trades;
  - 0 unauthorized executions;
  - 0 unmanaged passive breaches.
- **Delivery:**
  - `make run` (Docker) produces `results/`, the verifier PASS, and an HTML report;
  - benchmarks against baselines;
  - an 800-word `SUBMISSION.md`;
  - `docs/AI_AUDIT_LOG.md` with a real code-generation failure.

### Budgets (spec 8.11, 9.13, 12.4)

| Item | Budget |
|---|---|
| Container run | at most 90 s |
| Whole `make run` | at most 180 s |
| `atlas verify` | at most 20 s |
| Ledger | at most 150 MB |
| LP solves | at most 3,000 per run |
| Report | at most 15 MB |
| Coverage | at least 90% on compliance, accounting, ledger, execution and liquidity; at least 80% overall |

### Hard rules (spec section 0)

- **P6:** no swallowed exceptions. A failure rejects the item, writes an `INCIDENT` and processing continues.
- **P7:** no fabricated numbers. Every number in the docs traces to `benchmarks/results/` or to a committed command.
- **P9:** dependencies stay pinned.
- **FROZEN changes** (sections 3.2–3.5, 5, 6, 8.1–8.3, `src/atlas/contracts/`, rule semantics) need an ADR approved by the candidate.
- Never commit to `main` directly. Work on `ws/*` branches and merge when a gate passes.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## 2. Environment (Windows 11, Git Bash and PowerShell)

- uv 0.13.13 is not on PATH. In Bash, prefix commands with:
  `export PATH="/c/Users/Dhruv/AppData/Roaming/Python/Python312/Scripts:$PATH"`.
- `.venv` is built with `uv sync --frozen` (Python 3.12).
- Docker Desktop is running: Docker 29.7.2, 20 CPUs. The Dockerfile is a 2-stage build pinned by digest.
  - Its build stage copies pyproject, uv.lock, src, configs, policies, schemas and datasets.
  - It does not yet copy `benchmarks/golden/`.
  - `.dockerignore` exists.
- Useful commands:
  - `uv run atlas run --config configs/sample.yaml --out <dir>`
  - `uv run atlas verify <dir>`
  - `uv run atlas run-all ...`
  - `uv run atlas report <dir>`
  - `uv run pytest -q`
  - `uv run ruff check src tests`
  - `uv run ruff format --check src tests`
  - `uv run mypy src tests` (strict mode is set in `pyproject.toml`)
  - The Makefile has `check`, `run` (Docker), `run-local`, `verify` and `report`. Note that `make typecheck` also covers `scripts`.
- Put scratch output under the session scratchpad, not in the repo (`results/` is gitignored).
- Programmatic run:

  ```python
  from atlas.orchestration.config import load_run_config
  from atlas.orchestration.runner import run_simulation

  run_simulation(load_run_config(overrides={"num_sessions": 50, "workers": 1}), output_dir=...)
  ```

  Spawn workers must be able to import the caller, so call this from a script file, not from `-c`.

## 3. State of the code (branch `ws/e-hardening`)

### Done and merged

- **WS-0:** contracts, schemas, ADR-0001 to ADR-0009.
- **WS-A:** pricing, simulation, clients, datasets.
- **WS-B1:** 25 rules, gate, approvals, headroom, state machine.
- **WS-B2:** independent reference `compliance/reference.py`; differential tests show 0 disagreements.
- **WS-C:** accounting I1–I7, ledger, replay and recovery, liquidity clearing, R05 executor.
- **WS-D:** agents, optimizer, bus, escalation, orchestration, CLI (`run`, `verify`, `report`, `run-all`).

### Fixed in the 2026-12-05 session (commit on `ws/e-hardening`)

- **highspy:** the model is now passed as a `HighsLp` object (`optimization/cvar_lp.py`). The old positional `passModel` call raised `TypeError` every time, so every LP had silently fallen back to scipy.
- **Speed:**
  - Step 5 uses a run-scoped spawn pool (`orchestration/parallel.py` `DecisionPool`).
  - Canonical JSON has a fast path (`core/canonical.py`; output bytes unchanged).
  - Headroom probes skip the evidence hash (`compliance/engine.py` `compute_evidence_hash`).
  - The final replay reuses in-memory records (`ledger/replay.py` `records=`).
- **Profile updates** are re-validated with `ClientProfile.model_validate`, not `model_copy(update=...)`. Files: `clients/event_generator.py`, `clients/edge_cases.py`, `agents/llm_adapter.py`. The old code crashed the run at session 250.
- **Step 5 fails closed per account (P6):** an exception now gives that account no proposal and an `INCIDENT` of kind `DECISION_PIPELINE_ERROR`. `InvariantViolation` still propagates.
- **Item T, trigger fix (`optimization/triggers.py`, `agents/allocation.py`, `configs/optimizer.yaml`):**
  - Credit events count only for held issuers.
  - An event triggers once: when `max(event_session, available_session) == session`.
  - AT_RISK, utilization and drift are re-checked every `level_trigger_every_sessions` (5) sessions, staggered by account index. AT_RISK and utilization count only when holdings have drifted from target.
- Regression tests: `tests/unit/test_decision_layer_regressions.py`.
- `.dockerignore` added.
- Spec section 20 written and approved.
- ADR-0010 written and approved; implemented on 2026-12-06 (M1, see `WORKSTREAM_STATUS.md`).
- `SUBMISSION.md` now has the roll number and repository link.

### Measured on 2026-12-05 (Windows host, 4 workers, sample config)

| Item | Value |
|---|---|
| Full 500-session run | exit 0, 103 s |
| Ledger | 118 MB, 58,792 records |
| LP solves | 2,309, all OPTIMAL |
| `INCIDENT` records | 0 |
| `atlas verify` | PASS in 11 s (V1, V3, V12) |
| Aggregate return | 27.17% |
| Passive breach account-sessions | 401 |
| Tests | ruff, mypy and pytest green (95 tests) |
| `--workers 1` vs `--workers 4` (50 sessions) | all records identical except the 2 `CHECKPOINT` records, which differ only through key-derived fields (ADR-0010) |

The ledger is about 74% `SWEEP` records, at about 4.4 KB each, because every PASS result is included. That size is under budget, so leave it unless the budget tightens.

### Known gaps (must not be claimed until fixed)

1. ~~`summary.json` counters~~ Done 2026-12-06 (M2, `orchestration/counters.py`). Previously:
   - `unauthorized_executions` is hardcoded to `0`;
   - `unmanaged` is never incremented;
   - `executed_unsuitable_trades` is only a proxy (SWEEP records with origin TRADE_INDUCED).
2. `src/atlas/verifier/` now has V1 to V4 and V6 (scoped) to V12 (M3 and X1, 2026-12-06; scope in `docs/verification_plan.md`). V5 (state reconstruction, with I1 to I7 at every close) was added in WS-E; it re-prices positions on fresh quotes only.
3. ~~ADR-0010 is not applied.~~ Done 2026-12-06 (M1).
4. These packages are empty: `src/atlas/formal/`, `adversarial/`, `evaluation/`. So are `tests/formal`, `tests/adversarial`, `tests/mutation`, `tests/out_of_sample` and `tests/performance`.
5. `scripts/` has only `gen_schemas.py` and `generate_datasets.py`. These are missing: `run_clean_container.sh`, `freeze_commit.sh`, `check_submission_words.py`.
6. `benchmarks/golden/` has no golden hash yet, and the Dockerfile does not copy it.
7. `reporting/html.py` is minimal.
8. `docs/AI_AUDIT_LOG.md` has one entry, and that one was caught by inspection, not by a test. Two good real cases from this session:
   - the highspy `passModel` silent fallback;
   - the profile `model_copy` enum crash, now caught by a regression test.
9. Container timing has not been measured. The Docker image has not been built in this session.

## 4. Plan (spec section 20, approved): Must → Should → Stretch

Work in this order. After each item, run `ruff`, `mypy` and `pytest`, and commit on the branch.

### Must

- **M1 ADR-0010** (approved):
  - Remove `key_id` and `public_key_hex` from the `RunHeaderPayload` and `CheckpointPayload` contracts (`src/atlas/contracts/ledger_records.py`) and from the writers.
  - Bump the contracts schema version and regenerate `schemas/` (`scripts/gen_schemas.py`).
  - Keep the key in `public_key.pem`, `run_manifest.json` (`key_id = sha256(raw)[:16]`), `signatures.jsonl` and `checkpoints.jsonl`.
  - Add a test: two CLI runs with different keys give the same `logical_ledger_hash`, and `--workers 1` equals `--workers 4`.
  - Update `docs/domain_contracts.md` if it lists these fields.
- **M2 Honest counters (P7):** compute from the records.
  - `unauthorized_executions`: TXN records with no prior unused APPROVAL for the same basket and account, a nonce reuse, or a session outside the approval window.
  - `executed_unsuitable_trades`: from the V7 recomputation.
  - `unmanaged_passive_breaches`: breaches not cured or escalated within the window (V8 logic).
  - Share the logic, or keep the runner and verifier independent and have V12 compare them.
- **M3 Verifier V7 and V8**, plus V2 (cheap: checkpoint signatures against `public_key.pem`).
  - The verifier must stay independent of `atlas.compliance`. Use its own arithmetic, or the independent reference `compliance/reference.py`; spec 9.2 and 9.3 say which.
  - V7 needs the account state at each execution. Either reconstruct it (V5-lite: apply TXN, SETTLEMENT, COUPON, MATURITY, RECOVERY_PAYMENT, VALUATION and EVENT_APPLIED from `initial_state.json`), or check each recorded `state_hash_after`.
  - Pick the cheapest approach that is honest, and document it in the verifier docstring and `docs/verification_plan.md`.
  - Add a **tamper test** for each check in `tests/independent_verification/`: edit the ledger or evidence and assert FAIL.
  - Keep `atlas verify` at 20 s or less.
- **M4 Golden hash:**
  - Freeze the trigger logic and ADR-0010 first.
  - Run the sample config.
  - Write `benchmarks/golden/sample_logical_hash.txt`.
  - Add `COPY benchmarks/golden ./benchmarks/golden` to the Dockerfile.
  - Have `run-all` or `make run` compare against it.
- **M5:** `tests/test_no_hardcoded_ids.py` (scan `src/` for literal client and instrument ids such as `C001` and `INS001`). Also add one out-of-sample run in `tests/out_of_sample/`: a different seed and the evaluation dataset; assert verify PASS and 0 violations.
- **M6 Quick benchmark** (spec section 10, scaled down):
  - Strategies `reject_all` and `atlas_cvar`, plus `static_policy` if cheap.
  - 3 seeds, the same clients and scenario.
  - Metrics per spec 10.3: return, drawdown, CVaR, cost, breach-sessions, executed violations.
  - Put the code in `src/atlas/evaluation/`, a CLI or script entry, and the outputs (JSON and markdown table) in `benchmarks/results/`.
  - Every number must come from a committed command.
- **M7 Delivery:**
  - `scripts/run_clean_container.sh`: clean clone, `docker build`, timed `docker run`, verify, record the times.
  - `scripts/freeze_commit.sh`
  - `scripts/check_submission_words.py`: at most 800 whitespace tokens in the whole file.
  - Run `make run` in Docker and record the times. If the container run exceeds 90 s, profile; the main hotspots are pydantic validation and canonical JSON.
  - `SUBMISSION.md`: fill sections 1–8 with real numbers only. Mark "not done" items honestly.
  - Add an AI audit-log entry.
  - Update the README: run instructions, architecture, results.

### Should (start by about 12:00 IST on 6 December)

- **S1 Rogue-agent ablation:** an agent proposes violating baskets. With the gate on: 0 executed violations. With the gate off (sandbox): more than 0. Write the report to `benchmarks/results/`.
- **S2 Z3 proofs** in `src/atlas/formal/` and `tests/formal/`. F1 and F9 are defined in spec 9.1. Every property must be unsat, and each negative control (a planted bug) must be sat. Output `formal_report.json`.
- **S3** `docs/threat_model.md`.

### Stretch (in order; drop without claiming anything if time runs out)

- **X1** Verifier V4, V5, V6, V9, V10, V11.
- **X2** More strategies: `calendar_rebalancer`, `unconstrained_sandbox`, plus more seeds.
- **X3** Mutation-testing subset on `compliance/rules/*` and `execution/validation.py`. Report the score honestly.
- **X4** HTML report with per-client drill-down (within 15 MB).
- **X5** `atlas demo` scripts for the live defense (spec 15).

## 5. Timeline (IST, 6 December)

| Time | Goal |
|---|---|
| By 03:00 | M1 to M3 done |
| By 07:00 | M4 and M5 done |
| By 10:00 | M6 done |
| By 12:00 | M7 first pass, including the Docker timing |
| 12:00–15:00 | Should, then Stretch |
| 15:30 | Code freeze. Final clean-container run, golden hash check, `SUBMISSION.md` numbers, word count, merge to `main`, tag, push, freeze the commit hash |
| By 16:30 | Submit |

## 6. Pitfalls already found

- `model_copy(update=...)` skips validation. Never use it with untrusted or raw values.
- A spawn pool must not be created once per session (that cost about 2 s per session). Reuse `DecisionPool`.
- The highspy API takes `HighsLp`. Check that the solver status counters show no fallbacks.
- `AgentView.events` holds the whole history. Use the event-newness rule for anything edge-triggered.
- A bare `except` with `noqa: BLE001` is flagged by ruff RUF100 (BLE is not enabled). Use a plain comment.
- An edit to `src/` while a background run is going can be picked up by spawn workers. Do not edit `src/` during a timed run.
- On Windows, the console shows `�` for the em dash in verify output. That is cosmetic only.

## 7. Definition of done for the submission

- `make run` from a clean clone in Docker: exit 0, verify PASS, golden hash matches, times recorded.
- `ruff`, `mypy --strict` and `pytest` green. Coverage is reported.
- Every number in `README.md` and `SUBMISSION.md` traces to `benchmarks/results/`.
- `SUBMISSION.md` has at most 800 words, and the commit hash is frozen.
- The candidate can explain the gate, approvals, accounting, cure logic and the item T trigger change.

## 8. Prompt for the new chat

```text
You are continuing the ATLAS project (Yubi Engineering Campus Challenge, Problem 5) in
C:\Users\Dhruv\Desktop\Basel\yubi-challenge-atlas\yubi-challenge-atlas on branch
ws/e-hardening. Deadline: Sunday 6 Dec 2026 17:00 IST; code freeze 15:30 IST.

Read these first, in order:
1. docs/HANDOFF.md (full context, plan, pitfalls)
2. WORKSTREAM_STATUS.md
3. docs/ATLAS_IMPLEMENTATION_SPEC.md section 20 (approved scope; overrides 14 and 17), then
   the sections each task cites (8.2, 8.3, 9.1-9.13, 10, 11, 12, 13.3).

Decisions already made by me (the candidate), do not re-ask:
- ADR-0010 approved: implement it (remove key fields from RUN_HEADER/CHECKPOINT payloads).
- Spec 20 item T (trigger change) approved; keep it.
- Scope: Must, then Should, then Stretch, in the order in HANDOFF.md section 4.
- Roll number 23BCE1981 (already in SUBMISSION.md). Docker Desktop is running.

Rules: never commit to main directly; commit each finished item on ws/e-hardening with a
message ending "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"; run ruff, mypy
and pytest before each commit; no fabricated numbers (P7); fail closed (P6); FROZEN changes
need an ADR I approve. Ask me only for decisions that are genuinely mine. Keep
WORKSTREAM_STATUS.md current after each item.

Start with Must item M1 (ADR-0010), then M2 and M3. Goal: the best possible, fully honest
submission.
```
