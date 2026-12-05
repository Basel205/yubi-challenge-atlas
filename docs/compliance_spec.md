# ATLAS Compliance Specification (Section 6 — FROZEN)

> Extracted verbatim from `docs/ATLAS_IMPLEMENTATION_SPEC.md` (Version 1.0, Section 6).
> Status: **FROZEN** — changes require an approved ADR (Section 0.2).

## 6.1 Evaluation model

- Every rule returns `RuleResult`s with a tri-state status. `UNKNOWN` is returned whenever the data needed is missing, invalid or too stale. `UNKNOWN` is **never** treated as `PASS`.
- A rule has a **phase**: `trade` (evaluated on the candidate post-basket state during gating), `state` (evaluated by the daily sweep on the current state), `execution` (evaluated by the executor), `clearing` (liquidity), or `lifecycle`. Several rules have both `trade` and `state` phases: they use the same formula on different states.
- A rule is **hard** (can block) or **soft** (advisory, never blocks, excluded from verifier re-evaluation except for presence).
- A rule is **applicable** to an account if its effective threshold is not `None` (effective threshold = the stricter of the client value and the global ruleset value, see the catalogue). If not applicable it returns `PASS` with `applicable=False` and needs no data.
- Component: a `(rule_id, key)` pair. Per-key rules (issuer, sector, instrument, position eligibility) produce one result per key present in the before or after state.

## 6.2 Measures (exact integer definitions)

For an account at a valuation snapshot:

- `V_i` = position value in paise, from `core.money.position_value(instrument, quantity, dirty_price)`.
- `RECV` = sum of receivable amounts.
- `NAV = cash + sum(V_i) + RECV`.
- `liquid = cash + sum over positions with liquidity_tier <= 2 of floor(V_i * (10000 - haircut_bps[tier]) / 10000)`, haircuts from `configs/costs_liquidity.yaml` (defaults: tier 1 = 0, tier 2 = 200). Receivables are excluded.
- Sovereign instruments are those with `initial_rating_ord`/current rating `SOV` (0).
- Exposure sets (all in paise, positions only, cash excluded):
  - issuer k: `E_issuer(k) = sum V_i` over non-`issuer_exempt` instruments with `issuer_id = k`;
  - sector s: same with `sector = s`;
  - instrument i: `V_i` for non-`instrument_exempt` instruments;
  - growth: sum over `is_growth`;
  - low-rated: sum over `rating_applicable` and `rating_ord >= lowrated_threshold_ord` (global, default 5, meaning A+ and below) and not `instrument_exempt`;
  - illiquid: sum over `liquidity_tier = 4`.
- Duration numerator: `DURNUM = sum(V_i * mod_duration_milli_i)`.
- Ratio rule (upper bound): breach iff `10_000 * E > limit_bps * NAV`; violation = `max(0, 10_000 * E - limit_bps * NAV)`, unit `paise_bps`. If `NAV <= 0`: breach iff `E > 0`, violation = `10_000 * E`.
- Lower-bound rule (R16): breach iff `10_000 * liquid < min_bps * NAV`; violation = `max(0, min_bps * NAV - 10_000 * liquid)`. If `NAV <= 0`: pass.
- Eligibility rules (R06 to R10): one component per held instrument; violation = `V_i` if ineligible else 0.

## 6.3 Candidate state for a basket (deterministic)

1. Validate structure (5.7). Failure returns `REJECT` with reason `STRUCT.INVALID`.
2. Order legs: SELL legs by `instrument_id`, then BUY legs by `instrument_id`.
3. For each leg compute execution price `exec = quantize6(dirty * (1 +/- half_spread_bps / 10000))` (plus for buys, minus for sells), leg value `= position_value(instrument, quantity, exec)`, fee `= half_even(value * fee_bps / 10000)` with `fee_bps` by class from config.
4. BUY: `cash -= value + fee`, position increases. SELL: position decreases, a `SALE_PROCEEDS` receivable of `value - fee` (minus the FD premature penalty where applicable) is created due at `session + settlement_lag`. Sale proceeds are **not** available for buys in the same basket.
5. Value positions at the **valuation marks** (not execution prices) to produce the candidate `NAV'`. Spread and fees therefore reduce NAV.
6. Evaluate trade rules per leg and state rules on the candidate state.

## 6.4 The cure criterion

Let `v_c(S)` be the *effective* violation of component `c` on state `S` (6.7: violation net of any grandfather baseline). Let `C` be the union of hard state-rule components present in `S` or `S'`; a missing component has violation 0.

