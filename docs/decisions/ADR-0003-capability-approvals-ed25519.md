# ADR-0003: Capability Approvals with Ed25519 and Logical Hash Separation

- **Date:** 2026-12-05
- **Status:** Accepted — approved by the candidate (Basel Ali Khan)
- **Sections:** 3.4 (D6), 5.9, 8.3

## Context
An approval token containing only a state hash or unsigned ID can be forged by faulty agents or replayed after account mutations or ruleset changes. Conversely, deriving signing keys from the public `master_seed` would compromise authenticity, while including ephemeral signatures inside the ledger hash chain would break cross-run determinism.

## Decision
`ApprovedBasket` is constructible solely via a module-private sentinel in `compliance/approvals.mint(...)` (enforced by AST/import-graph tests). Each approval binds `account_version`, `ruleset_hash`, `market_snapshot_id`, exact evaluated legs, reservation IDs, deterministic nonce, and session expiry, signed with an ephemeral OS-entropy Ed25519 key (`PREFIX_APPROVAL || canonical_bytes(payload)`). Signatures and checkpoints live in separate files (`signatures.jsonl`, `checkpoints.jsonl`) and are excluded from `logical_ledger_hash`.

## Alternatives Considered
1. Seed-derived deterministic Ed25519 signing keys (rejected: anyone with public config could forge approvals).
2. Embedding signatures inside ledger record hashes (rejected: prevents `logical_ledger_hash` matching across runs with fresh ephemeral keys).

## Consequences
- **Verifier (`verifier/`):** Checks both `logical_ledger_hash` (`V1`) and Ed25519 signatures against `public_key.pem` (`V2`, `V3`, `V4`).
- **Tests:** TOCTOU tests (`9.6`) verify all 10 R05 checks fail closed.
