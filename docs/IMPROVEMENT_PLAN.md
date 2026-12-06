# ATLAS improvement plan (Sunday 6 December 2026, written 08:15 IST)

> Superseded working note, kept for the record. The final state is in `README.md`,
> `SUBMISSION.md` and `WORKSTREAM_STATUS.md`.

**Deadline:** 17:00 IST today. A commit made after that time disqualifies the entry.
**Code freeze:** 15:30 IST, as set in `docs/HANDOFF.md`.
This plan is ordered by risk to the submission first and by feature value second. Every item has
a time box and says whether it changes the golden hash.

## Plan v2 (10:15 IST): status, new findings and every remaining improvement

This section supersedes the progress notes and tiers below; those stay as history.
Time left to the 15:30 freeze: about 5 h 15 min.

### Status

| Item | State |
|---|---|
| Tier 0 (0.1 to 0.5): F1 Linux mount fix, staging, CI `make run` job | **Done**, commit `043c967`, CI green on both jobs. `make run` took 158 s on `ubuntu-latest` (4 vCPU, cold build). |
| 1.1 cash yield | **Declined** by you. Stays a documented limitation. |
| 3.1 stress matrix (`atlas stress`, `make stress`) | **Done**, not committed. 6 of 6 scenarios × 500 sessions: verify 12/12, safety counters 0/0/0. `benchmarks/results/stress.md`. Tests in `tests/stress/` (compressed 40-session runs, about 100 s). |
| 3.2 statistical benchmark | Code **done** (`atlas benchmark-stats`, Sharpe, Sortino, paired bootstrap CI, win counts, 8 tests). 10-seed runs **in progress**, ETA about 10:25. |
| 3.3 performance benchmark (`atlas perf`) | Code and smoke tests **done**. Runs wait for the benchmark to end (CPU contention would skew them). |
| 3.4 10x scale | Dataset (`datasets/evaluation/scale`, 500 clients; the 50 sample clients unchanged) and `configs/scale_10x.yaml` **done**. Run pending. |
| Tier 2 speed-ups | **Deferred** (see "Won't do"). |
| Uncommitted work | Not yet through `make check` or the full suite. |

### New findings (10:15)

**F10. Scheduled withdrawals are almost entirely unpaid (high; read-only analysis).**
- In `atlas_cvar` seed 1000 there are 42 shortfalls in 10 accounts (C006 to C010, C026 to C030).
  They fall on the 21-session schedule in `clients.json`, which is known from session 0.
- Median unpaid share is 99.8 %. Example: C010 at session 63 asked for ₹49,350 and got ₹63.73.
- `static_policy` has 25, the stress baseline 32 and `reject_all` 1.
- Cause: `session.py` pays `min(cash, request)` and drops the rest; nothing pays it later.
  `optimization/constraints.py` (about line 236) turns the coming obligations into a minimum
  weight in *liquid securities*, not in settled cash. Sale proceeds settle after the withdrawal
  step, so the cash is not there on the day.
- A finance judge will read this as "the client asked for money and did not get it".

**F11. Sharpe will look implausibly high.**
- `atlas_cvar` volatility is 0.17 to 0.19 % a year with a 2.5 to 3 % return. That gives a Sharpe
  in the low teens or above at a zero risk-free rate (to be measured).
- Reasons: smooth accrual, and zero-yield cash for about 35 % of the horizon.
- Present Sharpe and Sortino only as comparisons inside the model; never headline the absolute
  number.

**F12. No breach-cure statistics.**
- Under stress, breach account-sessions rise to 1,264 (`rate_shock`) and 1,303
  (`liquidity_freeze`), against about 430 in the baseline.
- Nothing shows how fast breaches are cured, or that each cure happens inside its R25 window.
- Those figures are the strongest answer to "zero compliance breaches".

