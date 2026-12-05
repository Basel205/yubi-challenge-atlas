# ATLAS Specification Gap Register (`SPEC_GAPS.md`)

**Baseline audited:** `docs/ATLAS_IMPLEMENTATION_SPEC.md` (Version 1.0 -> resolved in **Version 1.1**, Section 19).  
**Status:** **RESOLVED (2026-12-05)** — All 20 gaps (GAP-001 through GAP-020) are resolved by Section 19 (`Amendments in version 1.1`) and recorded in [`decisions/ADR-0009-ws0-gap-resolutions.md`](decisions/ADR-0009-ws0-gap-resolutions.md).  
**Scope:** Historical WS-0 audit record retained for traceability (to be evaluated for cleanup per Section 16 before final submission).

---

## Part A — Candidate-Flagged Blocking Issues (Require Explicit Approval / ADR)

### GAP-001 — R04 (`Tradable instrument with usable price`): `BUY` vs `SELL` for `GATED`, `MATURED`, `UNKNOWN` vs `BREACH`, price fields, and component key
- **Locations:** Section 5.1 (`InstrumentStatus`), Section 6.5 (`R04`), Section 6.9 (`Data-quality policy`).
- **Contradiction / Ambiguity:**
  1. Section 5.1 explicitly defines: `GATED # GATED = sells suspended (fund redemption gate)`.
  2. Section 6.5 (`R04`) states: `status = ACTIVE (SELL also requires status not GATED, SUSPENDED, DEFAULTED), price_state = FRESH, price present and positive`. Requiring `status = ACTIVE` unconditionally already forbids `GATED`, `SUSPENDED`, `DEFAULTED`, and `MATURED` on **both** `BUY` and `SELL`, making `(SELL also requires status not GATED, SUSPENDED, DEFAULTED)` contradictory/redundant.
  3. Section 6.9 states `Instrument SUSPENDED, GATED, DEFAULTED -> R04 reject`, reinforcing that `GATED` blocks all trades, whereas Section 5.1 implies `GATED` restricts redemptions (`SELL`) only.
  4. `MATURED` is present in `InstrumentStatus` (5.1) and blocked by `status = ACTIVE`, yet omitted from the `SELL` parenthetical in `R04` and omitted from the `6.9` row (`SUSPENDED, GATED, DEFAULTED`).
  5. **Status code:** `R04` column "Missing or invalid data" says `missing, invalid or stale price: UNKNOWN, treated as reject`, whereas `6.9` says `R04 reject` for `SUSPENDED/GATED/DEFAULTED` (presumably `BREACH`, though both reject the trade; this matters for `RuleResult.status` assertions and cure condition 4).
  6. **Price field check:** "price present and positive" does not specify whether only `dirty_price > 0` is required or also `clean_price > 0` (e.g., for `PER_UNIT_PAISE` funds/equity/gold where `clean_price` / `accrued_per_100` may be `None`).
  7. **Component key & prefilter:** `R04` is not bracketed (`[instrument]`), so whether `RuleResult.key` is `instrument_id` or `""` is unspecified; likewise `"yes (instrument part)"` in `Prefilter` needs exact boundary (whether `prefilter` checks `status` only or also `price_state == FRESH`).
- **Conservative Fail-Closed Recommendation:** Require `status == InstrumentStatus.ACTIVE` for both `BUY` and `SELL` (rejecting `GATED`, `SUSPENDED`, `DEFAULTED`, `MATURED` with `RuleStatus.BREACH`), require `price_state == PriceState.FRESH` and `dirty_price is not None and dirty_price > 0` (returning `RuleStatus.UNKNOWN` if `price_state != FRESH` or `dirty_price is None or dirty_price <= 0`), and key by `instrument_id`. Needs candidate confirmation / ADR before WS-B1/WS-B2.

---