- **Mode selection (rule R24).** If the account state is `BREACH_DETECTED`, `CURING`, `INFEASIBLE` or `ESCALATED`, or the basket purpose is `CURE` or `EXIT`, the basket is evaluated in **cure mode**. Otherwise in **normal mode**.
- **Normal mode** accepts iff all trade rules pass and **every** hard state-rule component on `S'` is `PASS` (no `BREACH`, no `UNKNOWN`).
- **Cure mode** accepts iff all of:
  1. all trade rules (R01 to R04, R19, R23) pass;
  2. for every component `c`: `v_c(S') <= v_c(S)` (no worsening anywhere, including components that were 0);
  3. there exists a component `c` with `v_c(S) > 0` and `v_c(S') < v_c(S)` (strict improvement of at least one violated component);
  4. no component is `UNKNOWN` in `S'` that was not `UNKNOWN` in `S`.
- No weighted distance, no normalization across units, no netting between components. This is deliberate: a large improvement in one component can never mask the worsening of another. A basket that makes `S'` fully compliant satisfies conditions 2 and 3 automatically when `S` had a violation.
- An account with `UNKNOWN` on any hard component is frozen: criterion 3 cannot hold (violation 0), so no approvals are issued until the data is available.

## 6.5 Rule catalogue

Notation: `E` exposure, `L` limit in bps, `N` NAV. "Stricter of" for a threshold means: for caps the minimum, for floors the maximum, for rating ordinals the minimum. `global_*` values come from `policies/ruleset_vN.yaml`. Component key in brackets. Prefilter = included in the non-authoritative prefilter (6.8).

| ID | Name | Phase | Class | Prefilter | Check | Threshold source | Missing or invalid data |
|---|---|---|---|---|---|---|---|
| R01 | No shorting | trade | hard | no | for every SELL leg, `quantity <= position.quantity`; resulting holdings `>= 0` | none | position unknown: BREACH |
| R02 | Cash non-negative | trade | hard | no | `cash' >= 0` after buy values and fees (6.3) | none | n/a |
| R03 | Lot size and minimum ticket | trade | hard | no | `quantity % lot_size == 0` and `leg_value >= min_ticket_paise`; a SELL that liquidates the entire position is exempt from both | instrument attributes | invalid instrument: BREACH |
| R04 | Tradable instrument with usable price | trade | hard | yes (instrument part) | `status = ACTIVE` (SELL also requires status not `GATED`, `SUSPENDED`, `DEFAULTED`), `price_state = FRESH`, price present and positive | stale limits in config | missing, invalid or stale price: UNKNOWN, treated as reject |
| R05 | Approval validity | execution | hard | n/a | signature, binding, version, ruleset hash, snapshot, nonce unused, not expired (8.3) | none | any failure: reject |
| R06 | Permitted asset class [instrument] | trade, state | hard | yes | `asset_class in profile.permitted_asset_classes`; violation `V_i` if not | `permitted_asset_classes` | n/a |
| R07 | Excluded issuer or sector [instrument] | trade, state | hard | yes | `issuer_id not in excluded_issuers` and `sector not in excluded_sectors`; violation `V_i` if excluded | `excluded_*` | n/a |
| R08 | Minimum rating [instrument] | trade, state | hard | yes | for `rating_applicable`: `rating_ord <= threshold`; violation `V_i` if worse | stricter of `min_rating_ord` and `global_min_rating_ord` | rating `None` on a rating-applicable instrument: UNKNOWN |
| R09 | Maximum remaining tenor [instrument] | trade, state | hard | yes | for instruments with `maturity_date`: `remaining_days * 12 > max_tenor_months * 365` is a breach (integer arithmetic); violation `V_i` | stricter of `max_tenor_months` and `global_max_tenor_months` | invalid date: UNKNOWN |
| R10 | Risk-level ceiling [instrument] | trade, state | hard | yes | `risk_level <= profile.risk_tier`; violation `V_i` if above | `risk_tier` | n/a |
| R11 | Growth-asset cap | trade, state | hard | no | `10000 * E_growth <= L * N` | stricter of `max_growth_bps` and `global_max_growth_bps` | any growth position with price UNKNOWN: UNKNOWN |
| R12 | Issuer exposure [issuer] | trade, state | hard | no | `10000 * E_issuer(k) <= L * N` | stricter of `max_issuer_bps` and `global_max_issuer_bps` | position price UNKNOWN: UNKNOWN for that issuer |
| R13 | Sector exposure [sector] | trade, state | hard | no | `10000 * E_sector(s) <= L * N` | stricter of `max_sector_bps` and `global_max_sector_bps` | as R12 |
| R14 | Single-instrument exposure [instrument] | trade, state | hard | no | `10000 * V_i <= L * N` for non-exempt instruments | stricter of `max_instrument_bps` and `global_max_instrument_bps` | as R12 |
| R15 | Low-rated bucket cap | trade, state | hard | no | `10000 * E_lowrated <= L * N` | stricter of `max_lowrated_bps` and `global_max_lowrated_bps` | rating `None` on a rating-applicable position: UNKNOWN |
| R16 | Liquid buffer | trade, state | hard | no | `10000 * liquid >= L * N` (lower bound) | stricter (larger) of `min_liquid_bps` and `global_min_liquid_bps` | position price UNKNOWN: UNKNOWN |
| R17 | Liquidity coverage | trade, state | hard | no | `OBL <= liquid`, where `OBL` = sum of scheduled withdrawals due within `liquidity_coverage_sessions` sessions (only withdrawals already available) | `liquidity_coverage_sessions` | n/a |
| R18 | Illiquid share cap | trade, state | hard | no | `10000 * E_illiquid <= L * N` | stricter of `max_illiquid_bps` and `global_max_illiquid_bps` | as R12 |
| R19 | Shared capacity | clearing | hard | n/a | for each `(instrument, side, session)`: `sum(allocated) <= capacity`; the gate verifies each leg `quantity <= reserved quantity` | market snapshot capacity | capacity missing: reject |
| R20 | Portfolio modified duration | trade, state | hard | no | `DURNUM <= max_duration_milli * N` | stricter of `max_duration_milli` and `global_max_duration_milli` | duration missing for a position: UNKNOWN |
| R21 | Tail-risk (CVaR) limit | state | **soft** | no | CVaR in bps of NAV from the scenario model `<= cvar_limit_bps`; computed by the Risk agent, recorded as an integer; alert and optimizer re-trigger on breach | `cvar_limit_bps` | n/a (advisory) |
| R22 | Cost budget | state | **soft** | no | `cum_cost_paise * 10000 <= cost_budget_bps_per_year * avg_nav * years_elapsed_scaled` (exact integer form in code) | `cost_budget_bps_per_year` | n/a (advisory) |
| R23 | Profile validity | trade | hard | yes | active profile version, `effective_from_session <= session <= valid_until_session`, no pending unconfirmed material update | profile | invalid: reject |
| R24 | Cure-only mode | trade | hard | yes (BUY legs of non-CURE baskets in cure mode) | mode selection and criterion of 6.4 | none | n/a |
| R25 | Escalation timer | lifecycle | hard | no | an account in `BREACH_DETECTED`, `CURING` or `INFEASIBLE` longer than `cure_window_sessions` (or `exit_deadline_sessions` for EXIT rules) moves to `ESCALATED` and a case is opened | profile | n/a |

