# ADR-0008: Shared-Liquidity Clearing with Persistent Fairness Cursor

- **Date:** 2026-12-05
- **Status:** Accepted — approved by the candidate (Basel Ali Khan)
- **Sections:** 8.4, 9.10

## Context
When multiple accounts compete for scarce market depth on the same `(instrument, side)` in a session, sequential first-come allocation introduces order bias, while naive pro-rata rounding leaves indivisible remainder lots unused or repeatedly awards them to `C001`.

## Decision
`liquidity/coordinator.py` clears surviving baskets in sorted `(instrument_id, side)` order via integer pro-rata (`((q_i * C // Q) // L) * L`) followed by round-robin remainder-lot distribution starting after a persistent per-`(instrument, side)` fairness cursor, dropping sub-`min_ticket` allocations, and persisting the updated cursor. Clearing occurs **before** final gate approval so the gate evaluates exact allocated quantities and mints single-use reservations.

## Alternatives Considered
1. Gate approval before liquidity clearing (rejected: causes approved quantities to fail or double-book capacity).
2. Unrotated alphabetical remainder distribution (rejected: creates systematic bias toward lower account IDs).

## Consequences
- **Verifier (`verifier/`):** Independently recomputes pro-rata allocations, cursor progression, and capacity caps (`V9`).
- **Tests:** Repeated-shortage tests verify cumulative leftover lots stay within one lot across accounts.
