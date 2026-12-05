# ADR-0005: Integer Money, BigInt Serialization, and Exact Ratio Comparisons

- **Date:** 2026-12-05
- **Status:** Accepted — approved by the candidate (Basel Ali Khan)
- **Sections:** 3.2, 3.5, 5.0, 6.2

## Context
IEEE-754 floating-point arithmetic introduces rounding drift and platform-dependent boundary flips near compliance limits. Simultaneously, the in-browser verifier (`verify.js`) parses ledger JSON in JavaScript where numbers `>= 2^53` lose precision, while products such as `10_000 * exposure_paise` can exceed `2^53`.

## Decision
All money quantities are integer paise, exposure caps are integer basis points, durations are integer milli-years, and prices/rates are quantized `Decimal` (`q6`/`q8`, `ROUND_HALF_EVEN`). Ratio checks use exact integer cross-multiplication (`10_000 * E <= L * N`). Unbounded integer products (`RuleResult.measure`, `limit`, `violation`, `grandfather_baseline`, ledger `BigInt` fields) use `BigInt` (Python `int` in memory, decimal string in JSON/canonical encoding), while all other contract integers remain strictly below `2^53`.

## Alternatives Considered
1. Floating-point NAV/ratios with epsilon tolerance (rejected: violates zero-breach boundary exactness and P1).
2. Fixed 64-bit integer JSON numbers for `paise_bps` products (rejected: silently loses precision in JavaScript `JSON.parse`).

## Consequences
- **Formal (`formal/`):** Proven equivalent to mathematical ratios in Z3 property `F9`.
- **Verifier & Browser (`verify.js`):** Both Python and JS canonical encoders stay bit-exact.