Soft rules (R21, R22) are never evaluated by the gate and are not re-evaluated by the verifier; their recorded values are advisory outputs of the Risk agent.

## 6.6 Compliance state machine

States: `COMPLIANT`, `AT_RISK`, `BREACH_DETECTED`, `CURING`, `INFEASIBLE`, `ESCALATED`. Evaluated by the sweep (step 4 of the session) and by execution results.

| From | To | Condition |
|---|---|---|
| COMPLIANT | AT_RISK | all hard components PASS and some ratio component utilization `>= at_risk_bps` (default 9000), where utilization bps = `10000 * 10000 * E // (L * N)` |
| COMPLIANT or AT_RISK | BREACH_DETECTED | any hard component BREACH or UNKNOWN at the sweep. UNKNOWN is treated as a breach with origin `OPERATIONAL` for state purposes |
| BREACH_DETECTED | CURING | a cure basket executed and some component is still violated |
| BREACH_DETECTED or CURING | COMPLIANT or AT_RISK | all hard components PASS at the sweep |
| BREACH_DETECTED or CURING | INFEASIBLE | the cure planner found no basket satisfying 6.4 for `infeasible_after_sessions` consecutive sessions (default 3); a case is opened in the same session |
| INFEASIBLE | CURING | a later cure basket is found and executes |
| BREACH_DETECTED, CURING or INFEASIBLE | ESCALATED | time in breach exceeds `cure_window_sessions` (or the EXIT deadline); a case is opened or updated |
| ESCALATED | CURING or COMPLIANT | cure resumes or the sweep passes |

