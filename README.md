# ATLAS

ATLAS is a deterministic, simulated portfolio-management and compliance system for
fixed-income-centred client portfolios. **Agents propose, the gate decides, one writer
executes, the ledger is the truth, and the verifier trusts none of them.** Agents never
execute trades. Every proposed basket passes an authoritative compliance gate that signs a
single-use, account-, snapshot- and ruleset-bound Ed25519 approval. One executor commits
transactions to a hash-chained ledger. An independent verifier, which imports none of the
run code, re-derives the safety counters from the evidence package.

## One command

```sh
make run
```

This builds the pinned image and runs `atlas run-all --config configs/sample.yaml --golden
benchmarks/golden/sample_logical_hash.txt` with no network. The container runs the 500-session
sample (50 clients), verifies the package independently, writes `results/report.html`, and
compares the logical ledger hash with the committed golden hash. It exits non-zero if any
step fails (4 for a golden-hash mismatch). It prints:

```
ATLAS run: OK <logical ledger hash>
V1_LEDGER_CHAIN: PASS — verified <n> records
V2_CHECKPOINTS: PASS — ...
V3_APPROVALS: PASS — ...; unauthorized_executions=0
V7_SUITABILITY: PASS — ...; executed_unsuitable_trades=0
V8_PASSIVE_BREACHES: PASS — ...; unmanaged_passive_breaches=0
V12_SUMMARY: PASS — manifest hash and 6 counters agree with the evidence
/app/results/report.html
golden hash: MATCH <logical ledger hash>
```

Without Docker: `make run-local` (needs [uv](https://docs.astral.sh/uv/)).
`scripts/run_clean_container.sh` clones a commit into a temporary directory, builds, runs and
prints the timings.

## Session lifecycle (spec 8.1)

```
 0 Open ─► 1 Opening events ─► 2 Agent view ─► 3 Mark to market ─► 4 Passive sweep
   (snapshot)  (settle, coupons,     (available      (VALUATION)         (SWEEP, state machine,
               deposits, events)     facts only)                          R25 timers, cases)
                                                                             │
 11 Close ◄─ 10 Durable commit ◄─ 9 Prepare ◄─ 8 Final gate ◄─ 7 Liquidity ◄─ 6 Prefilter ◄─ 5 Decisions
 (reconcile,   (TXN append, fsync,  (R05 checks   (VERDICT,      clearing        (non-          (agents in
  checkpoint)   then apply)          on overlay)   signed          (pro rata)     authoritative)  parallel,
                                                   APPROVAL)                                       PROPOSAL)
```

Agents (profiling, allocation, risk, rebalancing, cure planner) run in parallel per account in step 5 and
talk only through a permissioned in-process bus. Steps 6 to 11 run in one process in sorted
order. `--workers 1` and `--workers N` give byte-identical ledgers.

## Verify

```sh
uv run atlas verify results
```

The verifier (`src/atlas/verifier`, imports only `atlas.contracts`) implements:

| Check | What it re-derives |
|---|---|
| V1 | Hash chain from genesis, sequence, record schema |
| V2 | Ed25519 checkpoint signatures; the last record is a signed checkpoint |
| V3 | Every approval's signature, payload hash, nonce; every `TXN` covered by a single-use approval with equal legs, session window and limit prices |
| V7 | Every executed basket bound to an `APPROVE` verdict; pre-trade state equals the sweep; cure mode and gate decision re-derived |
| V8 | Passive breaches detected and escalated within the R25 window |
| V12 | Summary counters equal the recomputed counters |

V4, V5, V6, V9, V10 and V11 are **not implemented**; `verification_report.json` lists them
under `not_implemented`. Scope limits are in `docs/verification_plan.md`.

## Tests, benchmark

```sh
make check        # ruff, ruff format, mypy --strict, schema check, pytest
make benchmark    # atlas benchmark: 3 strategies x 3 seeds, writes benchmarks/results/
make words        # SUBMISSION.md word limit
```

`atlas run --config configs/out_of_sample.yaml` runs the out-of-sample universe, clients and
scenario under another seed.

## Results

From `benchmarks/results/quick_benchmark.md` (`make benchmark`: 500 sessions, 50 clients,
seeds 1000 to 1002, same market path per seed for every strategy). Ranges are over the three seeds.

| Strategy | Ann. return % (time-weighted) | Max drawdown % | CVaR95 21-session bps | Breach account-sessions | Escalated | Safety counters |
|---|---|---|---|---|---|---|
| `reject_all` (never trades) | 0.03 to 0.04 | 0.12 to 0.15 | 8 to 10 | 4,078 to 4,782 | 10 to 13 | 0 / 0 / 0 |
| `static_policy` | 0.91 to 3.99 | 6.83 to 8.84 | 469 to 547 | 370 to 472 | 0 | 0 / 0 / 0 |
| `atlas_cvar` | 2.47 to 3.03 | 0.08 to 0.19 | 3 to 11 | 477 to 633 | 0 | 0 / 0 / 0 |

All 9 packages pass `atlas verify`. Safety counters are the verifier's recomputed
unauthorized executions, executed unsuitable trades and unmanaged passive breaches. Against
`static_policy`, `atlas_cvar` cut max drawdown by 6.7 to 8.6 points and CVaR by 466 to 535 bps
on every seed; its return was higher on two seeds and lower on one (mean +0.41 points). It had
more breach account-sessions than `static_policy` (+24 to +263), none of them unmanaged past
their R25 windows. Three seeds give no confidence interval; every seed is listed in the results file.

Full sample run (`configs/sample.yaml`, seed 42): 58,792 ledger records, 931 executed baskets,
verify 9.9 s. Out-of-sample run (`configs/out_of_sample.yaml`): 2,171 executed baskets, verify
PASS, all counters 0. `scripts/run_clean_container.sh` from a fresh clone (commit `7c628ee`, Docker
Desktop on Windows, results on a named volume, warm base-image cache): build 19.6 s, container
120.6 s (run, verify, report, golden MATCH), total 140.2 s. The 180 s total budget of spec 12.4
is met; the 90 s container budget is **not**.

## Your own data

`atlas run --config FILE` takes a YAML config like `configs/sample.yaml`. Its paths point to
instruments, clients, scenario, rulesets and model configs. Input formats are the JSON Schemas
in `schemas/`. Invalid input exits with code 3.

## Repository map

- `src/atlas/contracts`: immutable domain and evidence contracts
- `src/atlas/compliance`: the 25 rules, authoritative gate, approvals, state machine
- `src/atlas/agents`, `src/atlas/optimization`: proposing agents, CVaR LP and baselines
- `src/atlas/orchestration`: session lifecycle, parallel decisions, safety counters
- `src/atlas/ledger`: single writer, checkpoints, replay, recovery
- `src/atlas/verifier`: independent evidence checks
- `src/atlas/evaluation`: strategy benchmark and metrics read from evidence
- `configs`, `policies`, `datasets`, `schemas`: reproducible inputs
- `tests`: unit, property, differential, invariant, integration, out-of-sample
- `docs`: specification, architecture, ADRs (`docs/decisions`), AI audit log

## Limitations

Synthetic data only; not market data, investment advice, a brokerage system or a claim of
regulatory compliance. A process holding the signing key can sign anything; an operator who
rewrites the whole ledger is detectable only against an externally published logical hash.