### GAP-002 — R21 (`Tail-risk (CVaR) limit`): Unit, sign, confidence level, rounding, global threshold, and ledger/verifier presence
- **Locations:** Section 3.8, Section 5.3 (`cvar_limit_bps`), Section 5.8 (`RuleResult.unit`), Section 5.10, Section 5.11, Section 6.1, Section 6.5 (`R21`).
- **Ambiguities / Missing Definitions:**
  1. **Unit mismatch:** Section 6.5 states R21 computes `"CVaR in bps of NAV from the scenario model <= cvar_limit_bps; computed by the Risk agent, recorded as an integer"`, yet Section 5.8 lists `RuleResult.unit` choices as `"paise", "paise_bps", "paise_milli_years", "count"` — `"bps"` is absent.
  2. **Sign and tail definition:** Unclear whether CVaR is expressed as positive tail-loss magnitude in bps (e.g. `500` bps = 5% expected shortfall loss) compared `<= cvar_limit_bps`, and what confidence `alpha` and horizon are used (`configs/optimizer.yaml` is not yet specified in Sections 0–6).
  3. **Float-to-integer conversion:** `optimization/scenarios.py` operates in floats (P1 exception). The exact conversion from floating-point scenario CVaR to integer bps (`ROUND_HALF_EVEN`, `ceil`, or `floor`) is unspecified.
  4. **Threshold source:** Unlike `R11–R16, R18, R20`, `R21` lists only `cvar_limit_bps` (client profile) with no `global_cvar_limit_bps` mentioned. Needs confirmation on whether `ruleset_v1.yaml` defines a global CVaR cap or `R21` is strictly client-level.
  5. **Presence & alert persistence:** Section 6.1 states soft rules are `"excluded from verifier re-evaluation except for presence"`, and `R21` requires `"alert and optimizer re-trigger on breach"`. Neither Section 5.10 (`AgentMessage`) nor Section 5.11 (`LedgerRecord`) defines a dedicated soft-rule alert record or specifies whether `SWEEP` / `RiskAssessmentPublished` carries `R21`/`R22` `RuleResult`s.
- **Needed Before:** WS-B1, WS-D (`agents/risk.py`, `optimization/`), WS-E (`verifier/`), WS-F (`configs/optimizer.yaml`).

---

