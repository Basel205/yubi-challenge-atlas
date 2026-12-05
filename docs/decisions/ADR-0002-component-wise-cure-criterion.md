# ADR-0002: Component-Wise Cure Criterion (No Weighted Netting)

- **Date:** 2026-12-05
- **Status:** Accepted — approved by the candidate (Basel Ali Khan)
- **Sections:** 6.4, 9.1, 13.4

## Context
When an account enters a passive breach (rate shock, downgrade, inflow/outflow, or profile tightening), a scalar weighted L2 distance across components could allow a large improvement on one constraint to mask a worsening breach or a newly created breach on another constraint.

## Decision
Cure mode accepts a basket iff: (1) all trade rules pass, (2) no hard state-rule component `(rule_id, key)` worsens (`v_c(S') <= v_c(S)`), (3) at least one violated component strictly improves (or an `UNKNOWN` component resolves to `PASS` per ADR-0009), and (4) no new `UNKNOWN` component is introduced.

## Alternatives Considered
1. Weighted L2 violation penalty minimization (rejected: permits cross-component masking/netting).
2. Strict freeze until full compliance in one basket (rejected: capacity and liquidity limits often require multi-session staged cures).

## Consequences
- **Verifier (`verifier/`):** Re-evaluates `v_c(S)` vs `v_c(S')` independently (`V7`).
- **Formal (`formal/`):** Encoded and proven in Z3 properties `F5`, `F6`, and `F8` (`no netting` and `sell-only under UNKNOWN`).
- **Tests:** Differential and mutation suites explicitly test single-component worsening rejection.
