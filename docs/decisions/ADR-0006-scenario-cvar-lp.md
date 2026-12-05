# ADR-0006: Scenario CVaR Linear Program with Credit Loss Counted Once

- **Date:** 2026-12-05
- **Status:** Accepted — approved by the candidate (Basel Ali Khan)
- **Sections:** 8.6, 8.7

## Context
Fixed-income portfolios face asymmetric credit default tail risk and interest-rate shocks. Subtracting an expected credit loss penalty in the objective when defaults are already realized inside scenario returns double-counts credit risk and over-penalizes corporate bonds.

## Decision
The allocation optimizer solves a deterministic single-threaded HiGHS linear program over `S = 300` scenarios (`H = 21` sessions, `alpha = 0.95`) where scenario returns explicitly incorporate carry, duration-approximated yield shocks, spread shocks, and Bernoulli default/LGD realizations. Expected return is the scenario mean with no separate ECL haircut. Hard compliance limits become linear LP constraints tightened by `safety_margin_bps_of_limit`, never soft penalties.

## Alternatives Considered
1. Mean-variance optimization only (implemented as `atlas_mv` baseline for empirical comparison, not primary allocator because variance understates asymmetric default tails).
2. Adding analytical PD * LGD deduction to scenario means (rejected: double counts default losses).

## Consequences
- **Benchmarks (`evaluation/`):** `atlas_cvar` is evaluated paired-seed against `atlas_mv`, `calendar_rebalancer`, `static_policy`, `reject_all`, and `unconstrained_sandbox`.
- **Determinism:** HiGHS runs single-threaded (`threads=1`, `random_seed=0`, dual simplex) with `scipy.optimize.linprog` fallback and heuristic policy fallback.