### GAP-003 — `UNKNOWN` Cure Semantics: Contradiction between Section 6.4 Condition 4 and Account Freeze (`6.4` / `6.9`)
- **Locations:** Section 5.8 (`RuleResult.violation`), Section 6.4 (The cure criterion), Section 6.5 (`R08, R11–R16, R18, R20`), Section 6.6, Section 6.9.
- **Direct Contradiction:**
  1. Section 6.4 Condition 4 states: `"4. no component is UNKNOWN in S' that was not UNKNOWN in S."` This explicitly permits a cure basket to execute while an already-`UNKNOWN` component from `S` remains `UNKNOWN` in `S'`, provided another violated component strictly improves (Condition 3).
  2. Two lines later, Section 6.4 states: `"An account with UNKNOWN on any hard component is frozen: criterion 3 cannot hold (violation 0), so no approvals are issued until the data is available."` Section 6.9 repeats: `"components using the position: UNKNOWN, account frozen (6.4), case after 3 sessions"`.
  3. The rationale in `6.4` (`"criterion 3 cannot hold (violation 0)"`) is false whenever the account simultaneously has another hard breach (`v_{c1}(S) > 0`) alongside an `UNKNOWN` component (`v_{c2}(S) == 0`). Thus either:
     - **Option A (Strict Global Freeze):** Any hard component `UNKNOWN` in `S` unconditionally rejects all baskets (making Condition 4 unreachable/redundant), OR
     - **Option B (Scoped Freeze):** Only if `UNKNOWN` prevents strict improvement across known components (or all breaches are `UNKNOWN`) is the account effectively frozen; otherwise non-`UNKNOWN` breaches can still be cured under Condition 4.
  4. **Selling an `UNKNOWN` holding (e.g., `R08=UNKNOWN`):** Section 5.8 mandates `violation == 0` for `UNKNOWN`. Therefore, if an account's only problem is `R08=UNKNOWN` (an unrated holding on a rating-applicable instrument, per `6.9`), selling that holding turns `R08` from `UNKNOWN` (`v=0`) to `PASS` (`v=0`) — which **fails** Condition 3 (`v_c(S') < v_c(S)`), permanently wedging the account in `BREACH_DETECTED`/`INFEASIBLE`/`ESCALATED` even though selling the unrated asset cures the `UNKNOWN`!
  5. **NAV uncertainty propagation:** Under `6.9`, when one holding has missing/invalid price, `NAV` uses `"carrying value reduced by the cap"`. Section 6.5 marks `R12/R13/R14/R18` `UNKNOWN` only for the affected issuer/sector/instrument, and `R11` only if a *growth* position price is `UNKNOWN` — yet **every** ratio rule (`R11–R16, R18, R20`) uses `NAV` in its denominator. Whether an uncertain `NAV` turns all ratio rules `UNKNOWN` (or only rules holding the missing-price position) must be confirmed.
- **Conservative Fail-Closed Recommendation:** Option A (strict freeze whenever any hard component in `S` is `UNKNOWN`, **plus** clarify whether exiting an `R08=UNKNOWN` holding with `FRESH` price is permitted as a cure). Requires explicit ADR approved by candidate before WS-B1/WS-B2/WS-E.

---

### GAP-004 — Account-State Fingerprint (`state_hash`): Canonical Schema, `2^53` Safe-Integer Overflow, and `version` Tension
- **Locations:** Section 3.2, Section 3.5 (`canonical_bytes`), Section 5.5 (`AccountState`, `state_hash`), Section 5.11 (`VALUATION`, `TXN`, `SESSION_CLOSE`), Section 6.2.
- **Ambiguities / Contradictions:**
  1. **Unspecified exact `state_for_hash` JSON structure:** Section 5.5 says `"state_hash = sha256(PREFIX_STATE || canonical_bytes(state_for_hash)) where state_for_hash contains every field above in canonical form (profile referenced by (client_id, profile_version))"`, without specifying exact dict keys/containers:
     - `profile`: JSON array `[client_id, profile_version]` vs object `{"client_id": ..., "profile_version": ...}`.
     - `positions`: sorted list of position objects `[{"instrument_id": ..., ...}, ...]` vs object keyed by `instrument_id`.
     - `receivables`: list of receivable objects sorted by `(due_session, receivable_id)` (exact field names).
     - `grandfather_baseline` and `journal`: JSON objects vs sorted `[key, value]` lists.
     Because `WS-0`, `WS-C`, `WS-E` (`verifier/state_reconstructor.py`), and `verify.js` must compute byte-for-byte identical `state_hash` values, the schema cannot be guessed.
  2. **`2^53` overflow in `grandfather_baseline` (and `RuleResult`):** Section 3.5 mandates `canonical_bytes` raises on integers with `abs(x) >= 2^53` (`9,007,199,254,740,992`). Yet `grandfather_baseline` stores violation values in `paise_bps` (`10_000 * E - L * N`) or `paise_milli_years` (`V_i * mod_duration_milli`). For a portfolio or position around `>= 900.7` crore paise (`~9.007 * 10^11` paise), `10_000 * E` or `DURNUM` (`V_i * 10_000`) exceeds `2^53`, causing `canonical_bytes(state_for_hash)` (and `BasketVerdict.evidence_hash` / `VERDICT` records) to raise `ContractViolation`. The spec requires callers to "pre-encode such values as decimal strings", so `state_for_hash` (and `VERDICT`) must specify whether `grandfather_baseline` and `RuleResult.measure/limit/violation` are always string-encoded or conditionally string-encoded when `abs(x) >= 2^53`.
  3. **`version` vs `state_hash` mutability:** Section 5.5 states `version` does **not** increment on mark-to-market (`VALUATION`) or compliance state classification (`SWEEP`). However, `AccountState` contains `compliance_state`, `breach_origin`, `breach_since_session`, `last_cure_attempt_session`, `infeasible_streak`, and `journal` (which receives `MARK` postings per Section 5.11 `VALUATION`). Consequently, `state_hash` changes during `VALUATION` and `SWEEP` even though `version` does not increment. Confirm whether `MARK` postings live inside `AccountState.journal` and whether `state_hash` intentionally tracks compliance/mark mutations independent of `version`.
- **WS-0 Action Taken:** Implemented `Position`, `Receivable`, and `AccountState` dataclasses in `src/atlas/domain/account.py` matching Section 5.5 verbatim, and deferred `state_for_hash` / `state_hash` implementation pending candidate confirmation.

---

## Part B — Additional Contradictions, Ambiguities, and Missing Specifications (Sections 0–6)

### GAP-005 — Duplicate `RECOVERY` Ledger Record Type (`Section 5.11`)
- Section 5.11 defines two completely distinct ledger record types with the exact same name `RECOVERY`:
  - Line 883: `SETTLEMENT, COUPON, MATURITY, RECOVERY | postings and receivable ids` (default recovery cash settlement).
  - Line 887: `RECOVERY | torn-tail truncation details` (WAL crash recovery).
- **Impact:** `LedgerRecordType` (`contracts/ledger_records.py`) and ledger replay/verifier dispatch cannot distinguish the two types by `type` alone. Needs distinct names (e.g., `RECOVERY_PAID` / `DEFAULT_RECOVERY` vs `WAL_RECOVERY` / `TORN_TAIL_RECOVERY`) via ADR.

### GAP-006 — Ledger `chain_hash` Encoding & `approval_nonce` Preimage (`Sections 3.5, 3.6`)
- **Section 3.5 (`chain_hash`):** Formula `sha256(PREFIX_LEDGER || hash_{n-1}_bytes || canonical_bytes(record_without_hash))` uses `hash_{n-1}_bytes`. WS-0 implements `bytes.fromhex(prev_hash_hex)` (32 raw digest bytes). Candidate should confirm this vs 64-byte ASCII UTF-8 hex string so `verifier/independent_canonical.py` and `reporting/static/verify.js` match identically.
- **Section 3.6 (`Nonce`):** `first 32 hex chars of sha256(master_seed || approval_id)`. WS-0 hashes `canonical_bytes((master_seed, approval_id))` (consistent with D1 & D10) rather than ad-hoc string concatenation. Confirm before WS-B1/WS-E.

### GAP-007 — Missing Ruleset Contracts and Policy Files (`Sections 0.2, 4.2, 4.3, 6.5, 6.7`)
- `src/atlas/contracts/rules.py` (`RuleDef`, `RuleSetDef`), `policies/rule_schema.json`, `policies/ruleset_v1.yaml`, and `policies/ruleset_v2_example.yaml` are referenced in Sections 0.2, 4.2, 4.3, and 6.5, but their exact field schemas and all global default thresholds (`global_min_rating_ord`, `global_max_tenor_months`, `global_max_issuer_bps`, `global_max_sector_bps`, `global_max_instrument_bps`, `global_max_growth_bps`, `global_max_lowrated_bps`, `global_max_illiquid_bps`, `global_min_liquid_bps`, `global_max_duration_milli`, `lowrated_threshold_ord`, `at_risk_bps`, `infeasible_after_sessions`, `pre_effective_purchase_block`, per-rule `on_change` defaults) are missing from Sections 0–6 (expected in Section 18 / rule catalogue confirmation).
- **WS-0 Action:** Deferred `contracts/rules.py` and `policies/rule_schema.json` until specification is complete.

### GAP-008 — `2^53` Safe Integer Bound in `RuleResult` and `BasketVerdict.evidence_hash` (`Sections 3.5, 5.8, 6.2`)
- Related to GAP-004: `RuleResult.measure`, `RuleResult.limit`, and `RuleResult.violation` are `int` in units `paise_bps` (`10_000 * E`) or `paise_milli_years` (`V_i * mod_duration_milli`). For large accounts (e.g. >= 900.7 crore paise, or `>= 10^12` paise in scale tests), these integers exceed `2^53 - 1`, causing `canonical_bytes(before, after, ...)` in `BasketVerdict.evidence_hash` and `VERDICT` ledger records to fail `abs(x) < 2^53`. Needs explicit pre-encoding rule (e.g., string-encode `measure/limit/violation` in canonical hashing when `>= 2^53`, or always in `RuleResult` canonicalization).

### GAP-009 — Unspecified Typed Payloads for `Event` (`Section 5.4`)
- Section 5.4 comments `# typed per event type in contracts/events.py` and provides payload highlights for 6 of 15 types (`CLIENT_DEPOSIT`, `CLIENT_WITHDRAWAL`, `PROFILE_UPDATED`, `RULESET_ANNOUNCED`, `RATING_CHANGED`, `SETTLEMENT_DELAYED`).
- Missing payload field schemas for: `RULESET_EFFECTIVE`, `INSTRUMENT_SUSPENDED`, `INSTRUMENT_RESUMED`, `INSTRUMENT_GATED`, `INSTRUMENT_UNGATED`, `DEFAULT_DECLARED` (e.g. recovery mark / haircut?), `RECOVERY_PAID` (`amount_paise` / `per_100`?), `PRICE_MISSING`, `PRICE_INVALID`, plus exact `receivable_filter` syntax for `SETTLEMENT_DELAYED`.

