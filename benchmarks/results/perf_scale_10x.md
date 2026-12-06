# Performance: 500 accounts x 50 sessions

- command: `atlas perf --config configs/scale_10x.yaml --workers 4 --sessions 50 --name perf_scale_10x`
- machine: `Windows-11-10.0.26300-SP0`, 20 logical CPUs, Python 3.12.3
- same logical ledger hash for every worker count: **True**

Timed from outside the run (`src/atlas/evaluation/perf.py`); one run per worker count, so the figures are single measurements on a shared desktop, not averages.

## Throughput and scaling

| Workers | Session loop s | Sessions/s | Account-sessions/s | Speed-up | Wall s | Status |
|---|---|---|---|---|---|---|
| 4 | 125.27 | 0.399 | 199.6 | 1.0x | 155.98 | OK |

## Stage latency, 4 worker(s)

| Stage | Calls | p50 ms | p95 ms | p99 ms | Max ms | Total s | Share of loop |
|---|---|---|---|---|---|---|---|
| session | 50 | 2321.047 | 2704.276 | 12278.0 | 12278.0 | 125.272 |  |
| scenario_matrix | 50 | 7.718 | 10.737 | 49.82 | 49.82 | 0.437 | 0.3% |
| decisions | 50 | 573.136 | 773.75 | 6224.904 | 6224.904 | 34.622 | 27.6% |
| gate | 13874 | 0.944 | 1.272 | 2.48 | 10.134 | 13.494 | 10.8% |
| execute | 50 | 61.444 | 105.372 | 218.651 | 218.651 | 3.395 | 2.7% |
| ledger_append | 76945 | 0.34 | 1.192 | 1.591 | 58.284 | 38.772 | 31.0% |
