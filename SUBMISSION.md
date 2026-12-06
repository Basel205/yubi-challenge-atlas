Submission Header: Problem 5 - Autonomous Portfolio Management System (ATLAS)  
Candidate Name: Basel Ali Khan  
Institution & Roll Identifier: VIT | 23BCE1981  
GitHub Repository Link: https://github.com/Basel205/yubi-challenge-atlas  
Target Commit Hash: 8eb5dbc1864ad82187478701fdc7190cd9e499e5

## 1. Problem Definition

Manage 50 fixed-income-centred client portfolios over 500 simulated sessions so that no trade
executes without authorization, no executed trade is unsuitable, and every passive breach is
detected and cured or escalated in time, with evidence a third party can verify.

## 2. Solution Approach with usecase

1. The operator runs `make run` on client, instrument, scenario and ruleset files.
2. Each session opens a market snapshot, applies client events, values every account and
   sweeps the rules.
3. Agents (allocation, risk, rebalancing, cure planner) only propose baskets.
4. The gate signs an approval only if every rule passes or, for an account in breach, if no
   component worsens and one strictly improves. Example: a downgrade breaking R08 gets a
   sell-only cure basket.
5. Liquidity is cleared pro rata; one executor applies approved trades to the ledger.
6. `atlas verify` re-derives the safety counters; `report.html` shows the outcome.

Trade-offs: safety over return (the gate rejects anything it cannot prove); determinism over
parallel throughput (one writer).

## 3. User Interface Design

`report.html` is an offline audit page: NAV, breaches and rules over
time with a session replay, per-client drill-down and the verifier checks. `dashboard.html`
charts the committed results.

## 4. System Architecture & Technical Approach

Allocation is a Rockafellar-Uryasev CVaR linear program (HiGHS) per account over S = 300
scenarios: maximise `μᵀw − λ(ζ + Σₛuₛ/((1−α)S)) − Σⱼcⱼ|wⱼ−w⁰ⱼ| − η·w_illiquid` with
`uₛ ≥ −rₛᵀw − ζ`, `uₛ ≥ 0`, `Σw + w_cash = 1`, `α = 0.95`, λ by risk tier, plus instrument,
issuer, sector, duration and liquidity-floor constraints. Money is integer paise, weights
basis points, prices `Decimal`. The gate signs an Ed25519 approval bound to account version,
snapshot, ruleset and a nonce. One executor re-checks it, appends to a SHA-256 hash-chained
ledger, fsyncs, then applies state.

## 5. Invariants, Concurrency & Edge Conditions

Decisions run in parallel per account; gating and execution are single-threaded in sorted
order, so `--workers 1` and `--workers 4` give identical ledgers (tested). The sample run has
405 passive-breach account-sessions; V8 confirms each was cured or escalated within the R25
window. Tests cover exact arithmetic, accounting identities, approval
replay, crash recovery and liquidity fairness. Tamper
tests alter, drop and swap records and forge or insider-re-sign approvals; each fails the
intended check. Z3 proves the ratio-rule acceptance
bound (`atlas prove`). The verifier, importing no run code, also rebuilds every account from the
opening state (V5). Mutation testing: 1,049 mutants, 0 survivors (175 equivalent).

## 6. Empirical Benchmarks & Performance Metrics

`seed_stats.md` (500 sessions, 50 clients, 10 seeds, 95% bootstrap intervals): all 40 runs
verify PASS with 0 unauthorized, 0 unsuitable, 0 unmanaged. `atlas_cvar` versus
`static_policy`: return 2.57% versus 2.51% (not significant), max drawdown 0.49% versus 8.06%,
CVaR95 30 versus 487 bps, both lower on 10 of 10 seeds. Stress matrix (6 scenarios): all PASS 12/12, counters 0/0/0. Rogue-agent
ablation: 3,711 illegal baskets, 0 executed, 3,283 would have breached without the gate.
Out-of-sample (60 unseen clients): 2,194 trades, PASS, counters 0. Gate p99 1.1 ms
(`perf.md`). Clean-clone Docker run: 143 s, golden hash MATCH.

Environment: Intel i7-13650HX (14 cores, 20 threads), 15.6 GB RAM, Windows 11 build 26300,
Python 3.12.3; Docker 29.7.2 (Linux VM, 20 CPUs, 11.7 GB); synthetic data only.

## 7. Trade-Off Analysis & Scalability Limits

The single writer, central liquidity clearing and per-record canonical hashing make every
trade auditable but cap throughput. Measured (`perf*.md`): about 200
account-sessions/s at 50 and at 500 accounts, so time grows linearly, and 1, 2 or 4 workers
give the same speed. At 10x accounts the ledger append takes 31% of the loop, decisions 28%,
the gate 11%. Remedy: shard accounts into independent ledgers behind an ordered liquidity
boundary, batch appends per session, and pool decision workers. Model
limit: cash yields zero, so after ruleset v2 the CVaR optimum is all cash.

## 8. AI Assistance Audit Log

I designed the architecture (11 ADRs, contracts, compliance gate, ledger) and used Claude,
Gemini, and ChatGPT to draft boilerplate, schemas, and tests (`docs/AI_AUDIT_LOG.md`).

Flawed assumption caught: the drafted optimizer counted *liquid securities* toward upcoming
withdrawals and spent settled cash on buys. Since withdrawals pay only from settled cash on the
due session, 34 to 46 of 258 scheduled withdrawals per seed went unpaid while all 12 compliance
checks passed. I spotted the shortfalls in the benchmark metrics and iterated with the models
to trace the settlement-lag gap, add a 3-session cash reserve plus fast-settling gated sells
(ADR-0011), and cut unpaid withdrawals to 0.2/run across 10 seeds.
