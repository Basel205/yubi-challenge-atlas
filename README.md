# ATLAS

ATLAS is a deterministic, simulated portfolio-management and compliance system for
fixed-income-centred client portfolios. **Agents propose, the gate decides, one writer
executes, the ledger is the truth, and the verifier trusts none of them.** Agents never
execute trades. Every proposed basket passes an authoritative compliance gate that signs a
single-use, account-, snapshot- and ruleset-bound Ed25519 approval. One executor commits
transactions to a hash-chained ledger. An independent verifier, which imports none of the
run code, re-derives the safety counters from the evidence package.

## Five-minute tour

| Look at | What it shows |
|---|---|
| `make run` | The one command: pinned image build, 500-session sample run, independent verify, report, golden-hash check. |
| [`benchmarks/results/sample_report.html`](benchmarks/results/sample_report.html) | A snapshot of the report `make run` writes, with the session replay (play, pause, scrubber, live readout). Download it and open it in a browser; GitHub shows HTML files as source. |
| [`benchmarks/results/dashboard.html`](benchmarks/results/dashboard.html) | Offline evidence dashboard over every committed result: 10-seed statistics, stress matrix, rogue-agent ablation, mutation and Z3 results (`make dashboard`). |
| [`benchmarks/results/seed_stats.md`](benchmarks/results/seed_stats.md) | 4 strategies on 10 seeds with bootstrap intervals (section Results below). |
| [`benchmarks/results/stress.md`](benchmarks/results/stress.md) | 6 stress scenarios, each run alone and verified. |
| [`docs/decisions/`](docs/decisions/) | ADR-0001 to ADR-0011, one per decision that changes behaviour or the golden hash. |

In 40 benchmark runs, 6 stress scenarios and the out-of-sample run, the independent verifier
counts 0 unauthorized executions, 0 executed unsuitable trades and 0 unmanaged passive
breaches. Against a static policy on the same 10 seeds, `atlas_cvar` cuts max drawdown from
8.06% to 0.49% and CVaR95 from 487 to 30 bps at a return that is not distinguishable.

![Overview of the evidence report for the 500-session sample run](docs/images/report_overview.png)

*The report `make run` writes (`benchmarks/results/sample_report.html`): book value, accounts
in breach and share invested over the two years, with the verifier result and the safety
counters at the top.*

## One command

```sh
make run
```

Needs Docker; `make run` also needs `make`. Without `make` (for example on Windows), run the
same two steps it runs, from the repository root (works in bash, zsh and PowerShell):

```sh
docker build -t atlas:local .
docker run --rm --network none -v "$PWD/results:/app/results" atlas:local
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
V4_BINDING: PASS — ...
V5_STATE_RECONSTRUCTION: PASS — 50 accounts rebuilt from initial_state.json ...
V6_ACCOUNTING: PASS — ...
V7_SUITABILITY: PASS — ...; executed_unsuitable_trades=0
V8_PASSIVE_BREACHES: PASS — ...; unmanaged_passive_breaches=0
V9_LIQUIDITY: PASS — ...
V10_MARKET_CONSISTENCY: PASS — ...
V11_LOOK_AHEAD: PASS — ...
V12_SUMMARY: PASS — manifest hash and 6 counters agree with the evidence
/app/results/report.html
golden hash: MATCH <logical ledger hash>
```

