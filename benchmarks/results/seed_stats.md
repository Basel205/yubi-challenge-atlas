# Benchmark seed statistics

- command: `atlas benchmark-stats --runs-dir results/benchmark_runs --strategies reject_all,static_policy,atlas_mv,atlas_cvar --seeds 10 --seed-base 1000`
- source: `atlas benchmark --seeds 10 --seed-base 1000 per strategy; reject_all and static_policy at 043c967 (logical hashes unchanged by ADR-0011), atlas_cvar and atlas_mv at 12e3d2f`
- code_commit: `043c967,12e3d2f`
- seeds: `[1000, 1001, 1002, 1003, 1004, 1005, 1006, 1007, 1008, 1009]`
- strategies: `['reject_all', 'static_policy', 'atlas_mv', 'atlas_cvar']`
- sessions: `500`
- accounts: `50`

n = 10 seeds. Intervals are 95% percentile bootstrap intervals of the mean (10000 resamples, RNG seed 12345). With 10 seeds they are wide; read them with the win counts. Sharpe and Sortino use a zero risk-free rate (the simulated cash leg earns nothing). Metric definitions: `src/atlas/evaluation/metrics.py`.

## Paired deltas, atlas_cvar minus baseline

Wins: seeds on which atlas_cvar was better in the metric's direction. A bold interval excludes zero.

| Baseline | Metric | Better | Mean delta | CI | Wins / seeds |
|---|---|---|---|---|---|
| atlas_mv | aggregate.annualised_return_pct | higher | 0.7957 | [-0.254, 1.9366] | 5 / 10 |
| atlas_mv | aggregate.sharpe | higher | 10.9129 | **[7.0488, 14.4867]** | 10 / 10 |
| atlas_mv | aggregate.sortino | higher | 137.9146 | **[75.0718, 201.6744]** | 10 / 10 |
| atlas_mv | aggregate.volatility_pct | lower | -2.0589 | **[-3.2358, -1.2184]** | 10 / 10 |
| atlas_mv | aggregate.max_drawdown_pct | lower | -2.8741 | **[-4.6247, -1.4243]** | 10 / 10 |
| atlas_mv | aggregate.cvar95_21s_bps | lower | -181.885 | **[-345.359, -62.041]** | 10 / 10 |
| atlas_mv | median_client_return_pct | higher | -1.0249 | **[-1.2021, -0.8617]** | 0 / 10 |
| atlas_mv | bottom_decile_client_return_pct | higher | 1.5508 | [-0.0867, 3.3334] | 6 / 10 |
| atlas_mv | worst_client_drawdown_pct | lower | -5.646 | **[-8.2498, -3.6155]** | 10 / 10 |
| atlas_mv | cost_drag_bps_per_year | lower | -73.986 | **[-82.314, -66.472]** | 10 / 10 |
| atlas_mv | passive_breach_sessions | lower | -86.1 | [-260.7, 110.4] | 6 / 10 |
| atlas_mv | withdrawal_shortfall_count | lower | -0.4 | [-1.2, 0.0] | 1 / 10 |
| atlas_mv | announced_withdrawal_shortfall_count | lower | -0.4 | [-1.2, 0.0] | 1 / 10 |
| reject_all | aggregate.annualised_return_pct | higher | 2.5387 | **[2.2251, 2.8324]** | 10 / 10 |
| reject_all | aggregate.sharpe | higher | 11.5746 | **[6.9554, 15.7631]** | 10 / 10 |
| reject_all | aggregate.sortino | higher | 139.0435 | **[75.2162, 206.3802]** | 9 / 10 |
| reject_all | aggregate.volatility_pct | lower | 0.3889 | **[0.1641, 0.6751]** | 0 / 10 |
| reject_all | aggregate.max_drawdown_pct | lower | 0.3676 | [-0.0279, 0.803] | 6 / 10 |
| reject_all | aggregate.cvar95_21s_bps | lower | 22.069 | [-3.257, 53.797] | 6 / 10 |
| reject_all | median_client_return_pct | higher | 2.3045 | **[2.131, 2.4707]** | 10 / 10 |
| reject_all | bottom_decile_client_return_pct | higher | 0.9561 | **[0.4577, 1.273]** | 9 / 10 |
| reject_all | worst_client_drawdown_pct | lower | -25.5866 | **[-28.4378, -21.6733]** | 10 / 10 |
| reject_all | cost_drag_bps_per_year | lower | 7.935 | **[6.785, 8.745]** | 0 / 10 |
| reject_all | passive_breach_sessions | lower | -3430.5 | **[-3790.9, -3040.2]** | 10 / 10 |
| reject_all | withdrawal_shortfall_count | lower | -0.8 | **[-1.0, -0.4]** | 9 / 10 |
| reject_all | announced_withdrawal_shortfall_count | lower | -0.8 | **[-1.0, -0.4]** | 9 / 10 |
| static_policy | aggregate.annualised_return_pct | higher | 0.0634 | [-0.7189, 0.8479] | 5 / 10 |
| static_policy | aggregate.sharpe | higher | 11.5488 | **[7.0004, 15.7346]** | 10 / 10 |
| static_policy | aggregate.sortino | higher | 138.8162 | **[72.9064, 205.1744]** | 9 / 10 |
| static_policy | aggregate.volatility_pct | lower | -3.028 | **[-3.1635, -2.8615]** | 10 / 10 |
| static_policy | aggregate.max_drawdown_pct | lower | -7.5646 | **[-7.9384, -7.2106]** | 10 / 10 |
| static_policy | aggregate.cvar95_21s_bps | lower | -456.755 | **[-488.786, -422.651]** | 10 / 10 |
| static_policy | median_client_return_pct | higher | -0.4094 | **[-0.8071, -0.0502]** | 3 / 10 |
| static_policy | bottom_decile_client_return_pct | higher | 0.4669 | [-0.5463, 1.5661] | 6 / 10 |
| static_policy | worst_client_drawdown_pct | lower | -11.2709 | **[-14.5354, -7.4872]** | 9 / 10 |
| static_policy | cost_drag_bps_per_year | lower | -6.792 | **[-10.748, -3.527]** | 10 / 10 |
| static_policy | passive_breach_sessions | lower | 3.5 | [-176.6, 177.0] | 4 / 10 |
| static_policy | withdrawal_shortfall_count | lower | -24.7 | **[-25.0, -24.1]** | 10 / 10 |
| static_policy | announced_withdrawal_shortfall_count | lower | -24.7 | **[-25.0, -24.1]** | 10 / 10 |