### GAP-010 — Unspecified Typed Payloads for `AgentMessage` and `ORCHESTRATOR` Role (`Section 5.10`)
- Section 5.10 lists 9 `MessageType`s without individual payload schemas.
- `Role.ORCHESTRATOR` is listed in line 842 (`# PROFILING, ..., ORCHESTRATOR`) but has zero entries in the `ALLOWED_SENDERS` permission table (lines 849–858).
- `TradeBasketProposed` permission specifies purpose-based routing (`REBALANCING` -> `REBALANCE, DEPLOY_CASH, RAISE_CASH`; `CURE_PLANNER` -> `CURE, EXIT`), requiring confirmation on how `AgentMessage.payload` embeds `TradeBasket` so `messaging/permissions.py` can validate `purpose`.

### GAP-011 — Unspecified Typed Payloads for `LedgerRecord` (`Section 5.11`)
- Section 5.11 summarizes the 22/23 record types without field-by-field Pydantic payload schemas (e.g., `RUN_HEADER`, `VALUATION`, `SWEEP`, `LIQUIDITY_CLEARED`, `TXN`, `SESSION_CLOSE`, `CHECKPOINT`, `INCIDENT`).

### GAP-012 — Missing Contracts in `contracts/files.py` and `contracts/results.py` (`Sections 4.3, 5.12, 6.10`)
- `contracts/files.py` (`RunManifest`, `SummaryFile`, `ClientResultFile`), `contracts/results.py` (`StateEvaluation`, `Case`), and the complete `{rule_id}.{CODE}` reason-code catalogue (referenced in Section 6.10) are not defined in Sections 0–6 (expected in Sections 8, 11, 13).

