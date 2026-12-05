> Extracted from docs/ATLAS_IMPLEMENTATION_SPEC.md (Version 1.1).

## 10. Benchmark specification

### 10.1 Strategies (same scenario, same clients, same seed)

| Strategy | Description |
|---|---|
| `reject_all` | Never submits a basket (control) |
| `static_policy` | Archetype policy portfolio bought at start, never rebalanced; cure planner active for breaches |
| `calendar_rebalancer` | Heuristic baseline allocation, rebalanced every 21 sessions |
| `unconstrained_sandbox` | CVaR allocator with **no gate**, executed in an isolated sandbox for analysis only; counts the breaches the gate prevents |
| `atlas_mv` | ATLAS pipeline with mean-variance allocation |
| `atlas_cvar` | The full ATLAS pipeline (CVaR allocation) |

### 10.2 Design

- **Seeds:** profile `quick` = 5 seeds, `full` = 30 seeds (`configs/benchmark.yaml`). Each seed produces one market path and client event set shared by all strategies.
- **Scenario sets:** `baseline` plus each named scenario of 7.9 (stress results reported separately from baseline).
- **Pairing:** differences computed per seed (`delta_s = metric_atlas_s - metric_baseline_s`).
- **Statistics:** mean, median, standard deviation, and 95% paired bootstrap confidence interval (10,000 resamples, fixed seed). Also report every individual seed and the worst case.

### 10.3 Metrics (per client, then aggregated; `evaluation/metrics.py`)

- Daily time-weighted return `r_t = (NAV_t - NAV_{t-1} - net_flow_t) / (NAV_{t-1} + net_flow_t)` with flows applied at session open.
- Net annualized return (geometric, 252-day), volatility `std(r) * sqrt(252)`, Sharpe with `rf` equal to the average simulated short rate, maximum drawdown on the cumulative index, 95% CVaR of rolling 21-session returns (historical, bps), tracking error against the static policy benchmark.
- Turnover (traded value divided by average NAV, annualized), total costs, cost drag in bps.
- Liquidity: withdrawal shortfall count and amount (`amount - applied_paise`), income coverage (applied divided by scheduled).
- Compliance: the three counters of 2.3, `passive_breach_sessions`, time to cure, escalations, infeasible accounts, rejected proposals by rule, rejection rate.
- Fixed-income analytics: modified duration, DV01, convexity (analytic), credit exposure, rating and maturity distributions at the end of each month.
- Cross-sectional: median client return, bottom-decile return, worst-client drawdown, distribution by archetype.

### 10.4 Ablations

Optimizer (`calendar_rebalancer` vs `atlas_mv` vs `atlas_cvar`); gate on and off (rogue run, 9.4); look-ahead isolation on and off (shows what leakage would hide, for the report only).

### 10.5 Infrastructure benchmarks (`evaluation/infra_bench.py`)

Runs at 50, 500 and 5,000 accounts (separate `make benchmark-scale`, never in `make run`; the 5,000 case may use a shorter horizon, stated in the output). Reports: account-sessions per second, runtime, gate and executor latency (p50, p95, p99), LP solve time, peak memory (`psutil`), CPU utilization, ledger write throughput, failed events, retry volume, audit verification time, and the logical ledger hash equality between 1 worker and N workers. Environment parameters (CPU model, cores, RAM, OS, Python and library versions, image digest) go in `environment.json`.

### 10.6 Reporting rules

No number in prose or in `SUBMISSION.md` without a source file under `benchmarks/results/`. Results are labelled as synthetic simulation. Count of rejected proposals is never conflated with count of prevented executions; the ablation reports both.

---
