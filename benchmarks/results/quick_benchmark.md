# Quick strategy benchmark

- command: `atlas benchmark --config configs/sample.yaml --seeds 3 --seed-base 1000 --strategies reject_all,static_policy,atlas_cvar`
- config: `configs/sample.yaml`
- seeds: `[1000, 1001, 1002]`
- strategies: `['reject_all', 'static_policy', 'atlas_cvar']`
- sessions: `500`
- accounts: `50`
- code commit: `6f5b876` (branch `ws/e-hardening`), Windows 11 host, Python 3.12, 4 workers; 37 m 42 s for all 9 runs
- note: `summary.json` `aggregate_return_pct` is final over initial NAV and counts client deposits as growth; the returns here are time-weighted with flows removed, so the two are not comparable

Metric definitions: `src/atlas/evaluation/metrics.py`. Returns and costs are annualised over 252 sessions. Safety counters are the verifier's recomputed values (unauthorized / unsuitable / unmanaged).

| Strategy | Seed | Ann. return % | Vol % | Max DD % | CVaR95 21s bps | Median client % | Worst client DD % | Cost drag bps/yr | Turnover /yr | TXNs | Withdrawal shortfalls | Breach sessions | Escalated | Infeasible | Safety counters | Verify |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| atlas_cvar | 1000 | 2.47 | 0.19 | 0.19 | 11 | 2.11 | 0.81 | 8.4 | 1.23 | 1154 | 42 | 633 | 0 | 0 | 0/0/0 | PASS |
| atlas_cvar | 1001 | 3.00 | 0.17 | 0.08 | 3 | 2.56 | 0.82 | 8.1 | 1.67 | 1237 | 37 | 614 | 0 | 0 | 0/0/0 | PASS |
| atlas_cvar | 1002 | 3.03 | 0.17 | 0.09 | 3 | 2.54 | 0.81 | 8.5 | 1.55 | 1139 | 43 | 477 | 0 | 0 | 0/0/0 | PASS |
| reject_all | 1000 | 0.03 | 0.05 | 0.15 | 10 | 0.00 | 30.10 | 0.0 | 0.00 | 0 | 1 | 4782 | 13 | 0 | 0/0/0 | PASS |
| reject_all | 1001 | 0.03 | 0.04 | 0.12 | 8 | 0.00 | 27.86 | 0.0 | 0.00 | 0 | 1 | 4078 | 10 | 0 | 0/0/0 | PASS |
| reject_all | 1002 | 0.04 | 0.04 | 0.12 | 8 | 0.00 | 29.88 | 0.0 | 0.00 | 0 | 1 | 4092 | 10 | 0 | 0/0/0 | PASS |
| static_policy | 1000 | 0.91 | 3.24 | 8.84 | 547 | 1.59 | 15.46 | 14.0 | 1.38 | 802 | 25 | 370 | 0 | 0 | 0/0/0 | PASS |
| static_policy | 1001 | 2.36 | 3.25 | 6.83 | 469 | 2.77 | 12.23 | 9.4 | 0.92 | 1100 | 25 | 472 | 0 | 0 | 0/0/0 | PASS |
| static_policy | 1002 | 3.99 | 3.55 | 7.67 | 506 | 3.77 | 12.89 | 11.3 | 1.08 | 1066 | 25 | 453 | 0 | 0 | 0/0/0 | PASS |

## Paired deltas, atlas_cvar minus baseline (per seed)

| Baseline | Metric | Per seed | Mean | Min | Max |
|---|---|---|---|---|---|
| reject_all | aggregate.annualised_return_pct | 1000: 2.436, 1001: 2.9729, 1002: 2.994 | 2.801 | 2.436 | 2.994 |
| reject_all | aggregate.max_drawdown_pct | 1000: 0.0377, 1001: -0.0395, 1002: -0.0291 | -0.0103 | -0.0395 | 0.0377 |
| reject_all | aggregate.cvar95_21s_bps | 1000: 1.46, 1001: -4.38, 1002: -5.78 | -2.9 | -5.78 | 1.46 |
| reject_all | cost_drag_bps_per_year | 1000: 8.43, 1001: 8.12, 1002: 8.52 | 8.3567 | 8.12 | 8.52 |
| reject_all | passive_breach_sessions | 1000: -4149.0, 1001: -3464.0, 1002: -3615.0 | -3742.6667 | -4149.0 | -3464.0 |
| static_policy | aggregate.annualised_return_pct | 1000: 1.5637, 1001: 0.6353, 1002: -0.9651 | 0.4113 | -0.9651 | 1.5637 |
| static_policy | aggregate.max_drawdown_pct | 1000: -8.6448, 1001: -6.7442, 1002: -7.5715 | -7.6535 | -8.6448 | -6.7442 |
| static_policy | aggregate.cvar95_21s_bps | 1000: -535.44, 1001: -465.61, 1002: -503.62 | -501.5567 | -535.44 | -465.61 |
| static_policy | cost_drag_bps_per_year | 1000: -5.54, 1001: -1.29, 1002: -2.77 | -3.2 | -5.54 | -1.29 |
| static_policy | passive_breach_sessions | 1000: 263.0, 1001: 142.0, 1002: 24.0 | 143.0 | 24.0 | 263.0 |
