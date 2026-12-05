# Problem 5 - Autonomous Portfolio Management System (ATLAS)

Candidate Name: Basel Ali Khan  
Institution & Roll Identifier: VIT, 23BCE1981  
GitHub Repository Link: https://github.com/Basel205/yubi-challenge-atlas  
Target Commit Hash: pending submission freeze

## 1. Problem Definition

ATLAS simulates continuous management of fixed-income-centred client portfolios
while enforcing suitability, liquidity, accounting, approval, and tamper-evidence
invariants. Agents cannot execute trades directly.

## 2. Solution Approach with usecase

Each business session updates market data and client events, values accounts,
sweeps compliance, proposes trades, clears shared liquidity, gates baskets,
executes approved trades, and appends ledger evidence. A downgrade can create a
passive breach; the cure planner proposes sell-only cures where required.

## 3. User Interface Design

The Typer CLI runs, verifies, and reports evidence packages. `report.html` is a
self-contained local audit summary.

## 4. System Architecture & Technical Approach

Contracts use integer paise and basis points with `Decimal` prices. The gate
evaluates deterministic rules and signs account-, ruleset-, snapshot-, and
nonce-bound approvals. A single writer commits the hash chain. Allocation uses
scenario optimisation with deterministic fallback baselines; agents communicate
through an in-process permissioned bus.

## 5. Invariants, Concurrency & Edge Conditions

Tests cover core exact arithmetic, accounting identities, gate/reference
differential checks, TOCTOU checks, data-quality behaviour, replay, recovery,
and shared-liquidity clearing. Worker-count determinism and message permission
checks are covered for the WS-D sample integration path.

## 6. Empirical Benchmarks & Performance Metrics

Final benchmark figures are intentionally not claimed until committed benchmark
commands have produced results under the final pinned container.

## 7. Trade-Off Analysis & Scalability Limits

The single writer and centralized liquidity coordinator make the safety model
auditable but limit horizontal throughput. Account decision calculation can run
in parallel; future scaling would shard independent account partitions while
retaining an ordered settlement and liquidity boundary.

## 8. AI Assistance Audit Log

`docs/AI_AUDIT_LOG.md` records real design and implementation defects, including
the WS-D interface-drift and worker-determinism investigation. Final candidate
identifiers, repository URL, commit hash, and measured benchmark figures require
candidate approval before submission.
