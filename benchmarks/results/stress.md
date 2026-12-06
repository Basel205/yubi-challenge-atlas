# Stress matrix

- command: `atlas stress --config configs/sample.yaml`
- config: `configs/sample.yaml`
- sessions: `500`

Each scenario runs alone (no rule change), then `atlas verify` checks the package. Safety counters are the verifier's recomputed values (unauthorized / unsuitable / unmanaged). Metric definitions: `src/atlas/evaluation/metrics.py`. Announced withdrawals were known before their session and are funded (ADR-0011); unannounced redemptions cannot be anticipated. Wall-clock times are in `stress.json` only: the matrix may share the machine with other runs.

| Scenario | Verify | Checks passed | Safety counters | Breach account-sessions | Escalated | Infeasible | TXNs | Withdrawal shortfalls (announced/all) | Ann. return % | Max DD % | CVaR95 21s bps |
|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline | PASS | 12/12 | 0/0/0 | 424 | 0 | 0 | 954 | 0/0 | 2.31 | 0.17 | 11 |
| rate_shock | PASS | 12/12 | 0/0/0 | 1270 | 0 | 0 | 1595 | 0/0 | 2.87 | 0.14 | 10 |
| credit_deterioration | PASS | 12/12 | 0/0/0 | 439 | 0 | 0 | 1071 | 0/0 | 2.75 | 0.17 | 11 |
| liquidity_freeze | PASS | 12/12 | 0/0/0 | 1308 | 0 | 0 | 1163 | 0/0 | 2.38 | 0.16 | 12 |
| redemption_pressure | PASS | 12/12 | 0/0/0 | 465 | 0 | 0 | 1043 | 0/13 | 2.49 | 0.18 | 11 |
| systemic_combined | PASS | 12/12 | 0/0/0 | 438 | 0 | 0 | 1078 | 0/0 | 2.51 | 0.17 | 11 |