### GAP-013 — Missing `Archetype` Enum Members (`Sections 4.3, 5.3`)
- Section 4.3 lists `clients.py | ClientProfile, ScheduledWithdrawal, Archetype enum`, while Section 5.3 types `ClientProfile.archetype: str` and defers the 8 archetype specifications to Section 7.7. Kept `archetype: NonEmptyStr` in `contracts/clients.py` pending Section 7.7.

### GAP-014 — `Instrument.fund_model.credit_quality_ord` Nullability & Inconsistent Dates (`Sections 5.2, 6.9`)
- `FundModel` comment in Section 5.2 lists `credit_quality_ord` without specifying `int | None` vs `int` (WS-0 allows `int | None` in `[0, 14]` so unrated funds remain representable if needed).
- Section 6.9 states inconsistent instrument data (`maturity_date < issue_date`) causes `"instrument quarantined, case opened"` rather than crashing startup load; accordingly `Instrument` validates field types/ranges without rejecting `maturity_date < issue_date` at parse time.

### GAP-015 — `MarketSnapshot` / `InstrumentQuote` / `AgentView` Details (`Sections 3.3, 5.6`)
- `InstrumentQuote.yield_` uses trailing underscore in Python (5.6); JSON key name (`"yield_"` vs `"yield"` alias) needs confirmation for `schemas/` and `verify.js`.
- `MarketSnapshot.snapshot_hash` specifies `"sha256 of canonical public part"` — WS-0 assumes `{"snapshot_id", "session", "date", "quotes"}` excluding `snapshot_hash`.
- `InstrumentQuote` carries `price_as_of_session` and `rating_available_session` (no `price_available_session` or `quote_available_session` field), so `AgentView(snapshot, session)` filtering semantics for prices vs ratings and pending announced rulesets need Section 7/8 clarification.
- Section 5.6 states `PER_UNIT_PAISE` `dirty_price` is `"per unit in paise"`; confirm `q6` (6 dp) quantization applies to `PER_UNIT_PAISE` prices just as to `PER_100_FACE`.

### GAP-016 — Deferred `domain/valuation.py` and `domain/apply.py` (`Sections 4.3, 5.5, 6.9`)
- Both modules depend on Section 7.4 (valuation), Section 8.8 (chart of accounts / `MARK` postings), and WS-A/WS-C designs not yet provided. Deferred.

