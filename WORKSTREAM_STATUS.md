# ATLAS workstream status

Updated: 2026-12-06 early morning IST (M1 to M6 done; M7 in progress).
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
| WS-E verification | Partial | `atlas verify` implements V1 to V4 and V6 (scoped) to V12 with tamper tests | V5 (state reconstruction) and V6 identities I2 to I6 not implemented |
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
| Full run after M1 to M3 (2026-12-05 23:10 IST, 500 sessions, workers 4, Windows host) | Exit 0, 105 s wall including `uv run` (summary `wall_seconds` 99.4), ledger 117,682,100 bytes, 58,792 records, 931 executed baskets |
| `atlas verify` after M3 (same package) | PASS on V1, V2 (20 checkpoints), V3 (931 approvals), V7 (931 baskets), V8 (401 breach account-sessions), V12; 9.9 s; recomputed `unauthorized_executions` 0, `executed_unsuitable_trades` 0, `unmanaged_passive_breaches` 0 |
| Docker run after M4 (2026-12-05 night, not a clean timing: host was running pytest at the same time) | Exit 0, golden MATCH, verify PASS. 5 m 45 s for `docker run`; summary `wall_seconds` 336.5 versus 99.4 on the host. The 90 s container budget (spec 12) is not met yet; cause not separated (CPU contention or bind-mount write speed). M7 must measure on an idle host. |
| Full out-of-sample run (2026-12-05 night, `atlas run --config configs/out_of_sample.yaml`, Windows host) | Exit 0, 2 m 50 s wall (summary `wall_seconds` 161.9, other work on the host at the same time), 75,941 records, logical hash `375e3e62…593a5`. `atlas verify` PASS on all 6 checks in 18 s: 2,171 approvals and transactions, 369 breach account-sessions; all three safety counters 0; aggregate return 28.0564%. |
| Workers 1 vs 4 (50 sessions) | Identical except key-derived `CHECKPOINT` fields (ADR-0010) |

## Must items (spec 20.2, HANDOFF section 4)