Without Docker: `make run-local` (needs [uv](https://docs.astral.sh/uv/)).

`make run` creates `results/` and mounts it into the container. The image's entrypoint
(`docker/entrypoint.sh`) starts as root only to choose an unprivileged user that can write
that mount, then drops privileges before ATLAS runs. It uses `atlas` (uid 10001) when that
user can write the mount. Otherwise it uses the directory's owner, so on Linux the evidence
files belong to you. If no unprivileged user can write the mount, it exits with code 3 and
says why. ATLAS never runs as root. CI job `one-command-run` runs `make run` on Linux and
checks the root-owned and unwritable cases.

Inside the image, `ATLAS_STAGE_DIR` makes the run write the package on the container disk and
copy it byte for byte to the mount at the end. On Docker Desktop, the run's many small appends
through a bind mount were the bottleneck. Timings of `make run` on this Windows host (Docker
Desktop, warm build cache):

- writing straight to the mount: 397.6 s in total, of which the run took 374.2 s;
- with staging: 159.0 s in total, of which the run took 120.3 s.

The ledger hash is unchanged (golden MATCH).

`results/report.html` is a single offline page built only from the package files: book NAV
against capital in, accounts in breach and invested share per session, breaches by rule, a
client table with per-client detail (NAV path, compliance states, holdings, trades, cases),
the verifier's checks and gaps, and the run's hashes. Open it in any browser; it makes no
network requests.
`scripts/run_clean_container.sh` clones a commit into a temporary directory, builds, runs and
prints the timings.

## Architecture

```mermaid
flowchart TB
  subgraph S1["Each session"]
    direction LR
    IN["Inputs<br/>clients, instruments,<br/>scenario, rulesets"] --> SIM["Market snapshot and<br/>client events<br/>simulation/, clients/"] --> ST["Account state<br/>changed only by applying<br/>committed ledger records"]
  end
  subgraph S2["Agents: propose only, in parallel per account"]
    direction LR
    A1["Profiling, allocation<br/>(CVaR LP, HiGHS), risk,<br/>rebalancing, withdrawal funding"] --> BUS[["Permissioned<br/>message bus"]]
    A2["Cure planner<br/>(accounts in breach)"] --> BUS
  end
  subgraph S3["Single writer, sorted order"]
    direction LR
    PF["Prefilter"] --> LC["Liquidity clearing<br/>pro rata"] --> G["Compliance gate<br/>25 rules, signs<br/>Ed25519 approval"] --> X["Executor<br/>re-checks approval"] --> L[("Hash-chained ledger<br/>SHA-256, fsync")]
  end
  subgraph S4["Evidence"]
    direction LR
    V["Independent verifier<br/>V1 to V12, imports<br/>no run code"] --> R["report.html"]
  end
  S1 --> S2 --> S3 --> S4
```

Agents cannot write state or execute; they only send proposals over the bus. The gate is the
only component that signs approvals, and the executor is the only one that writes the ledger.
Account state changes only by applying committed ledger records, so live state always equals a
replay of the ledger. The verifier reads the evidence package and nothing else.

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
| V4 | Every executed approval bound to its basket's legs, the account version rebuilt from the ledger, the active ruleset and the session's snapshot |
| V5 | Every account rebuilt from `initial_state.json`; every recorded state hash, session-close hash and trial balance matches; positions on fresh quotes re-priced from the published snapshot; coupon and maturity cash recomputed; I1 to I7 hold at every close |
| V6 | Postings balance; `TXN` and settlement postings re-derived from the legs; receivables never negative |
| V7 | Every executed basket bound to an `APPROVE` verdict; pre-trade state equals the sweep; cure mode and gate decision re-derived |
| V8 | Passive breaches detected and escalated within the R25 window |
| V9 | Every liquidity clearing recomputed (pro rata, lots, cursor, minimum ticket); executions within allocations |
| V10 | Snapshot hashes recompute and match `SESSION_OPEN`; ruleset hashes recompute and match the run header |
| V11 | No quote, event, proposal or approval uses a fact published after its session |
| V12 | Summary counters equal the recomputed counters |

**Not implemented:** re-pricing positions valued on a stale or missing quote (V5 takes their
markdown from the `VALUATION` record) and recomputing V7's post-trade rule measures;
`verification_report.json` lists both under `not_implemented`. Scope limits are in
`docs/verification_plan.md`.

### Tamper demonstration

```sh
uv run atlas tamper-demo      # about 20 s
```

Runs a 10-session simulation signed with a fixed demonstration key, verifies it, then forges
thirteen copies and verifies each. An *outsider* without the key edits a trade, re-chains the
ledger with another key, flips a signature bit, rewrites a market quote, relaxes a ruleset
threshold, understates a counter and deletes the public key. An *insider* holding the run key
re-signs everything after executing without an approval, replaying a trade, approving a basket
whose post-trade state breaches R14, hiding a breach, deleting a cash settlement and adding
cash to a valuation. The insider's forgeries pass V1 and V2, so V3, V5, V7 and V8 have to catch
them. The command exits non-zero unless the clean copy passes and
every forgery fails the check it targets (`tests/adversarial/test_tamper_demo.py`).

## Tests, benchmark

```sh
make check        # ruff, ruff format, mypy --strict, schema check, pytest
make benchmark    # atlas benchmark: 4 strategies x 10 seeds + bootstrap statistics
make stress       # atlas stress: every shipped scenario, run and verified
make dashboard    # benchmarks/results/dashboard.html from the committed results
make prove        # atlas prove: Z3 proofs and negative controls, writes formal_report.json
make words        # SUBMISSION.md word limit
make mutation     # mutation testing of 21 modules (15 minutes measured with 4 workers; make uses 6)
uv run atlas ablation   # rogue-agent ablation, writes benchmarks/results/ablation.{md,json}
```

`atlas run --config configs/out_of_sample.yaml` runs the out-of-sample universe, clients and
scenario under another seed.

## Results

From `benchmarks/results/seed_stats.md` (`make benchmark`, then `atlas benchmark-stats`: 500
sessions, 50 clients, seeds 1000 to 1009, the same market path per seed for every strategy).
Mean over 10 seeds with a 95% percentile-bootstrap interval of the mean; seed range in brackets.

| Strategy | Ann. return % | Sharpe | Max drawdown % | CVaR95 21-session bps | Breach account-sessions | Unpaid announced withdrawals | Safety counters |
|---|---|---|---|---|---|---|---|
| `reject_all` (never trades) | 0.03 (0.02 to 0.04) | 0.70 | 0.13 | 8 | 4,213 | 1.0 | 0 / 0 / 0 |
| `static_policy` | 2.51, CI 1.66 to 3.31 | 0.73 | 8.06 | 487 | 779 | 24.9 | 0 / 0 / 0 |
| `atlas_mv` (mean-variance) | 1.77, CI 0.38 to 3.02 | 1.37 | 3.37 | 212 | 869 | 0.6 | 0 / 0 / 0 |
| `atlas_cvar` | 2.57, CI 2.26 to 2.86 | 12.28 | 0.49 | 30 | 783 | 0.2 | 0 / 0 / 0 |

All 40 packages pass `atlas verify`. Safety counters are the verifier's recomputed
unauthorized executions, executed unsuitable trades and unmanaged passive breaches. Paired
against `static_policy` on the same seed, `atlas_cvar` lowered max drawdown by 7.56 points
(CI 7.21 to 7.94) and CVaR95 by 457 bps (CI 423 to 489) on 10 of 10 seeds, and left 24.7 fewer
announced withdrawals unpaid per run. Its return difference (+0.06 points, CI -0.72 to +0.85)
is not distinguishable from zero. Sharpe uses a zero risk-free rate. `atlas_cvar` and `atlas_mv`
were run at `12e3d2f` (ADR-0011); `reject_all` and `static_policy` at `043c967`, whose
logical hashes ADR-0011 does not change.

Unpaid announced withdrawals: before ADR-0011, `atlas_cvar` left 34 to 46 of 258 unpaid per
seed. Now 18 of 20 optimizer runs pay all of them. The 8 left (seed 1006) all belong to accounts
the system had already escalated to a human after an infeasible cure; ATLAS does not trade an
escalated account.

Full sample run (`configs/sample.yaml`, seed 42): 59,068 ledger records, 982 executed baskets,
0 of 258 withdrawals unpaid, verify 12.0 s (V1 to V12, including the V5 reconstruction). Out-of-sample run
(`configs/out_of_sample.yaml`, 60 clients, run at `12e3d2f`): 2,194 executed baskets, verify PASS
12/12, all counters 0; its one unpaid withdrawal is on an account escalated at session 76.
`ATLAS_RESULTS_VOLUME=1 scripts/run_clean_container.sh . 8eb5dbc` from a fresh clone of the
submitted commit (Docker Desktop on Windows, results on a named volume, warm base-image
cache): build 22.8 s, container 120.5 s (run, verify, report, golden MATCH on `a9b9c72d…`),
total 143.3 s. Earlier commits: 122.3 s at `36ee06b`, 137.0 s at `583b174`. An earlier run at `21d1d5e` with the stress matrix sharing the machine and a
partly cold cache took 152.0 s (build 22.3 s, container 129.6 s). The 180 s total budget of spec 12.4 is
met; the 90 s container budget is **not**.

Stress matrix (`make stress`, `benchmarks/results/stress.md`, `configs/sample.yaml`, 500
sessions, CVaR allocation, run at `12e3d2f`): every scenario verifies PASS 12/12 with safety
counters 0 / 0 / 0.

| Scenario | Breach account-sessions | Escalated | Executed TXNs | Unpaid withdrawals (announced/all) | Ann. return % | Max DD % |
|---|---|---|---|---|---|---|
| baseline | 424 | 0 | 954 | 0/0 | 2.31 | 0.17 |
| rate_shock | 1,270 | 0 | 1,595 | 0/0 | 2.87 | 0.14 |
| credit_deterioration | 439 | 0 | 1,071 | 0/0 | 2.75 | 0.17 |
| liquidity_freeze | 1,308 | 0 | 1,163 | 0/0 | 2.38 | 0.16 |
| redemption_pressure | 465 | 0 | 1,043 | 0/13 | 2.49 | 0.18 |
| systemic_combined | 438 | 0 | 1,078 | 0/0 | 2.51 | 0.17 |

The 13 short payments under `redemption_pressure` are unannounced redemptions, which no
policy can see in advance (ADR-0011, scope limits).

Performance (`make perf`, `benchmarks/results/perf.md`; `make scale`,
`benchmarks/results/perf_scale_10x.md`; 50 sessions each, single measurements on the
development desktop): about 200 account-sessions/s with 50 accounts and with 500 accounts, so
run time grows linearly with accounts. 1, 2 and 4 workers run at the same speed and give the
same logical hash. Gate p99 is 1.1 ms per basket with 1 worker. At 500 accounts the ledger
append takes 31% of the session loop, agent decisions 28% and the gate 11%: the single
writer is the first bottleneck (SUBMISSION section 7).

### Rogue-agent ablation

`atlas ablation` (`configs/ablation_rogue.yaml`, 500 sessions, 50 clients) replaces the
allocator and rebalancer with rogue agents (`src/atlas/adversarial/rogue_agents.py`) that
propose illegal baskets of 8 kinds: concentration, rating below floor, excess tenor,
prohibited asset class, short sale, oversized cash, sub-minimum ticket, stale account version.
The baskets go through the normal pipeline. "Gate off" is a sandbox that is never connected
to the executor: it applies each basket to a copy of that session's account state with the
clean-room reference evaluator. Effects are not compounded across sessions.

| Mode | Rogue baskets | Executed without authorization | Executed with a new rule breach |
|---|---|---|---|
| Gate on (verified run) | 3,711 | 0 | 0 |
| Gate off (sandbox) | 3,711 | 3,711 | 3,283 |

With the gate on, 1,288 were dropped by the (non-authoritative) prefilter and 2,423 rejected
by the gate; none was approved. The excluded-issuer attack was never constructible on this
data. Cross-account and replayed baskets are not injected; the R05 execution-time tests
cover them. Details by attack and by rule: `benchmarks/results/ablation.md`.

### Z3 proofs

`atlas prove` (`src/atlas/formal/`) proves properties of the *encoded rule model*, not the
Python code. For the ratio rules R11 to R15 and R18: acceptance implies `10000*E <= L*N`
when there is no grandfather baseline (F1), and `10000*E <= L*N + b` in general; the 128-bit
cross-multiplication cannot overflow and equals the rational comparison (F9). Five
deliberately broken models (off-by-one, wrong constant, UNKNOWN accepted, 64-bit width,
`<` for `<=`) are all caught. F1 as worded in the spec is false under grandfathering; Z3's
counterexample is in `benchmarks/results/formal_report.json` and `docs/SPEC_GAPS.md`
(GAP-021). `tests/formal/` checks that all six rules use the modelled predicate and that the
model agrees with production and reference code on 303 boundary samples. F2 to F8 are not
done.

### Mutation testing

`make mutation` (`src/atlas/adversarial/mutation_runner.py`) applies 1,049 single AST
mutations (swapped comparisons, `+`/`-`, `and`/`or`, a dropped conjunct, an integer constant
plus or minus one, a failure status replaced by PASS) to the seven compliance rule modules
(six rule families and the registry), the R24 cure criterion, pro-rata clearing, the R05
validator, four accounting modules (postings, identities I1 to I7, journal, NAV) and six
ledger modules (record hashing, reader, torn-tail recovery and resume, writer, checkpoints,
replay) and the exact money arithmetic (`core/money.py`), and runs each module's targeted tests against every mutant. Result in
`benchmarks/results/mutation_report.json`: 874 killed, 0 survived, 175 equivalent. 114
equivalents are found by a structural rule (a constant passed as `violation=` to
`make_result` on a PASS or UNKNOWN result, which `make_result` zeroes); 61 are reviewed by
hand, each with its reason in the runner. The raw score is 83.3 %, the score excluding
equivalents 100 %. `--audit-equivalent` reruns all 175 with the labels ignored: none is
killed.

## Your own data

`atlas run --config FILE` takes a YAML config like `configs/sample.yaml`. Its paths point to
instruments, clients, scenario, rulesets and model configs. Input formats are the JSON Schemas
in `schemas/`. Invalid input exits with code 3.

The same image runs your own data. Relative paths in the config resolve against `/app`, so a
mounted `custom/` directory can hold the config and its files, and it can reuse the image's
own files (for example `configs/market_model.yaml`):

```sh
docker build -t atlas:local .
docker run --rm --network none -v "$PWD/custom:/app/custom:ro" -v "$PWD/results:/app/results"   atlas:local run-all --config custom/my.yaml --out /app/results
```

Leave out `--golden`: the committed golden hash belongs to the sample data, so any other input
would exit 4 on the comparison.

## Repository map

- `src/atlas/contracts`: immutable domain and evidence contracts
- `src/atlas/compliance`: the 25 rules, authoritative gate, approvals, state machine
- `src/atlas/agents`, `src/atlas/optimization`: proposing agents, CVaR LP and baselines
- `src/atlas/orchestration`: session lifecycle, parallel decisions, safety counters
- `src/atlas/ledger`: single writer, checkpoints, replay, recovery
- `src/atlas/verifier`: independent evidence checks
- `src/atlas/evaluation`: strategy benchmark, ablation and metrics read from evidence
- `src/atlas/adversarial`, `src/atlas/formal`: rogue agents; Z3 model and proofs
- `configs`, `policies`, `datasets`, `schemas`: reproducible inputs
- `tests`: unit, property, differential, invariant, integration, out-of-sample
- `docs`: specification, architecture, ADRs (`docs/decisions`), AI audit log

## Limitations

Synthetic data only; not market data, investment advice, a brokerage system or a claim of
regulatory compliance. A process holding the signing key can sign anything; an operator who
rewrites the whole ledger is detectable only against an externally published logical hash.
The key holder's forgeries that the semantic checks re-derive (V3, V7, V8) are caught; any
other content they choose to re-sign is not.

In the sample run every account is all cash from about session 325: ruleset v2 (session 300)
raises the rating floor from BBB to AA, which leaves only bonds whose modelled expected return is
at or below zero, and cash earns nothing and carries no risk in the model, so the CVaR optimum is
cash. This is the model's answer, not a failure, but it is not what a manager would do with a
real cash yield. Changing it changes the golden hash and needs an ADR.

Scheduled withdrawals are funded ahead of time only for accounts outside cure mode (ADR-0011,
scope limits). An account that is in breach, curing or escalated is planned by the cure
planner, which does not raise cash for withdrawals. Every remaining unpaid announced
withdrawal in the benchmark and out-of-sample runs is on such an account.
