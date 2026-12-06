# AI Assistance Audit Log

AI assistants (Claude Opus 5.5, Gemini and other code generators) drafted parts of the code,
schemas and tests. Design decisions are recorded as ADRs in `docs/decisions/` and were made or
approved by the candidate. Every change was accepted only after the test suite and a verified
run. The entries below are real defects in AI-generated output: how each was found, why it
happened, and the fix.

## Defects in generated code

| Date | Area | Flawed output | How it was found | Diagnosis | Fix |
|---|---|---|---|---|---|
| 2026-12-06 | Withdrawal liquidity (`optimization/constraints.py`, rebalancing agent) | The liquidity floor counted liquid *securities* as covering scheduled withdrawals, and the rebalancing agent spent all settled cash on buys. 34 to 46 of 258 withdrawals per seed went unpaid in 500-session `atlas_cvar` runs, while every safety check passed. | `withdrawal_shortfall_count` was non-zero in the 10-seed benchmark for withdrawals scheduled since session 0. | A withdrawal is paid only from settled cash on its session; a liquid fund is not cash that day. The 200 bps no-trade band also hid the small target change a cash floor in the LP would make. | Reserve cash for announced withdrawals due within 3 sessions and add fast-settling SELL legs that pass the normal gate (ADR-0011). Unpaid announced withdrawals: 0.2 per run over 10 seeds. Tests: `tests/unit/test_withdrawal_funding.py`. |
| 2026-12-05 | CVaR LP solve (`optimization/cvar_lp.py`) | `Highs.passModel` was called with positional arrays. That overload rejects them, so every call raised `TypeError`; a broad `except` caught it and every LP silently ran on the scipy fallback, ignoring the pinned HiGHS options. | Hardening the full sample run to its LP time budget. | A broad `except Exception` around the primary solver turned a programming error into a silent fallback. | Build a `highspy.HighsLp` object and pass that. `tests/unit/test_highspy_no_fallback.py` calls the HiGHS path directly and requires `OPTIMAL`. |
| 2026-12-05 | Profile updates (`clients/event_generator.py`) | New profiles were built with `ClientProfile.model_copy(update=...)`, which skips validation, so enum fields stayed plain strings. | The full sample run crashed at session 250 on the first profile update. | Pydantic's `model_copy(update=...)` neither validates nor coerces. | Re-validate with `ClientProfile.model_validate(...)` at every update site. Test `test_revalidated_profile_update_coerces_enum_strings`. |
| 2026-12-05 | Allocation dispatch (`orchestration/config.py`) | The `else` branch of the strategy dispatch ran the CVaR LP for any unknown `allocation` value, so a typo silently ran CVaR (fail-open). | Code review while adding the `reject_all` benchmark control. | No validation of the config value. | `load_run_config` rejects unknown names (exit 3). Test `test_unknown_allocation_fails_closed`. |
| 2026-12-06 | Container user (`Dockerfile`, `make run`) | The image ran as fixed uid 10001 while `make run` bind-mounted the host's `results/`. On Linux that directory is root-owned or mode 755, so the run failed with `Permission denied` at once. The timing script used `chmod 0777` on its own directory and so never showed it. | Reproduced with a root-owned volume before submission. | A fixed container uid cannot match an arbitrary host owner, and the test script did not use the documented mount. | `docker/entrypoint.sh` starts as root only to pick a user that can write the mount, drops privileges with `setpriv` and never runs ATLAS as root. CI runs `make run` on Linux, including the root-owned and unwritable cases. |
| 2026-12-05 | Hardcoded-id test (`tests/test_no_hardcoded_ids.py`) | The scan assumed every dataset file is a list of rows; instrument books are keyed objects, so no instrument id was collected and the test would have passed vacuously. | The test's own non-vacuity assertion failed (60 ids found, more than 100 expected). | Wrong assumption about the instrument book format. | Read the book's keys as ids; the scan now covers 164 ids. |
| 2026-12-05 | JSON Schemas (`PriceDecimal`, `RateDecimal`) | `Field(ge=0)` combined with `WithJsonSchema({"type": "string"})` emitted an invalid `"ge": 0` keyword in `instrument.schema.json`. | Schema inspection. | Pydantic merges `Field` metadata into the custom schema even when the JSON type is a string. | `AfterValidator` plus regex patterns `^\d+\.\d{6}$` / `^\d+\.\d{8}$`. |

## Design proposals rejected in review

| Area | Generated proposal | Why it was wrong | Adopted design |
|---|---|---|---|
| Cure acceptance | Minimise a weighted L2 distance across violated rules | A large gain on one rule can mask a worsening or new breach on another | Component-wise: nothing worsens, one strictly improves (ADR-0002) |
| Approvals | Unsigned hash-only approval token | No authenticity, version binding or replay protection | Ed25519-signed approval bound to account version, snapshot, ruleset and nonce (ADR-0003) |
| Clearing order | Compliance gate before shared-liquidity clearing | Scaling quantities after approval invalidates ratios, lots and minimum tickets | Prefilter, clearing, then the authoritative gate (ADR-0008) |
| Randomness | One global PRNG seeded at start-up | Worker scheduling shifts later draws, so `--workers 1` and `--workers N` differ | Derived streams keyed per component and session (ADR-0004) |
| Arithmetic | `float` with tolerances | Boundary flips and cross-platform drift | Integer paise and bps, `Decimal`, exact cross-multiplication (ADR-0005) |
| Commit order | Mutate live state, then append to the ledger | A crash between the two leaves state the ledger does not show | Overlay, durable append and fsync, then apply (ADR-0001) |