Breach origin is assigned by precedence when a breach first appears: `RULE_INDUCED` (a ruleset activated this session) > `PROFILE_INDUCED` (profile update applied) > `FLOW_INDUCED` (deposit or withdrawal applied) > `MARKET_INDUCED` (price, rating, default or liquidity event) > `OPERATIONAL` (data UNKNOWN). A breach appearing after a gate-approved execution with no other cause would be `TRADE_INDUCED`; this must never occur, and if it does the run records an `INCIDENT` and `InvariantViolation`.

## 6.7 Rule changes and grandfathering

A ruleset change has an announcement session `a`, an effective session `e >= a`, and per rule an `on_change` policy (`GRANDFATHER`, `CURE`, `EXIT`) plus `cure_window_sessions` and `exit_deadline_sessions`.

- **From `a` to `e - 1`:** the current ruleset remains authoritative. In addition, no basket may **increase** any violation component that the pending ruleset would flag (`pre_effective_purchase_block`, default on).
- **At `e` (step 1 of the session):** the new ruleset is activated (`RULESET_ACTIVATED`); every account is re-evaluated.
  - `GRANDFATHER`: for each newly violated component the baseline `b_c` is set to the current violation. Effective violation is `max(0, v_c - b_c)`. After every sweep `b_c = min(b_c, v_c)` (it can only ratchet down). Existing positions may stay, may not grow, and the component stays compliant while `v_c <= b_c`.
  - `CURE`: baseline 0, the account moves to `BREACH_DETECTED` with origin `RULE_INDUCED`, cure window starts at `e`.
  - `EXIT`: like CURE but the cure planner must propose full exits of ineligible positions (purpose `EXIT`) and R25 uses `exit_deadline_sessions`.
- Approvals issued under an earlier ruleset fail R05 (ruleset hash mismatch). Agents re-propose.
- Both the announcement and effective events are external events with explicit `available_session`.

## 6.8 Prefilter and headroom (advisory, never authoritative)

- **Prefilter** runs only the rules flagged `prefilter` on BUY legs, before liquidity clearing, so that an obviously ineligible basket does not consume shared capacity. It returns PASS, BREACH or UNKNOWN; BREACH or UNKNOWN drops the basket (`PREFILTER_DROP` record). It never issues an approval and never mutates state. The authoritative gate re-runs everything on the exact allocated quantities.
- **Headroom** (`compliance/headroom.py`): `max_buy_quantity(account, instrument_id, snapshot) -> int` returns the largest lot-multiple quantity whose single-leg BUY basket would pass the authoritative evaluation in dry-run. Because a pure BUY with sufficient cash is monotone for every upper-bound exposure rule, cash and liquid-buffer rule, the search is a binary search over lot multiples, with the lower bound `min_ticket` check done afterwards (the feasible set is `{0}` or `[q_min, q_max]`). In cure mode, headroom for BUYs is 0. `max_sell_quantity` is `min(position, capacity)`. Results are bound to `(account_version, snapshot_id)`, carry no authority, and are re-validated by the gate. Where monotonicity cannot be assumed (baskets, multi-leg), agents must not use headroom as a guarantee.

## 6.9 Data-quality policy (G7)

| Condition | Valuation | Trading | Compliance |
|---|---|---|---|
| Fresh price | normal | allowed | normal |
| Stale price (age above class threshold, below `max_valuation_age`) | last valid mark reduced by `min(cap, per_session * stale_sessions)` bps (defaults 10 bps per session, cap 300), `valuation_uncertain=True` | R04 UNKNOWN, no trade in that instrument | rules using that position evaluate with the marked-down value and are flagged |
| Price missing or invalid, or age above `max_valuation_age` (default 20) | carrying value reduced by the cap | no trade | components using the position: UNKNOWN, account frozen (6.4), case after 3 sessions |
| Rating `None` on a rating-applicable instrument | normal | BUYs rejected (R08 UNKNOWN) | R08 and R15 UNKNOWN for holdings |
| Instrument `SUSPENDED`, `GATED`, `DEFAULTED` | last valid mark (defaulted: recovery mark) | R04 reject | normal on the marked value |
| Missing optional metadata not used by any applicable rule | n/a | n/a | no effect |
| Inconsistent instrument data (for example maturity before issue) | n/a | affected instrument not tradable | instrument quarantined, case opened |

## 6.10 Explanations

`compliance/explain.py` renders any `RuleResult` as a one-line human-readable string including rule id, key, measure, limit and unit, used in verdicts, case files and the HTML report. Reason codes follow `{rule_id}.{CODE}`; the full code list lives in `contracts/results.py` and `docs/data_dictionary.md`.
