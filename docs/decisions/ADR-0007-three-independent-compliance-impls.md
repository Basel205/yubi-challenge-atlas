# ADR-0007: Three Independent Compliance Implementations

- **Date:** 2026-12-05
- **Status:** Accepted — approved by the candidate (Basel Ali Khan)
- **Sections:** 0.3, 9.2, 9.3

## Context
Testing a compliance gate solely against unit tests written by the same author risks shared blind spots in formula interpretation, edge conditions, and cure logic.

## Decision
ATLAS maintains three mutually independent compliance implementations derived from Sections 5 and 6: (1) production gate (`compliance/engine.py`, `WS-B1`), (2) simple scalar reference (`compliance/reference.py`, `WS-B2`, forbidden from reading `WS-B1` internals), and (3) independent post-run verifier (`verifier/independent_compliance.py`, `WS-E`, forbidden from importing `compliance/`, `accounting/`, `execution/`, `liquidity/`, `simulation/`, or `agents/`).

## Alternatives Considered
1. Single gate implementation validated by unit tests alone (rejected: insufficient assurance for 35% correctness weight).

## Consequences
- **Tests:** Differential Hypothesis tests (`tests/differential/`), AST import-graph enforcement (`tests/independent_verification/`), and Z3 conformance (`formal/conformance.py`) compare all three implementations for 0 disagreements.
