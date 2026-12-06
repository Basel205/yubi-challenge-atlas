# ATLAS improvement plan (Sunday 6 December 2026, written 08:15 IST)

**Deadline:** 17:00 IST today. A commit made after that time disqualifies the entry.
**Code freeze:** 15:30 IST, as set in `docs/HANDOFF.md`.
This plan is ordered by risk to the submission first and by feature value second. Every item has
a time box and says whether it changes the golden hash.

## Progress (updated 09:05 IST)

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
