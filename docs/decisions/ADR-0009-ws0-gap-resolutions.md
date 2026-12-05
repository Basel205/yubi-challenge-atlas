# ADR-0009: Resolution of WS-0 Specification Gaps (GAP-001 to GAP-020)

- **Date:** 2026-12-05
- **Status:** Accepted — decided by specification author under candidate delegation on 2026-12-05 (Section 19); candidate to review GAP-003 and GAP-004 prior to Milestone M3
- **Sections:** 3, 5, 6, 8, 11, 18, 19

## Context
During WS-0 auditing of `ATLAS_IMPLEMENTATION_SPEC.md` v1.0 (Sections 0–6), 20 gaps, contradictions, and missing definitions were catalogued in `docs/SPEC_GAPS.md` (GAP-001 through GAP-020), notably concerning R04 (`GATED` symmetry), R21 (CVaR units/presence), `UNKNOWN` cure freeze vs. Condition 4, `AccountState.state_hash` / `2^53` serialization (`BigInt`), duplicate `RECOVERY` ledger types, and unspecified payloads/configs.

## Decision
Adopt every resolution defined in Section 19 (`Amendments in version 1.1`), summarized below:
1. **GAP-001 (R04):** `status == ACTIVE` on both `BUY` and `SELL`; `GATED` blocks both sides (`BREACH`, `R04.INSTRUMENT_NOT_TRADABLE`). `price_state != FRESH` or `dirty_price` missing/`<= 0` yields `UNKNOWN` (`R04.PRICE_UNUSABLE`); `clean_price` is not required; component key is `instrument_id`; prefilter runs full R04.
2. **GAP-002 (R21):** Unit `"bps"` added; positive tail loss in bps at `alpha=0.95`, `horizon=21`, converted via `ceil`; optional `global_max_cvar_bps`; soft rules travel in `RiskAssessmentPublished.soft_results` and `SOFT_ALERT` ledger records (`SWEEP` has hard rules only; verifier ignores soft rules).
3. **GAP-003 (`UNKNOWN` cure):** Cure mode with `UNKNOWN` components present restricts baskets to **sell-only**, forbids adding new `UNKNOWN` components, and accepts improvement via either reducing a violated component OR resolving an `UNKNOWN` component to `PASS` (e.g., selling an unrated holding with a fresh price). Missing-price holdings stay blocked by R04. Upper-bound ratios use marked-down `NAV`; lower-bound rules (`R16`, `R17`) use `NAV_upper = NAV + markdown_total`. Only components using an unknown datum become `UNKNOWN`.
4. **GAP-004 & GAP-008 (`state_hash` & `BigInt`):** `BigInt` (`RuleResult.measure/limit/violation`, `grandfather_baseline` values, ledger `BigInt` fields) always serializes as a decimal string; all other contract integers remain `< 2^53`. `AccountState` adds `nav_sum_paise` and `state_for_hash()` covering all 15 fields (`profile: [client_id, profile_version]`, `positions` sorted by `instrument_id`, `receivables` sorted by `(due_session, receivable_id)`, `journal` sorted by account name, `grandfather_baseline` values as decimal strings). `state_hash` mutates at `VALUATION`/`SWEEP` while `version` does not.
5. **GAP-005–GAP-020:** Replaced duplicate `RECOVERY` with `RECOVERY_PAYMENT` and `WAL_RECOVERY`; added `SOFT_ALERT`; standardized `chain_hash` (32 raw prev bytes) and `approval_nonce` (`canonical_bytes([master_seed, approval_id])`); added `ScheduledWithdrawal.available_session`; specified R06–R10/R17/R22 formulas, `InstrumentQuote.yield_` alias `"yield"`, `InstrumentBook.quarantined`, ID formats (`account_id`, `receivable_id`, `message_id`), typed payloads (8.2, 8.10), `RuleDef`/`RuleSetDef`, `RunManifest`/`SummaryFile`/`ClientResultFile`, `StateEvaluation`, `Case`, and `configs/`/`policies/` defaults (Appendix A).

*Editorial Note:* Section 19.1 notes these resolutions as integrated into v1.1; where a few paragraphs in Sections 5.5, 5.8, 6.2, 6.4, 6.5, and 6.10 retain v1.0 wording in `docs/ATLAS_IMPLEMENTATION_SPEC.md`, Section 19 supersedes v1.0 per Section 19's explicit precedence statement (`"version 1.1 supersedes version 1.0"`), and our `docs/` splits reflect v1.1 faithfully.

## Alternatives Considered
1. Keep global freeze on any `UNKNOWN` component (rejected: deadlocks accounts with unrelated breaches or sellable unrated assets).
2. Conditional string encoding only above `2^53` (rejected: unconditional `BigInt` string serialization is simpler and avoids boundary bugs in Python and `verify.js`).

## Consequences
- **Verifier (`verifier/`):** Implements matching `BigInt` string canonicalization, `state_hash`, directional `NAV`/`NAV_upper`, and sell-only `UNKNOWN` cure semantics.
- **Reference (`compliance/reference.py`) & Formal (`formal/`):** Must implement ADR-0009 semantics consistently (`F8` sell-only under `UNKNOWN`).
- **Tests:** Requires updating M0 schemas, contracts, `domain/valuation.py`, `domain/apply.py`, and M3/M7 tests accordingly.
