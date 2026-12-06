# Problem 5 - Autonomous Portfolio Management System (ATLAS)

Candidate Name: Basel Ali Khan  
Institution & Roll Identifier: VIT, 23BCE1981  
GitHub Repository Link: https://github.com/Basel205/yubi-challenge-atlas  
Target Commit Hash: 0b7f52f2eb5ae52f585496b6e271f32aa7b2e8a1

## 1. Problem Definition

Manage 50 fixed-income-centred client portfolios over 500 simulated sessions so that no trade
executes without authorization, no executed trade is unsuitable, and every passive breach (for
example after a downgrade) is detected and cured or escalated in time, with evidence a third
party can verify.

## 2. Solution Approach with usecase

Each session opens a market snapshot, applies events, values accounts and sweeps compliance.
Agents (allocation, risk, rebalancing, cure planner) only propose baskets. A downgrade makes a
holding fail R08 (minimum rating): the sweep marks the account BREACH_DETECTED, the cure planner proposes a
sell-only basket, liquidity is cleared pro rata, and the gate approves it only if no component
worsens and one strictly improves. Trade-off: safety over return; the gate rejects anything it
cannot prove.

## 3. User Interface Design

`make run` prints the run hash, verifier checks and golden-hash result. `report.html` is an
offline, dependency-free audit page built only from the evidence: book NAV, breaches and
rules over time with a session-replay slider, all 50 clients with drill-down, and the 12
verifier checks. `make dashboard` builds `dashboard.html` from the committed results: stress
matrix, 10-seed forest plots with confidence intervals, paired deltas and the ablation.

## 4. System Architecture & Technical Approach

Money is integer paise, weights basis points, prices `Decimal`. Allocation is a scenario CVaR
linear program (HiGHS) under suitability constraints. The gate evaluates 25 rules and signs an
Ed25519 approval bound to account version, snapshot, ruleset and a nonce. One executor
re-checks the approval, applies trades on an overlay, appends to a SHA-256 hash-chained ledger,
fsyncs, then applies state. Signed checkpoints every 25 sessions. The logical hash excludes key
material, so runs are byte-reproducible across worker counts and machines. An independent
verifier, importing no run code, re-derives the safety counters.

## 5. Invariants, Concurrency & Edge Conditions

Decisions run in parallel per account; gating and execution are single-threaded in sorted
order, so `--workers 1` and `--workers 4` give identical ledgers (tested). Tests cover exact
arithmetic, accounting identities, gate versus reference implementation, the ten execution-time
approval checks (R05, including reuse and staleness), crash recovery, replay and liquidity
fairness. Tamper
tests alter, drop and swap records, forge signatures and re-sign an unsuitable approval as an
insider; each fails the intended verifier check. Z3 (`atlas prove`) proves on the encoded
ratio-rule model that acceptance implies `10000*E <= L*N + b` (b: grandfather baseline) and
that the 128-bit cross-multiplication is exact; five deliberately broken models are caught.
The spec's F1 without `b` is false under grandfathering (Z3 counterexample, logged as a spec
gap). The verifier also recomputes every liquidity clearing, snapshot and ruleset hash, approval
binding, look-ahead and transaction postings (V4, V6 scoped, V9 to V11), and rebuilds every
account from the opening state (V5): every state hash matches, positions on fresh quotes are
re-priced, and identities I1 to I7 hold at each close. Mutation testing: 1,049 mutants over 21
modules, 0 survivors (175 labelled equivalent, raw score 83.3%). Not done: Z3 F2 to F8.

## 6. Empirical Benchmarks & Performance Metrics

From `benchmarks/results/seed_stats.md` (500 sessions, 50 clients, seeds 1000 to 1009, same
market path per seed; 95% bootstrap intervals of the mean). All 40 runs verify PASS with 0
unauthorized, 0 unsuitable, 0 unmanaged. `atlas_cvar` versus `static_policy`: return 2.57%
versus 2.51% (difference not significant), max drawdown 0.49% versus 8.06%, CVaR95 30 versus
487 bps, Sharpe 12.3 versus 0.7; drawdown and CVaR lower on 10 of 10 seeds. Unpaid announced
withdrawals: 0.2 versus 24.9 per run (34 to 46 before ADR-0011). Stress matrix
(`stress.md`, 6 scenarios, 500 sessions): all verify PASS 12/12, counters 0/0/0, 0 unpaid
announced withdrawals (13 unannounced redemptions short). Rogue-agent ablation: 3,711 illegal baskets, 0
executed with the gate, 3,283 would have breached without it. Out-of-sample (60 unseen clients, other seed): 2,194 trades, verify PASS, counters 0.
Docker (clean clone of `21d1d5e`, Windows host, other runs in parallel): build 22 s, run
130 s, total 152 s within 180 s, golden hash MATCH; verify 12.0 s.

## 7. Trade-Off Analysis & Scalability Limits

The single writer, central liquidity clearing and per-record canonical hashing make every trade
auditable but cap throughput; at 10x accounts they are the bottleneck. The remedy is sharding
accounts into independent ledgers with a shared, ordered liquidity boundary.

## 8. AI Assistance Audit Log

Claude Opus 5.5 and other AI code generators were used; `docs/AI_AUDIT_LOG.md` records real
defects. Example: generated code passed the HiGHS model through an overload that raised
`TypeError` on every call; a broad `except` silently routed every LP to the scipy fallback.
Fixed by passing a `HighsLp` object; a regression test now requires the HiGHS path to solve.