### GAP-017 — Calendar & Session Indexing Edge Cases (`Sections 3.2, 3.3, 4.2, 6.3`)
- Session indices are 0-based integers (`0 .. num_sessions - 1`) per Section 3.2 (`"integer indexes into the business calendar"`), while `initial_holdings.acquired_session` (e.g. `0` vs `-1`) and `configs/calendar_in.yaml` YAML schema/holiday list are unspecified in Sections 0–6.
- At horizon end (`session` near `num_sessions - 1`), `SELL` settlement receivables (`session + settlement_lag`) exceed `num_sessions - 1`, so `due_session` may reference post-horizon integer session indices outside `BusinessCalendar`.

### GAP-018 — Compliance Rule Arithmetic & Edge-Case Clarifications (`Sections 5.2, 5.3, 6.2, 6.3, 6.5`)
1. **`R17` (`Liquidity coverage`):** Exact `RuleResult` `unit` (`"paise"`) and violation formula (`max(0, OBL - liquid)`) are not written in 6.2; `ScheduledWithdrawal` in 5.3 has `(session, amount_paise)` with **no** `available_session` field despite 6.5 stating `"only withdrawals already available"`.
2. **`R22` (`Cost budget`):** `avg_nav` and `years_elapsed_scaled` exact integer formula (`"exact integer form in code"`) is deferred/unspecified.
3. **`R23` (`Profile validity`):** Requires `"no pending unconfirmed material update"`, yet neither `ClientProfile` (5.3) nor `EventType` (5.4) contains an unconfirmed-update flag or confirmation event.
4. **`R09` (`Maximum remaining tenor`):** Exact computation of `remaining_days` (`(maturity_date - current_date).days` calendar days vs `day_count` convention) and behavior when `remaining_days <= 0` (`MATURED` vs active) are unspecified.
5. **`R10` (`Risk-level ceiling`):** `RuleResult.measure`, `limit`, `unit` for per-holding eligibility vs `V_i` violation (`paise`) need exact specification.
6. **`6.3` Candidate state:** Clarify precedence between `InstrumentQuote.half_spread_bps` and `configs/costs_liquidity.yaml` half-spread table, rounding mode (`half_even` vs `floor`) and base (`value` vs `value - fee`) for `fd_premature_penalty_bps`, and `fee_bps` / `settlement_lag` config defaults.

### GAP-019 — Identifiers at Benchmark Scale and Unspecified Entity IDs (`Sections 3.6, 4.2, 5.5, 5.10`)
- Section 3.6 defines `C001`..`C050`; for 500/5000-account scale runs (`4.2`), confirm whether `C{i:03d}` expands naturally (`C001`..`C5000`) or zero-pads to 4 digits.
- Deterministic ID formats for `Receivable.receivable_id` (Section 5.5) and `AgentMessage.message_id` (Section 5.10) are not listed in Section 3.6.

### GAP-020 — Deferred Specification Sections 7–18 and Packaging/Configs
- Sections 7–18 have not yet been supplied; therefore all schemas and implementations for `configs/*.yaml`, `datasets/*`, `pricing/`, `simulation/`, `clients/`, `data_quality/`, `compliance/`, `crypto/`, `liquidity/`, `execution/`, `accounting/`, `ledger/`, `messaging/`, `agents/`, `optimization/`, `escalation/`, `orchestration/`, `verifier/`, `formal/`, `adversarial/`, `evaluation/`, `reporting/`, `cli/`, `Dockerfile`, `README.md`, `SUBMISSION.md`, and `ADR-0001..ADR-0008` are deferred.

### GAP-021 — F1 as written ignores grandfather baselines (`Sections 6.7, 9.1`)
- Spec 9.1 F1 says normal-mode acceptance implies `10000*E <= L*N`. Both the gate
  (`registry.apply_grandfather_baselines`) and the reference (`_effective_violation`) accept a
  component whose raw violation is covered by its grandfather baseline `b` (6.7), and an
  account can be in normal mode (COMPLIANT) while holding baselines after a ruleset change.
- Z3 (`atlas prove`, check `F1-literal`) finds a counterexample with `b > 0`. What holds, and is
  proved, is `10000*E <= L*N + b` (`F1-general`), and the spec form when `b = 0` (`F1`).
  The spec text is FROZEN and is not edited; this entry records the difference.
