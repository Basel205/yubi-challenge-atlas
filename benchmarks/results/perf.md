# Performance: 50 accounts x 50 sessions

- command: `atlas perf --config configs/sample.yaml --workers 1,2,4 --sessions 50 --name perf`
- machine: `Windows-11-10.0.26300-SP0`, 20 logical CPUs, Python 3.12.3
- same logical ledger hash for every worker count: **True**

Timed from outside the run (`src/atlas/evaluation/perf.py`); one run per worker count, so the figures are single measurements on a shared desktop, not averages.

## Throughput and scaling

| Workers | Session loop s | Sessions/s | Account-sessions/s | Speed-up | Wall s | Status |
|---|---|---|---|---|---|---|
| 1 | 12.8 | 3.908 | 195.4 | 1.0x | 15.9 | OK |
| 2 | 13.35 | 3.744 | 187.2 | 0.96x | 16.59 | OK |
| 4 | 12.67 | 3.945 | 197.2 | 1.01x | 15.84 | OK |

## Stage latency, 1 worker(s)

| Stage | Calls | p50 ms | p95 ms | p99 ms | Max ms | Total s | Share of loop |
|---|---|---|---|---|---|---|---|
| session | 50 | 183.23 | 430.929 | 929.659 | 929.659 | 12.795 |  |
| scenario_matrix | 50 | 7.995 | 8.719 | 9.499 | 9.499 | 0.401 | 3.1% |
| decisions | 50 | 64.199 | 219.079 | 636.749 | 636.749 | 5.259 | 41.1% |
| gate | 7352 | 0.389 | 0.946 | 1.119 | 18.641 | 3.359 | 26.2% |
| execute | 37 | 3.469 | 11.419 | 22.833 | 22.833 | 0.225 | 1.8% |
| ledger_append | 6734 | 0.344 | 1.124 | 1.391 | 4.766 | 3.144 | 24.6% |

## Stage latency, 2 worker(s)

| Stage | Calls | p50 ms | p95 ms | p99 ms | Max ms | Total s | Share of loop |
|---|---|---|---|---|---|---|---|
| session | 50 | 183.421 | 360.617 | 2534.97 | 2534.97 | 13.354 |  |
| scenario_matrix | 50 | 7.884 | 8.483 | 9.447 | 9.447 | 0.398 | 3.0% |
| decisions | 50 | 53.25 | 136.878 | 2247.937 | 2247.937 | 5.567 | 41.7% |
| gate | 700 | 0.953 | 1.181 | 1.326 | 1.981 | 0.663 | 5.0% |
| execute | 37 | 3.287 | 10.554 | 24.696 | 24.696 | 0.219 | 1.6% |
| ledger_append | 6734 | 0.348 | 1.136 | 1.393 | 12.943 | 3.205 | 24.0% |

## Stage latency, 4 worker(s)

| Stage | Calls | p50 ms | p95 ms | p99 ms | Max ms | Total s | Share of loop |
|---|---|---|---|---|---|---|---|
| session | 50 | 170.387 | 354.278 | 2494.094 | 2494.094 | 12.675 |  |
| scenario_matrix | 50 | 7.95 | 8.334 | 8.606 | 8.606 | 0.397 | 3.1% |
| decisions | 50 | 44.593 | 133.72 | 2209.767 | 2209.767 | 4.963 | 39.2% |
| gate | 700 | 0.962 | 1.274 | 1.924 | 2.243 | 0.683 | 5.4% |
| execute | 37 | 3.653 | 10.763 | 24.717 | 24.717 | 0.217 | 1.7% |
| ledger_append | 6734 | 0.346 | 1.141 | 1.455 | 8.574 | 3.188 | 25.2% |