**F13. `static_policy` runs take 9 to 12 min; `atlas_cvar` runs take about 2 min.**
- `make benchmark` at 10 seeds is about 2.5 h serial. The README must say so, or a judge will
  think it hung.
- The cause is not yet known.

**F14. `--cpus 2` is untimed.**
- That is now the real delivery risk; 4 vCPU is measured.
- `os.cpu_count()` ignores a Docker CPU quota, so automatic worker sizing must read
  `/sys/fs/cgroup/cpu.max`.

**F15. GitHub `main` is still `daeec8c`.**
- Anyone opening the repository sees code from before the verifier, golden hash and benchmark.

**F16. Small items.**
- The stress header says `sessions: configured` instead of 500.
- V5's stale-quote path is never reached, even under `liquidity_freeze` (0 of 35,611
  valuations). That confirms re-pricing it is out of scope.

### Corrections to the external suggestions (Antigravity)

- **"Cold builds and 2 to 4 vCPU are untimed":** half wrong. CI measured 158 s cold on 4 vCPU.
  2 vCPU is untimed (F14).
- **"Tier 2 pulls the container under 90 s":** not credible. The estimates add up to about 38 %
  of a roughly 120 s run at best. Items 2.1 and 2.4 touch crash recovery and the final replay
  check.
- **"`origin/main` is at `daeec8c`":** correct (F15).
- **"Sharpe and risk-adjusted returns":** being added, with the framing caveat in F11.
- **Shortfall and breach questions:** correct, and now root-caused (F10), with a measurement
  planned (F12).

### Remaining work, in order

"Hash" says whether the golden hash changes. Phases B to E keep the CPU to one heavy job at a time
(RAM: 15.6 GB, 2 to 3 GB free while runs are going).

**Decision needed now: D1. Fund scheduled withdrawals (ADR-0011). Hash: changes.**
- Fix: treat scheduled withdrawals due within the settlement lag plus one session as a
  settled-cash floor in the allocator, and sell ahead so the proceeds settle in time.
- Expected effect: shortfalls go to about 0 for every trading strategy.
- Cost:
  - about 1 h of code and tests;
  - then rerun the golden hash, the 10-seed benchmark, stress, ablation, out-of-sample, tamper
    demo and every number in the docs.
  - If the fix lives only in the CVaR allocator's constraints, the `reject_all` and
    `static_policy` packages keep their hashes, and the reruns are about 20 min of benchmark plus
    15 min of stress. Prove that scope by hashing a 20-session `static_policy` run before and
    after.
- Bail-out: if it is not green by 13:00, revert and document F10 as a limitation.
- **Recommendation: yes.**
- If yes, run phase B's evidence runs after the fix, not before.

