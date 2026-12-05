# ATLAS workstream status

Audit date: 2026-12-05 (IST)  
Specification reviewed: `docs/ATLAS_IMPLEMENTATION_SPEC.md` version 1.1  
Git branch: `ws/d-decision-layer`  
HEAD: `eb1e2a9c4303d332b6d42e881b0528f4383b2a35` (`milestone-4`, also `main`)

## Git and worktree

Committed milestone tags are `milestone-0`, `milestone-2`, `milestone-3`, and
`milestone-4`. There is no `milestone-1`, `milestone-5`, or later tag.
`milestone-4` merged WS-C. The current worktree deliberately contains an
uncommitted update to the implementation specification and untracked WS-D source
directories (`agents`, `optimization`, `messaging`, `escalation`, and
`orchestration`). Those changes were preserved during this audit.

## Workstream completion

| Workstream | Evidence-backed status | Implemented/committed evidence | Remaining evidence or work |
|---|---|---|---|
| WS-0 contracts and scaffolding | Merged, partially verified | `milestone-0`; contracts, core, domain, policies, schemas, configs, ADR-0001..0009 | No independent audit of every v1.1 behavior beyond the current test suite; spec update itself remains uncommitted. |
| WS-A finance core | Merged, tested by available suite | `milestone-2`; pricing, simulation, clients, data quality, synthetic and evaluation datasets | M5 gate is not evidenced by a tag or complete scenario/edge/no-look-ahead test inventory. |
| WS-B1 compliance engine | Merged, tested by available suite | merged commit `d2bae63`; rules, gate, approvals, headroom, state machine | Formal/mutation/adversarial verification required by the spec is absent. |
| WS-B2 independent reference | Merged, differential tests passing | `milestone-3`; `compliance/reference.py`, `tests/differential/` | Differential coverage exists but does not prove all frozen-rule cases. |
| WS-C execution, ledger, liquidity | Merged, tested by available suite | `milestone-4`; accounting, execution, ledger, liquidity | Current tests cover TOCTOU, replay/recovery, accounting properties and clearing; broader crash/fairness gate is not separately evidenced. |
| WS-D decision layer | In progress; not integrated or verified | Untracked implementations in `src/atlas/{agents,optimization,messaging,escalation,orchestration}` | 58 strict-mypy errors; lint and format failures; no WS-D tests; orchestration references stale/nonexistent interfaces. M6 is not complete. |
| WS-E verification | Not started | No `verifier/`, `formal/`, `adversarial/`, or independent-verification/formal/mutation test trees | Entire verification workstream and its gates are outstanding. |
| WS-F evaluation and delivery | Not started | Supporting benchmark directory only | No `evaluation/`, `reporting/`, `cli/`, README, SUBMISSION, Dockerfile, or delivery scripts/results. |

## Source inspection

Committed source directories are substantive implementations: `accounting`,
`clients`, `compliance`, `contracts`, `core`, `crypto`, `data_quality`, `domain`,
`execution`, `ledger`, `liquidity`, `pricing`, and `simulation`. Their file
contents are non-placeholder code and are exercised only to the extent listed
below. No `TODO`, `FIXME`, `XXX`, or `NotImplementedError` placeholder was found
in `src/` or `tests/`; the WS-D problem is interface drift rather than empty files.

WS-D has substantive agent, optimizer, messaging, escalation, and session-runner
code, but is not functional as a whole. Confirmed integration breaks include stale
`RulesetManager`, `InstrumentBook`, ledger recovery, idempotency, escalation,
trigger, and rounding interfaces. Its runner also lacks a tested public CLI
connection. Because no WS-D test file exists, its behavior is unverified.

Missing source areas required by the specification: `verifier`, `formal`,
`adversarial`, `evaluation`, `reporting`, and `cli`.

## Quality checks actually run

| Check | Result |
|---|---|
| `uv run ruff check .` | Failed: WS-D lint violations (line length, import order, simplification and typing-oriented Ruff rules). |
| `uv run ruff format --check .` | Failed: 18 WS-D files would be reformatted. |
| `uv run mypy --strict src tests scripts` | Failed: 58 errors in 10 WS-D files; existing committed source is not reported by this run. |
| `uv run python scripts/gen_schemas.py --check` | Passed. |
| `uv run pytest --cov=atlas --cov-report=term-missing --cov-report=xml` | Completed and produced `coverage.xml`; terminal result was interrupted by the command host after collection/progress, so no pass claim is made from that run. |
| `uv run pytest -q` | Passed: 81 passed in 13.62 seconds. |
| Property/differential tests | Included in the passing 81: `tests/property/` and `tests/differential/`. |

The passing suite includes unit, property, differential, determinism/recovery,
TOCTOU, data-quality, rule-change, and multi-account clearing tests. It contains
no WS-D, formal, mutation, adversarial, independent-verification, out-of-sample,
or performance test files.

## Required root files

Required by the challenge/specification but currently missing: `README.md`,
`SUBMISSION.md`, and `Dockerfile`. `src/` and `tests/` are present.

## Dependencies, blockers, and next steps

The first dependency-valid incomplete workstream is WS-D (M6). Repair its stale
interfaces against the committed WS-0..WS-C contracts, add focused unit and
integration tests, and run an actual sample orchestration run. Then close M6 with
worker-count determinism and message-permission/one-basket tests. WS-E and WS-F
must follow; they cannot be declared complete from directory presence.

No frozen contract was modified during the audit.

## Post-audit WS-D repair evidence

After the audit, WS-D configuration/orchestration was reconciled with the merged
APIs and a one-session, 50-account sample smoke run completed with status `OK`
and logical ledger hash
`3e3071119c53d0347255fd563818bb5ce598d45991a972a24f9325b79e94b3bb`.
The full existing test suite was then rerun successfully: **81 passed in 12.88s**.
This is not an M6 completion claim: strict mypy and Ruff remain failing in WS-D,
and no dedicated decision-layer, worker-count determinism, or one-basket/message
permission tests have yet been added.