## Per strategy, mean over seeds

| Strategy | Metric | Mean | CI | Min | Max |
|---|---|---|---|---|---|
| atlas_cvar | aggregate.annualised_return_pct | 2.5687 | [2.2596, 2.8609] | 1.8333 | 3.283 |
| atlas_cvar | aggregate.sharpe | 12.2786 | [7.8085, 16.5133] | 1.4872 | 22.076 |
| atlas_cvar | aggregate.sortino | 140.196 | [74.8356, 205.1446] | 1.5066 | 324.363 |
| atlas_cvar | aggregate.volatility_pct | 0.4316 | [0.1784, 0.716] | 0.1463 | 1.2896 |
| atlas_cvar | aggregate.max_drawdown_pct | 0.4934 | [0.104, 0.9248] | 0.0526 | 1.7799 |
| atlas_cvar | aggregate.cvar95_21s_bps | 30.031 | [4.933, 61.511] | -0.41 | 120.4 |
| atlas_cvar | median_client_return_pct | 2.3045 | [2.1329, 2.4752] | 1.7954 | 2.7584 |
| atlas_cvar | bottom_decile_client_return_pct | 0.9561 | [0.4631, 1.2729] | -1.0473 | 1.3598 |
| atlas_cvar | worst_client_drawdown_pct | 3.9867 | [0.8283, 8.3438] | 0.7377 | 18.2081 |
| atlas_cvar | cost_drag_bps_per_year | 7.935 | [6.806, 8.749] | 3.44 | 9.39 |
| atlas_cvar | passive_breach_sessions | 782.6 | [547.1, 1097.7] | 322.0 | 1914.0 |
| atlas_cvar | withdrawal_shortfall_count | 0.2 | [0.0, 0.6] | 0.0 | 2.0 |
| atlas_cvar | announced_withdrawal_shortfall_count | 0.2 | [0.0, 0.6] | 0.0 | 2.0 |
| atlas_mv | aggregate.annualised_return_pct | 1.773 | [0.3774, 3.0193] | -2.1958 | 4.3973 |
| atlas_mv | aggregate.sharpe | 1.3657 | [0.6011, 2.0499] | -0.396 | 2.7262 |
| atlas_mv | aggregate.sortino | 2.2814 | [1.0864, 3.3743] | -0.5432 | 4.4766 |
| atlas_mv | aggregate.volatility_pct | 2.4905 | [1.4517, 3.9743] | 1.2087 | 6.68 |
| atlas_mv | aggregate.max_drawdown_pct | 3.3675 | [1.5625, 5.5975] | 0.7765 | 10.0101 |
| atlas_mv | aggregate.cvar95_21s_bps | 211.916 | [66.695, 407.253] | 30.27 | 777.14 |
| atlas_mv | median_client_return_pct | 3.3294 | [3.0576, 3.6348] | 2.8405 | 4.3688 |
| atlas_mv | bottom_decile_client_return_pct | -0.5948 | [-2.6162, 1.2384] | -6.0917 | 2.778 |
| atlas_mv | worst_client_drawdown_pct | 9.6327 | [5.6141, 14.375] | 3.1103 | 23.1185 |
| atlas_mv | cost_drag_bps_per_year | 81.921 | [74.222, 90.386] | 66.67 | 108.27 |
| atlas_mv | passive_breach_sessions | 868.7 | [634.3, 1133.4] | 413.0 | 1549.0 |
| atlas_mv | withdrawal_shortfall_count | 0.6 | [0.0, 1.8] | 0.0 | 6.0 |
| atlas_mv | announced_withdrawal_shortfall_count | 0.6 | [0.0, 1.8] | 0.0 | 6.0 |
| reject_all | aggregate.annualised_return_pct | 0.03 | [0.0263, 0.0334] | 0.0196 | 0.0382 |
| reject_all | aggregate.sharpe | 0.704 | [0.6213, 0.789] | 0.4911 | 0.8951 |
| reject_all | aggregate.sortino | 1.1525 | [0.9946, 1.307] | 0.7265 | 1.5266 |
| reject_all | aggregate.volatility_pct | 0.0427 | [0.0412, 0.0443] | 0.0398 | 0.0472 |
| reject_all | aggregate.max_drawdown_pct | 0.1258 | [0.1181, 0.1345] | 0.1086 | 0.1529 |
| reject_all | aggregate.cvar95_21s_bps | 7.962 | [7.471, 8.504] | 6.76 | 9.75 |
| reject_all | median_client_return_pct | 0.0 | [0.0, 0.0] | 0.0 | 0.0 |
| reject_all | bottom_decile_client_return_pct | 0.0 | [0.0, 0.0] | 0.0 | 0.0 |
| reject_all | worst_client_drawdown_pct | 29.5733 | [28.8124, 30.6632] | 27.8624 | 33.7992 |
| reject_all | cost_drag_bps_per_year | 0.0 | [0.0, 0.0] | 0.0 | 0.0 |
| reject_all | passive_breach_sessions | 4213.1 | [3967.3, 4444.5] | 3481.0 | 4782.0 |
| reject_all | withdrawal_shortfall_count | 1.0 | [1.0, 1.0] | 1.0 | 1.0 |
| reject_all | announced_withdrawal_shortfall_count | 1.0 | [1.0, 1.0] | 1.0 | 1.0 |
| static_policy | aggregate.annualised_return_pct | 2.5053 | [1.6608, 3.3138] | 0.1488 | 4.4653 |
| static_policy | aggregate.sharpe | 0.7298 | [0.4891, 0.9752] | 0.0638 | 1.4131 |
| static_policy | aggregate.sortino | 1.3798 | [0.9044, 1.8659] | 0.1098 | 2.6363 |
| static_policy | aggregate.volatility_pct | 3.4596 | [3.2553, 3.707] | 3.061 | 4.3792 |
| static_policy | aggregate.max_drawdown_pct | 8.058 | [7.6296, 8.4429] | 6.825 | 8.8753 |
| static_policy | aggregate.cvar95_21s_bps | 486.786 | [462.782, 509.595] | 406.26 | 546.65 |
| static_policy | median_client_return_pct | 2.7139 | [2.2817, 3.1368] | 1.5916 | 3.7747 |
| static_policy | bottom_decile_client_return_pct | 0.4892 | [-0.4477, 1.2588] | -2.7051 | 2.1625 |
| static_policy | worst_client_drawdown_pct | 15.2576 | [13.7906, 16.9283] | 12.2275 | 21.0745 |
| static_policy | cost_drag_bps_per_year | 14.727 | [11.991, 18.056] | 9.41 | 25.63 |
| static_policy | passive_breach_sessions | 779.1 | [496.6, 1149.7] | 370.0 | 2112.0 |
| static_policy | withdrawal_shortfall_count | 24.9 | [24.7, 25.0] | 24.0 | 25.0 |
| static_policy | announced_withdrawal_shortfall_count | 24.9 | [24.7, 25.0] | 24.0 | 25.0 |