| # | Phase | Item | Hash | Time |
|---|---|---|---|---|
| A1 | Now (light CPU) | Stress header: write the real session count. | none | 5 min |
| A2 | Now | Breach-cure metric from the ledger: time to cure per breach (median, p95, max), share cured inside the R25 window, active against passive. Add it to `stress.md` and the benchmark, with tests. | none | 45 min |
| A3 | Now | `docs/DEFENSE.md`: about 15 likely questions with exact answers. Cover integer paise, why a CVaR LP, TOCTOU and R05, ADR-0010, what the verifier cannot catch, the all-cash book, F10, Sharpe framing and the 10x remedy. | none | 30 min |
| A4 | Now | Mermaid architecture diagram for the README. | none | 20 min |
| B1 | After 10:25 | `atlas benchmark-stats` → `seed_stats.md`, plus the 10-seed `quick_benchmark.md`. | none | 5 min |
| B2 | After 10:25 | `make check` and the full suite, including the slow stress tests, on the new code. Then commit checkpoint 1 (needs your OK). | none | 15 min |
| B3 | After 10:25 | Docker timing: `--no-cache --pull` build, then runs with `--cpus 2` and `--cpus 4`. **If 2 CPUs goes over 180 s, C5 jumps to the front.** | none | 20 min |
| B4 | After 10:25 | `atlas perf` at 1, 2, 4 and 8 workers, 50 sessions → `perf.md`. | none | 10 min |
| B5 | After 10:25 | 10x run: 500 accounts × 50 sessions → `perf_scale_10x.md`. This replaces the asserted bottleneck in SUBMISSION section 7. | none | 15 min |
| B6 | Background | Add `atlas_mv` (mean-variance) to the 10 seeds: CVaR against MV is the question a quant judge asks. | none | 25 min of runs |
| B7 | Background, optional | Stress matrix for `static_policy`, so every shock has a baseline beside ATLAS. | none | 60 min of runs |
| C1 | 11:30 to 14:00 | Live constraint-change drill (`make drill`): tighten one ruleset limit, run 20 sessions, verify, show the new rejections. Rehearse it. | none | 30 min |
| C2 | 11:30 to 14:00 | Crash-and-resume test at each of the 12 session steps, asserting an identical logical hash. | none | 1 h |
| C3 | 11:30 to 14:00 | V7 recomputes post-trade rule measures from V5's rebuilt state, with a tamper test. | none | 1.5 h |
| C4 | 11:30 to 14:00 | V8 re-runs sweeps from rebuilt state, with a tamper test. | none | 1 h |
| C5 | 11:30 to 14:00 | Worker count from the cgroup CPU quota (capped). Only if B3 or B4 shows a gain or a risk. | none | 30 min |
| C6 | 11:30 to 14:00 | Coverage: `execution` to 90 % or more; delete or test `settlement.py` and `idempotency.py`; add `--cov-fail-under` to CI. | none | 45 min |
| C7 | 11:30 to 14:00 | Find why `static_policy` is 5 times slower (F13). One profile; fix only if trivial and hash-neutral. | none | 30 min |
| C8 | 11:30 to 14:00 | `summary.json`: add a time-weighted return beside `aggregate_return_pct`. The summary changes, the ledger does not. | none | 15 min |
| E1 | 14:00 to 15:20 | README: Mermaid diagram, report screenshot, and tables for stress, seed CIs, perf and 10x. State `make benchmark`'s runtime. | none | 40 min |
| E2 | 14:00 to 15:20 | SUBMISSION.md: swap in the new numbers, F10 (fixed or framed), Sharpe framing; stay at 800 words or fewer by replacing text. | none | 30 min |
| E3 | 14:00 to 15:20 | AI audit log: add F10 and any defect found today. Final status in this file. | none | 10 min |
| F | 15:30 to 16:30 | Freeze exactly as below (commit A, commit B with the target hash, merge, tag, push by you, submit by 16:30). | none | 1 h |

**GitHub, now (you do the push):** fast-forward `main` to the CI-green `043c967`, so the public
repository shows the current work. Push `ws/e-hardening` again after each checkpoint commit.

**Drop order if time runs short (first dropped first):** B7, C8, C7, C4, C6, C3, C5, B6, C2.
Never drop B1 to B5, C1, E1, E2 or the freeze. If D1 is approved and slips past 13:00, revert it.

### Won't do, and why

