# ATLAS workstream status

Updated: 2026-12-06 (M1 done).
Specification: `docs/ATLAS_IMPLEMENTATION_SPEC.md` version 1.2. Section 20 (deadline scope),
item T and ADR-0010 were approved by the candidate on 2026-12-05.
Branch: `ws/e-hardening` (from `main` at `daeec8c`). Next steps: `docs/HANDOFF.md`.

This file replaces the earlier audit of the same date, which described WS-D as
failing lint and type checks. That is no longer true.

## Workstream completion

| Workstream | Status | Evidence | Open work |
|---|---|---|---|
| WS-0 contracts and scaffolding | Merged | `milestone-0`; contracts, schemas, ADR-0001 to ADR-0009 | ADR-0010 implemented (M1): ledger `SCHEMA_VERSION` 2, no key fields in `RUN_HEADER`/`CHECKPOINT` |
| WS-A finance core | Merged | `milestone-2`; pricing, simulation, clients, datasets | Out-of-sample run not yet done |
| WS-B1 compliance engine | Merged | rules, gate, approvals, headroom, state machine | Formal and mutation checks are in the Cut or Should tier (spec 20.2) |
| WS-B2 independent reference | Merged | `milestone-3`; differential tests pass | — |
| WS-C execution, ledger, liquidity | Merged | `milestone-4`; TOCTOU, replay, recovery and clearing tests pass | — |
| WS-D decision layer | Merged; full sample run completes | `daeec8c`; 500-session sample run exits 0 with 0 INCIDENTs | Trigger change (spec 20.2 item T) approved and implemented |
| WS-E verification | Partial | `atlas verify` implements V1, V3, V12 | V7 and V8 (Must); V2, V4 to V6 if time allows; tamper tests |
| WS-F evaluation and delivery | Partial | CLI (`run`, `verify`, `report`, `run-all`), Dockerfile, README, SUBMISSION placeholders | Benchmark, golden hash, delivery scripts, real numbers in SUBMISSION |

## Fixes made in this audit

- highspy model passed as a `HighsLp` object. The positional call raised `TypeError`
  on every solve, so every LP fell back to scipy.
- Run-scoped spawn pool for Step 5. Canonical JSON fast path. Headroom probes skip
  evidence hashing (advisory only). Final replay reuses the in-memory records.
- Profile updates re-validated instead of `model_copy(update=...)`. This fixed the
  crash at session 250.
- Step 5 fails closed per account (P6): `INCIDENT` `DECISION_PIPELINE_ERROR`, and the run
  continues.
- Optimization triggers (spec 20.2 item T): credit events only for held issuers;
  events trigger once; level conditions are drift-gated and staggered.
- Regression tests: `tests/unit/test_decision_layer_regressions.py`.

## Quality checks (2026-12-05)

| Check | Result |
|---|---|
| `uv run ruff check src tests` | Passed |
| `uv run ruff format --check src tests` | Passed |
| `uv run mypy src tests` (strict, from `pyproject.toml`) | Passed, 170 files |
| `uv run pytest -q` | Passed, 95 tests |
| Full sample run (500 sessions, workers 4) | Exit 0, 103 s, ledger 118 MB, 2,309 LP solves, 0 INCIDENTs |
| `atlas verify` | PASS (V1, V3, V12), 11 s |
| Workers 1 vs 4 (50 sessions) | Identical except key-derived `CHECKPOINT` fields (ADR-0010) |

## Must items (spec 20.2, HANDOFF section 4)

| Item | Status | Evidence |
|---|---|---|
| M1 ADR-0010 | Done | `tests/determinism/test_cli_logical_hash.py`: two CLI runs (workers 1 and 4, different ephemeral keys, 4 sessions) give byte-identical ledgers and one logical hash |
| M2 honest counters | Pending | |
| M3 verifier V2, V7, V8 | Pending | |
| M4 golden hash | Pending | |
| M5 no-hardcoded-ids, out-of-sample | Pending | |
| M6 quick benchmark | Pending | |
| M7 delivery | Pending | |

## Known gaps (not to be claimed in SUBMISSION.md)

- `summary.json` counters `unauthorized_executions` and `unmanaged_passive_breaches`
  are not measured yet (hardcoded or never incremented).
- Container timing is not measured yet: Docker Desktop was not running.

## Candidate inputs (resolved 2026-12-05)

- Spec section 20, item T and ADR-0010: approved. Scope: Must, then Should, then Stretch.
- Roll number: 23BCE1981 (in `SUBMISSION.md`).
- Docker Desktop: running (Docker 29.7.2).
