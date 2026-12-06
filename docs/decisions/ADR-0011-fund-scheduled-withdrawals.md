# ADR-0011: Fund Scheduled Client Withdrawals Before They Fall Due

- **Date:** 2026-12-06
- **Status:** Accepted. Approved by the candidate on 2026-12-06 ("Yes, fix it", decision D1 in
  `docs/IMPROVEMENT_PLAN.md`). This changes the golden logical hash.
- **Sections:** 5.3 (scheduled withdrawals), 7 (decision layer), 9.8 and 12.5 (golden hash)

## Context

A `CLIENT_WITHDRAWAL` is paid in the event step from settled cash only: `applied = min(cash,
request)`. The rest is recorded as `shortfall_paise` and is never paid later.

Scheduled withdrawals are in the client profile from session 0 (`available_session`). The ATLAS
optimizers still left some of them unpaid:

- `atlas_cvar`, seed 1000, 500 sessions: 42 shortfalls in 10 accounts. The median unpaid share
  was 99.8 % of the request.
- `atlas run --sessions 100` on `configs/sample.yaml` (seed 42): 7 of 44 withdrawals were short at
  session 84, 16,990,696 paise unpaid in total.

Root cause:

1. The optimizer's liquidity floor (R16 and the coverage obligation in
   `src/atlas/optimization/constraints.py`) counts liquid *securities* toward the obligation, not
   cash. A liquid fund cannot pay a withdrawal on the day it is due.
2. The rebalancing agent spends all settled cash on buys.
3. The 200 bps no-trade band hides the need. One withdrawal is about 35 bps of NAV, so a cash
   floor inside the LP alone would not trigger a sale.

## Decision

For the ATLAS strategies (`cvar`, `mean_variance`), the rebalancing agent funds announced
withdrawals (`src/atlas/agents/withdrawal_funding.py`):

1. Every session it computes `need`: the largest cumulative amount of announced withdrawals due
   in the next `lead` sessions (default 3, one more than the longest settlement lag) that
   receivables due by then do not cover.
2. Buys never spend that amount (`cash_avail = cash - need`).
3. If settled cash is below `need`, it adds SELL legs. These are holdings whose settlement lag
   delivers the proceeds before the first uncovered withdrawal, taken fastest-settling and most
   liquid first, in whole lots. The quantity covers the gap after spread and fee. Planned
   rebalancing sells that settle in time count first.
4. The basket carries the trigger code `WITHDRAWAL_FUNDING`.
5. If the rebalance basket fails the compliance dry run and no trimmed version passes, the
   agent proposes a `RAISE_CASH` basket of funding sales only. Found in the first
   `atlas_mv` rerun (seed 1000): the mean-variance target for C010 was 100 % cash, the
   "sell everything" basket failed R16 and R17 every session, and the withdrawal at session
   336 went unpaid. With the fallback, 480 units of INS001 are sold at session 333 and the
   withdrawal is paid in full. The sample golden hash is unchanged by this step.

The SELL legs go through the same compliance gate, approval and execution as every other leg.
Nothing bypasses the gate.

Scope limits:

- Unannounced redemptions (`redemption_pressure` scenario) cannot be anticipated and are not
  funded.
- Accounts in cure mode (breach detected, curing, infeasible, escalated) are planned by the
  cure planner, not by the rebalancing agent (`is_cure_mode` in
  `src/atlas/orchestration/parallel.py` and `src/atlas/agents/rebalancing.py`), so their
  withdrawals are not funded. Found in a review after the 10-seed rerun: every remaining
  unpaid announced withdrawal (8 in seed 1006, 1 out of sample) is on such an account.
  Funding inside the cure planner would have to pass the cure-mode gate (trade rules and
  R24) and changes the golden hash, so it needs its own ADR.
- `static_policy` and `reject_all` are unchanged, so the baselines stay comparable to earlier
  runs.

## Alternatives considered

1. **A cash floor in the CVaR LP.** Rejected. The 200 bps no-trade band suppresses the resulting
   small target change, so no sale happens. It would also not cover `mean_variance`.
2. **Pay the shortfall later from the next proceeds.** Rejected. Section 5.3 defines a scheduled
   withdrawal by its session. A late payment is still a failure to the client, and the event
   step semantics are frozen.
3. **Document it as a limitation.** This was the bail-out if the fix was not green by 13:00 IST.

## Measured effect

`atlas run --sessions 100 --workers 2`, `configs/sample.yaml` (seed 42), old code at `043c967`
against the new code. Both packages verify 12/12.

| | Old | New |
|---|---|---|
| Withdrawal shortfalls | 7 of 44 | 0 of 44 |
| Annualised return % | 3.6885 | 3.6882 |
| Executed transactions | 408 | 417 |
| Breach account-sessions | 14 | 15 |
| Cost drag bps/yr | 3.23 | 3.23 |

Full sample run (`atlas run --config configs/sample.yaml`, 500 sessions, seed 42), new code:
258 withdrawals, 0 short. Logical hash `a9b9c72d…` (was `fec8425a…`).

Old code, `atlas_cvar`, 500 sessions, seeds 1000 to 1009 (packages from the 10-seed benchmark at
`043c967`): 34 to 46 of 258 withdrawals short per seed, 81,854,830 to 125,088,966 paise unpaid
per seed. Rerun on the new code at `12e3d2f` (`benchmarks/results/seed_stats.md`): 0.2 unpaid
announced withdrawals per run for `atlas_cvar` and 0.6 for `atlas_mv`, against 24.9 for
`static_policy`. 18 of 20 optimizer runs pay every announced withdrawal. The 8 left (seed 1006)
are on accounts already escalated to a human after an infeasible cure, which ATLAS does not
trade. Stress matrix (`benchmarks/results/stress.md`): 0 announced withdrawals unpaid in all 6
scenarios; the 13 under `redemption_pressure` are unannounced.

Scope proof: 30-session runs of `static` and `reject_all` produce the same logical hashes
before and after the change (`852714f8…` and `4f5d69cb…`).

## Impact

- **Golden hash:** `benchmarks/golden/sample_logical_hash.txt` is regenerated. Every
  `atlas_cvar` and `atlas_mv` evidence package (benchmark, stress matrix, ablation,
  out-of-sample) is rerun.
- **Verifier (`src/atlas/verifier/`):** no change. The new legs are ordinary approved SELL
  transactions, so V1 to V12 check them like any other.
- **Independent reference (`src/atlas/compliance/reference.py`) and formal model
  (`src/atlas/formal/`):** no change. No rule changes.
- **Metrics:** `announced_withdrawal_shortfall_count` counts shortfalls of withdrawals known
  before their session (`available_session < event_session`), the ones this ADR funds. The
  stress matrix shows `announced/all`, so unannounced redemptions stay visible.
- **Tests:** `tests/unit/test_withdrawal_funding.py` covers the need, the deadline, receivables,
  unannounced withdrawals and the sale fraction. A slow test runs 90 sessions of the sample
  config and asserts that no scheduled withdrawal is short.