| Item | Why not |
|---|---|
| Cash yield (1.1) | Declined. It would also rerun all 30 benchmark packages and every document. |
| Tier 2.1 (one ledger handle), 2.3 (validator fast paths), 2.4 (no `read_ledger` re-read) | They touch crash recovery, the P1 float guard that mutation testing covers, and the final replay check. The gain is at most about 38 % and would invalidate the measured Docker timings. 2.2 (`typed_payload` cache) only if C finishes early, with golden, pytest and mutation runs. |
| Breach headroom buffer (1.2's other half) | The cure statistics (A2) answer the question without changing the hash. |
| Z3 properties F2 to F8 | Low value per hour compared with the items above. |
| V5 stale-quote re-pricing | No evidence reaches that path (F16). |
| Live LLM parser | Out of scope for an offline, deterministic container. |
| 5,000-account scale | Not enough free RAM on this machine. 10x is measured instead. |
| 30-seed "full" profile | About 7.5 h of runs. |
| `calendar_rebalancer` and `unconstrained_sandbox` in the seed benchmark | The sandbox is covered by the ablation. The calendar rebalancer has no allocation mapping yet. |
| An aggregate HTML dashboard of all benchmark results | The README tables cover it; low value per hour. |

## Progress at 09:05 IST (superseded by Plan v2)

**Done:**
- 0.1: `ws/e-hardening` pushed at `eb6b1cf`. CI passed on it.
- 0.2 to 0.4: F1 fixed. `docker/entrypoint.sh` drops privileges to a user that can write the
  mount. The Makefile creates `results/` and adds `--network none`. The clean-container script
  now uses the same mount as `make run`. A `PermissionError` now gets its own message.
- Five mount cases tested, all giving one hash: root-owned 755, uid 1000 755, `--user 1000`,
  unwritable (exit 3 with the reason) and no mount.
- 0.5: CI job `one-command-run` added. Hypothesis was already derandomized.

**New finding, fixed:**
- On Docker Desktop, `make run` took **397.6 s**. The bind mount made the run itself 3.5 times
  slower: the ledger writer's roughly 65,000 opens all went through it.
- Fix: the image stages the package on the container disk (`ATLAS_STAGE_DIR`) and copies it to
  the mount at the end. `make run` now takes **159.0 s**, with golden MATCH.
- Also fixed: `atlas verify` printed mojibake (`â€”`) in place of its em dash. The wrong bytes
  were in the source.

**Still open in Tier 0:** 0.6, timing a cold build and runs limited to 2 and 4 CPUs.
159 s leaves only 21 s of margin, so Tier 2 is still needed.

## 1. What was checked today

| Check | Result |
|---|---|
| `ruff check .` | Passed |
| `ruff format --check .` | Passed, 243 files |
| `mypy --strict src tests scripts` | Passed, 217 files |
| `gen_schemas.py --check` | Passed |
| `pytest -n 6` | **1,119 passed** in 63 s |
| Coverage (line plus branch) | **84.7 %** overall; see finding F8 |
| SUBMISSION.md word count | 744 of 800 |
| Report (`results/report.html`) | Renders; verified badge, NAV chart and safety counters are correct |
| GitHub repository | Public, default branch `main` |
| `make run` on Linux (simulated) | **Fails within 1 s.** See F1 |

## 2. Findings, most severe first

**F1. `make run` fails on any Linux host (critical, reproduced).**
The Makefile bind-mounts `$(CURDIR)/results` into a container that runs as uid 10001. On Linux,
Docker creates a missing `results/` as root with mode 755. An existing one is owned by the host
user, also with mode 755. In both cases uid 10001 cannot write to it. I reproduced this with a
root-owned volume and got: `input error: [Errno 13] Permission denied:
'/app/results/public_key.pem'`, exit 3. Docker Desktop on Windows ignores these permissions, so
the bug never showed up here. `scripts/run_clean_container.sh` hides it because it runs
`chmod 0777` or uses a named volume. The brief says a container that fails to start fails the
entry outright.

**F2. The GitHub repository does not contain the work.**
Remote `main` is still at `daeec8c`, and `ws/e-hardening` has never been pushed. Its 35 commits
(M1 to X5, the verifier, the golden hash, the benchmark and SUBMISSION.md) exist only on this
laptop. CI has never run on them on Linux.

**F3. The 3-minute margin is thin and was measured under easy conditions.**
The best measurement is 160.9 s total: a warm base-image cache, 20 CPUs and a named volume.
`make run` uses a bind mount instead, and bind mounts on Docker Desktop write much more slowly.
An earlier bind-mount run took 5 m 45 s, under load. A cold build has not been measured: it pulls
the base image and about 150 MB of wheels (scipy, z3, numpy, highspy). Neither has a 2- or 4-CPU
machine. `workers: 4` is hard-coded in `configs/sample.yaml`. The spec's own 90 s container
budget is not met: 136 s.

**F4. The stress scenarios have never been run.**
`rate_shock`, `liquidity_freeze`, `redemption_pressure` and `credit_deterioration` exist in
`datasets/synthetic/scenarios/`. No config, test or benchmark runs them through run and verify.
The brief says entries will be run against "stress workloads".

**F5. Quantitative depth (20 % of the grade) is weaker than the engineering.**
- There are 3 seeds and no confidence interval; the README says so itself.
- There is no Sharpe or Sortino ratio.
- There are no latency percentiles, throughput figures or worker-scaling curve, although
  SUBMISSION section 6 asks for exactly these. `tests/performance/` is empty.
- The section 7 claim about the bottleneck at 10x scale is asserted, not measured.

**F6. The portfolio outcome looks weak to a fixed-income reviewer.**
- The book is all cash from about session 325 (35 % of the horizon), because cash earns 0 in
  the model.
- `atlas_cvar` returns only 2.5 to 3.0 % a year.
- It has more withdrawal shortfalls than `static_policy`: 37 to 43 against 25.
- It has more breach account-sessions than `static_policy`: +24 to +263.
- None of this is explained in the submission. The problem statement asks for "zero compliance
  breaches", so 401 passive breach account-sessions need a sharp one-line framing, and the
  higher count needs a root cause.

**F7. Gaps in coverage and dead code.**
- `execution` is at 84.3 %, below the spec's 90 % target.
- `execution/settlement.py` is at 25 % and `execution/idempotency.py` at 39.5 %. They are
  possibly dead code.
- `cli/app.py` is at 41 % and `optimization/baselines.py` at 14 %.
- Code that runs in spawn workers is not measured at all.

**F8. Known gaps in verifier depth** (already stated honestly in the README):
- V7 does not recompute post-trade rule measures.
- V8 does not re-run sweeps.
- V5 takes the markdown for stale or missing quotes from the records.
- A crash at each session step followed by `--resume` is untested.
- Z3 properties F2 to F8 are not done.

**F9. Smaller items.**
- `summary.json` `aggregate_return_pct` (27.17 %) counts deposits as growth. The report shows the
  correct figure (₹3.38 Cr gain after flows), but the JSON label is misleading.
- An `OSError` such as the F1 permission error is reported as "input error", exit 3.
- The Makefile's `docker run` has no `--network none`, although the README claims no network.
- The README has no architecture diagram and no screenshot of the report.
- SUBMISSION.md still says "Target Commit Hash: pending submission freeze".

## 3. Plan

The "Hash" column says whether the item changes `benchmarks/golden/sample_logical_hash.txt`.
Any item marked "changes" must land **before** the Tier 3 evidence runs, or those runs are
wasted.

### Tier 0. Protect the submission (08:30 to 09:30)

| # | Item | Hash | Time |
|---|---|---|---|
| 0.1 | Push `ws/e-hardening` to GitHub now, as a fallback SHA and to get the first Linux CI result. (Needs your OK.) | none | 5 min |
| 0.2 | Fix F1. In the Makefile: `mkdir -p results`, then `docker run --rm --network none --user "$$(id -u):$$(id -g)" ...`. Check that nothing writes outside `/app/results` under an arbitrary uid with `HOME=/`. Report `PermissionError` as its own clear message. | none | 30 min |
| 0.3 | Test F1 three ways: a root-owned directory, a uid-1000 directory with mode 755, and `make run` on this Windows host. | none | 15 min |
| 0.4 | Make `run_clean_container.sh` use the same mount as `make run` (no `chmod 0777`), so it cannot hide F1 again. | none | 10 min |
| 0.5 | Add a CI job on `ubuntu-latest` that runs exactly `make run` and asserts golden MATCH and the wall time. This proves Linux works and gives a timing on a 4-vCPU machine. Derandomize Hypothesis in CI so the badge cannot flake. | none | 20 min |
| 0.6 | Measure under evaluator-like conditions: `docker build --no-cache --pull`, then `docker run --cpus 2` and `--cpus 4`. **If either total exceeds 180 s, Tier 2 moves ahead of everything else.** | none | 20 min |

### Tier 1. One modelling decision, made by 09:30

| # | Item | Hash | Time |
|---|---|---|---|
| 1.1 | **Cash yield (ADR-0011).** Cash accrues the short end of the simulated yield curve, or matured T-bills roll into new issues. This removes the all-cash book, lifts returns to a realistic level and makes the CVaR optimum meaningful after the v2 ruleset. **Cost:** every number changes, so the golden hash, the 37-minute benchmark, the ablation, the out-of-sample run, the tamper demo and all README and SUBMISSION figures must be regenerated. **If no:** keep it as a documented limitation and add one line of defence to SUBMISSION. | changes | 1.5 h plus reruns |
| 1.2 | Root-cause why `atlas_cvar` has more breach account-sessions and withdrawal shortfalls than `static_policy`. Likely causes: more corporate-bond exposure that gets downgraded, and too thin a liquidity buffer. If the fix is a headroom buffer (aim at about 90 % of each limit) or a cash floor sized to scheduled withdrawals, it changes the hash, so fold it into the same ADR as 1.1. If there is no fix, write a one-line explanation. | changes, if fixed | 1 h |

### Tier 2. Performance that keeps the hash (09:30 to 11:30)

Rule: after each change, the golden hash must still MATCH and the full pytest suite must pass.
Targets come from a cProfile of 100 sessions on 1 worker (52.6 s in total):

| # | Hotspot | Fix | Est. saving |
|---|---|---|---|
| 2.1 | 12,981 `open()` calls (2.1 s) plus 12,661 flushes | Keep one ledger file handle open for the run; fsync per batch as now | about 5 % on the host; much more on bind mounts |
| 2.2 | `_validate_payload` (8.5 s) plus `typed_payload` (5.5 s) parse the same payload twice | Cache the typed payload on the record; skip re-validation of records the run itself built | about 15 % |
| 2.3 | `validate_no_floats_or_unsafe_types` (5.3 M calls), `_parse_bigint` (5.3 M), `_validate_non_empty_str` (5.0 M) | Type-dispatch fast paths; skip the recursive scan for objects built by the run from validated parts | about 10 % |
| 2.4 | `read_ledger` 4.7 s inside the run | Find which caller re-reads the ledger in the run path and pass the in-memory records instead | about 8 % |
| 2.5 | `workers: 4` hard-coded | `min(os.cpu_count(), N)`; the worker count is already proved not to change the hash | scales with CPUs |

Target: container under 90 s (the spec budget), and a total under 120 s cold on 4 CPUs.

### Tier 3. Evidence runs (11:00 to 14:00, in the background)

Run these from a frozen `git worktree` of the post-Tier 2 commit. Spawn workers pick up edits
to `src/` mid-run.

| # | Item | Hash | Time |
|---|---|---|---|
| 3.1 | **Stress matrix** (`atlas stress`, `make stress`): each of the 6 scenarios × 500 sessions → verify PASS, safety counters 0/0/0, breach and cure stats. Writes `benchmarks/results/stress.{json,md}`. Add a pytest that runs each scenario for 30 sessions. `liquidity_freeze` may reach V5's stale-quote path for the first time on real evidence. | none | 40 min of runs |
| 3.2 | **Statistical benchmark:** 10 seeds of `atlas_cvar` against `static_policy` and `reject_all`. Paired bootstrap 95 % CI for each delta; add Sharpe and Sortino with the cash rate as risk-free (or 0 if 1.1 is declined); per-seed tables kept. Run several runs at once on the 20 cores. | none | about 60 min of runs |
| 3.3 | **Performance benchmark** (`atlas perf`): p50, p95 and p99 latency per session step (gate verdict, LP solve, commit), sessions per second, and a worker-scaling curve for 1, 2, 4 and 8 workers. Writes `benchmarks/results/perf.{json,md}`. Put a smoke test in `tests/performance/`. | none | 45 min |
| 3.4 | **10x scale run:** 500 accounts × 50 sessions, profiled per stage. This replaces the bottleneck claim in SUBMISSION section 7 with a measured breakdown. | none | 30 min |

### Tier 4. Verifier depth and tests (in parallel with Tier 3; none changes the hash)

| # | Item | Time |
|---|---|---|
| 4.1 | V7 recomputes post-trade rule measures from the state V5 rebuilds, using the verifier's own arithmetic, with a tamper test. | 1.5 h |
| 4.2 | V8 re-runs the sweeps from rebuilt state instead of trusting the `SWEEP` records, with a tamper test. | 1 h |
| 4.3 | Crash-and-resume test: kill the run at each of the 12 session steps, run `--resume`, and assert an identical logical hash. This closes a threat-model residual. | 1 h |
| 4.4 | Coverage: bring `execution` to 90 % or more. Delete `settlement.py` and `idempotency.py` if nothing calls them; otherwise test them. Add `--cov-fail-under` to CI, with the threshold at the measured value. | 45 min |

### Tier 5. Presentation and defence (14:00 to 15:15)

| # | Item | Time |
|---|---|---|
| 5.1 | README: a Mermaid architecture diagram (GitHub renders it), a report screenshot (`docs/img/report.png`), and the stress, CI and performance tables. | 30 min |
| 5.2 | SUBMISSION.md: replace text with the new numbers (stress matrix, CI, Sharpe, p99 latency, measured 10x bottleneck). It has only 56 words to spare, so trade old text for new rather than adding. | 30 min |
| 5.3 | `docs/DEFENSE.md`: likely questions with exact answers. Cover why integer paise, why a CVaR LP, TOCTOU and R05, ADR-0010, what the verifier cannot catch, the all-cash book, and the 10x remedy. | 30 min |
| 5.4 | Constraint-change drill (`make drill`): tighten one ruleset limit, run 20 sessions, verify and show the new rejections. Rehearse it for the "adapt live" part of the defence. | 20 min |
| 5.5 | AI audit log: add F1 as a real defect: generated Docker setup, hidden by a test script's `chmod 0777`. | 10 min |
| 5.6 | Rename or supplement `aggregate_return_pct` with a time-weighted return in `summary.json`. This changes the summary, not the ledger. | 15 min |

### Freeze (15:30 to 16:30)

1. Stop all feature work at 15:30.
2. Run `make check`, then `scripts/run_clean_container.sh` on the final commit, then the F1
   Linux check.
3. Commit A is the frozen code. Commit B changes only SUBMISSION.md: it sets "Target Commit
   Hash" to A's SHA and adds the line "code frozen at A; this commit only fills this line".
   Submit B's SHA to the coordinator.
4. Merge into `main`, tag `submission`, and push. This needs your OK. Check that GitHub shows
   the commit and that CI is green.
5. Submit by 16:30. That leaves 30 minutes of buffer before the 17:00 cutoff.

### What to drop if time runs short (drop the first item first)

5.6, 4.4, 3.4, 4.2, 4.1, 3.3, 1.2, 1.1.
Never drop Tier 0, 3.1, 3.2, 5.2 or the freeze.

### Deliberately out of scope

- Z3 properties F2 to F8: low value per hour, compared with stress and statistics.
- The live LLM parser.
- Re-pricing stale-quote markdowns in V5, unless 3.1 shows that path on real evidence.