| Item | Status | Evidence |
|---|---|---|
| M1 ADR-0010 | Done | `tests/determinism/test_cli_logical_hash.py`: two CLI runs (workers 1 and 4, different ephemeral keys, 4 sessions) give byte-identical ledgers and one logical hash |
| M2 honest counters | Done | `orchestration/counters.py` measures `unauthorized_executions`, `executed_unsuitable_trades`, `unmanaged_passive_breaches` from records (no constants); `tests/integration/test_safety_counters.py` shows a forged TXN is counted |
| M3 verifier V2, V7, V8 | Done | V1, V2, V3 (strengthened: signatures, single use, window, legs, prices), V7 (scoped), V8 (scoped), V12 (counters); one or more tamper tests per check; scope in `docs/verification_plan.md` |
| M4 golden hash | Done | `benchmarks/golden/sample_logical_hash.txt` = `fec8425a…c8480` from `atlas run --config configs/sample.yaml`. `atlas run-all --golden FILE` exits 4 on mismatch; the Docker `CMD` and `make run-local` pass it. The Linux container (`docker run atlas:local`) printed `golden hash: MATCH`, so Windows host and Linux image agree. |
| M5 no-hardcoded-ids, out-of-sample | Done | `tests/test_no_hardcoded_ids.py` scans every string literal in `src/` against the 164 ids in `datasets/` and the id patterns: 0 hits. `configs/out_of_sample.yaml` (seed 7777, OOS universe, clients and scenario, ruleset v1 only, no edge-client events). `tests/out_of_sample/` runs 30 sessions: verify PASS, counters 0, trades only `OOS*` instruments. Full 500-session OOS run recorded below. |
| M6 quick benchmark | Done | `atlas benchmark` (`src/atlas/evaluation/`), `make benchmark`. `reject_all`, `static_policy`, `atlas_cvar` x seeds 1000 to 1002 x 500 sessions: all 9 packages verify PASS, all safety counters 0. Results: `benchmarks/results/quick_benchmark.{md,json}` (code `6f5b876`). `atlas_mv` is implemented but not run. |
| M7 delivery | Done (pending candidate review) | Done: `scripts/run_clean_container.sh`, `freeze_commit.sh`, `check_submission_words.py` (committed inside `6f5b876` by mistake, together with the rename fix), audit log (4 real entries), README. `SUBMISSION.md` drafted (689 words after S1 and S2, needs candidate approval; commit hash set at freeze). Clean clone via `run_clean_container.sh` at `7c628ee` (idle host, named volume): build 19.6 s, container 120.6 s, total 140.2 s, golden MATCH, exit 0. Total budget 180 s met; container budget 90 s not met. |
| S1 rogue-agent ablation | Done | `atlas ablation` (`src/atlas/adversarial/rogue_agents.py`, `src/atlas/evaluation/unconstrained_sandbox.py`, `ablation.py`; `configs/ablation_rogue.yaml`). 500 sessions, 50 accounts: 3,711 rogue baskets in 8 attack kinds. Gate on: 1,288 prefilter drops, 2,423 gate rejections, 0 approved, 0 executed; verifier counters 0/0/0. Gate off (per-basket reference counterfactual, not compounded): 3,711 executed without authorization, 3,283 with a new rule breach, 428 on a stale version. `EXCLUDED_ISSUER` was never constructible (no excluded issuer or sector is quoted). Cross-account and replay attacks are not injected (covered by R05 tests). Results: `benchmarks/results/ablation.{md,json}`. Golden hash unchanged (MATCH). |
| S2 Z3 proofs F1, F9 | Done | `atlas prove` / `make prove` (`src/atlas/formal/model.py`, `proofs.py`); results `benchmarks/results/formal_report.json`. Proofs unsat: F1 (b = 0), F1-general (`10000*E <= L*N + b`), F9a (128-bit products and sum cannot overflow under the bounds), F9b (cross-multiplication equals the rational comparison for N > 0). Negative controls sat: off-by-one, constant 1000, UNKNOWN treated as PASS, 64-bit width, `<` for `<=`. Finding: F1 as written is false when a grandfather baseline covers the excess (counterexample in the report; GAP-021). `tests/formal/`: all six ratio rules call the modelled predicate (production and reference); 303 seeded boundary samples conform to production and reference. Solver `unknown` fails closed. Not done: F2 to F8, infeasibility cores. |
| S3 threat model | Done | `docs/threat_model.md`: assets, trust boundaries, and for each of the six actors of spec 13.5 the attack, control, test and residual risk, plus the three explicit residual risks. Gaps found while writing it and closed: no test covered `merge_tighten` (added `tests/unit/test_llm_adapter.py`, 6 tests); the R05 test asserted 8 of the 10 failure codes (added `test_r05_payload_hash_and_reservation_checks` for PAYLOAD_HASH_MISMATCH and RESERVATION_INVALID). Open residuals: crash at every step plus `--resume` is not tested; the approval constructor guard is not a process boundary. |
| X1 verifier V4, V9, V10, V11 | Done (V5, V6 not done) | `src/atlas/verifier/evidence_checks.py`, wired into `atlas verify`; `market_snapshots.jsonl` is now a required evidence file. V4: approval legs equal the verdict's allocated basket (limit price never looser), account version rebuilt from `version_after` fields, active ruleset, session snapshot. V9: every clearing recomputed (pro rata, lots, cursor chain and rotation, minimum-ticket zeroing; the whole-position sell exemption needs holdings, so below the ticket both outcomes are accepted). V10: snapshot and ruleset hashes recomputed against `SESSION_OPEN` and `RUN_HEADER`. V11: quotes, events, proposals and approvals use no later fact. 11 tamper tests and a missing-file test (ledger edits are resealed by an insider, except the early-event test, which appends an unsealed record in memory because the 10-session fixture has no events; a FAIL must be a finding, not unreadable evidence). V9 differential test (`tests/independent_verification/test_v9_differential.py`): on 400 seeded clearings (over capacity, rotation, minimum-ticket zeroing all reached) the verifier accepts every production allocation and catches every one-lot shift between accounts. PASS on the 500-session sample (300 clearings, 39 over capacity, 53 cursor moves; verify 10 s), the out-of-sample run (2,171 executions, 895 clearings) and the 500-session rogue run (1,504 clearings). A first V9 version wrongly required no rationing when demand fits; the rogue run showed minimum-ticket zeroing, and the check was replaced by the exact recomputation. Run path unchanged. |
| X1 follow-up: V6 scoped, V9 differential | Done | V6 (`verify_accounting`): every posting balances (I1); each `TXN` leg's gross recomputed from quantity and execution price and its net checked; `TXN` postings re-derived from the legs (P&L against the carrying value taken from the holdings credit); each receivable settled once with matching postings; journal receivables never negative (I7). Not checked: I2 to I6 (need V5), carrying value, fee schedule, event cash movements (no postings in the ledger). PASS on sample (1,558 posted records), out-of-sample (3,061) and rogue (40). Tamper tests: fee that does not add up; balanced but wrong posting; unbalanced settlement is rejected by the record contract when the ledger is read (V0). |
| X1 fix: account version after a ruleset activation | Done | Re-verifying the 9 benchmark packages with the 11-check verifier failed V4 and V11 on `atlas_cvar_seed1002` and `static_policy_seed1002` ("approval account_version 15 but account at 14", C015, session 300). Cause in the verifier, not the run: `RULESET_ACTIVATED` adds one to the version of each account with baseline changes and carries no `version_after`. The verifier now applies that bump. Regression test added. All 9 benchmark packages now PASS all 11 checks. Benchmark metrics unchanged. |
| X4 evidence report | Done | `results/report.html` rebuilt (`src/atlas/reporting/evidence_data.py`, `report_template.html`, `html.py`): one offline file (CSP `default-src 'none'`, no network, about 440 KB on the sample). Shows: verification status, book NAV against capital in (opening NAV plus applied client flows from `EVENT_APPLIED.applied_paise`), accounts in breach per session, invested share of the book, breaches by rule, market and rule events, a sortable and filterable client table, and per-client detail (NAV with breach shading and a compliance-state strip, holdings, trades, breach episodes, cases, client events, profile limits), the 11 verifier checks with the not-implemented gaps, and provenance. Every figure is read from the package files. `tests/unit/test_report.py` (5 tests): offline and self-contained, embedded data equals the manifest and verification report, per-client breach sessions recomputed from sweeps equal `client_results.json` and the summary counter, `</script>` in evidence text cannot break out of the data block, missing verification report shown as not run. Checked by eye in a browser at 800 and 1280 px; dark mode viewed served over local HTTP at 1280 px (overview, tables, client detail): readable. |
| Reference oracle: unpriced SELL | Done | The basket property test, run alone, failed: the reference removed a holding whose SELL leg has no usable price; the gate leaves it (the leg cannot execute, R04 fails it). Reference aligned to the gate; both already rejected such baskets, so no decision and no golden hash changes. Deterministic regression test fails on the old reference. Not seen in the full suite because Hypothesis draws different examples there (it mines constants from loaded modules). |
| X5 tamper demonstration | Done | `atlas tamper-demo` (`src/atlas/adversarial/tamper_demo.py`, about 20 s): a 10-session run signed with a fixed demonstration key, then 7 outsider forgeries (edit a trade, re-chain with another key, flip a signature bit, edit a quote, relax a ruleset threshold, understate a counter, delete the public key) and 4 insider forgeries resealed with the run key (execute without approval, replay a trade, approve a basket breaching R14, hide a breach). 11 of 11 caught by their target check; insider forgeries pass V1 and V2. Exits non-zero otherwise. Test: `tests/adversarial/test_tamper_demo.py`. Also fixed mojibake in the CLI help text. |

## Known gaps (not to be claimed in SUBMISSION.md)

- V7 does not recompute post-trade rule measures (needs V5); V8 checks recorded sweeps and
  does not re-run them. Both limits are stated in `docs/verification_plan.md`.
- Container budget of 90 s is not met (120.6 s measured in M7).
- Sample run holds only cash from about session 325 to 499 (found while building the report). Not a defect in the optimizer: ruleset v2 (session 300) raises the rating floor from BBB to AA, which excludes every debt and liquid fund (rated AA-), the T-bills have matured, and the remaining eligible bonds have negative or near-zero expected return with 2 to 4% volatility in the stress scenario, while cash has zero return and zero risk in the model. The CVaR LP therefore returns 100% cash as its optimum (LP inputs traced at session 320 for the first three account types that came back all-cash; not every archetype was traced). A model with a cash yield or new T-bill issues would behave differently; changing either alters the golden hash and needs an ADR.

## Candidate inputs (resolved 2026-12-05)

- Spec section 20, item T and ADR-0010: approved. Scope: Must, then Should, then Stretch.
- Roll number: 23BCE1981 (in `SUBMISSION.md`).
- Docker Desktop: running (Docker 29.7.2).
