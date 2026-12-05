# ADR-0001: Single-Writer Executor with Ledger-First Commit

- **Date:** 2026-12-05
- **Status:** Accepted — approved by the candidate (Basel Ali Khan)
- **Sections:** 0.2, 8.1, 8.2

## Context
Concurrent or direct mutation of account state by agents or execution workers risks TOCTOU races, partial-basket mutations, and divergence between in-memory portfolios and the audit log.

## Decision
Live account state mutates exclusively through `ledger/projection.apply_record(state, record)` (shared with `domain/apply.py` and replay). All state-changing steps (`1`, `3`, `4`, `10`) compute balanced records and `state_hash_after` on a copy-on-write overlay, validate invariants, append/flush/fsync to `ledger.jsonl`, and only then apply the committed records to live state in the single-threaded executor.

## Alternatives Considered
1. Direct in-memory mutation followed by async log flushing (rejected: crash or invariant check leaves live state ahead of durable ledger).
2. Multi-writer locking per account across execution workers (rejected: complicates atomic cross-check with shared liquidity and replay determinism).

## Consequences
- **Verifier (`verifier/`):** Replays the ledger deterministically (`V5`) and verifies every `state_hash_after` and `SESSION_CLOSE` hash.
- **Reference / Formal / Tests:** Enables crash-and-resume recovery at every session step and guarantees replay parity.
