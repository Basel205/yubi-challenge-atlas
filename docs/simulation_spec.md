> Extracted from docs/ATLAS_IMPLEMENTATION_SPEC.md (Version 1.1).

## 7. Simulation specification

Owner: WS-A (code), WS-0 (config files). Numeric defaults are in Appendix A and live in `configs/`.

### 7.1 Principles

- The simulator is a function of `(config, master_seed, session)`. It never reads agent or account state.
- It produces, per session: a public `MarketSnapshot`, a hidden record (true regime, true ratings), and a list of `Event`s (market-wide events, client events, rule events).
- No instrument, issuer or client identifier appears in code. Fixtures and scenarios select instruments by **attribute selectors** (for example `{asset_class: CORP_BOND, rating_ord: 6, rank: 0}` meaning "the first such instrument in sorted id order"), so they work on any universe, including the out-of-sample one.

### 7.2 Sessions and horizon

- Sessions are 0-based integers `0..N-1`; session 0 is the opening market and the first valuation.
- Legacy positions get `acquired_session = 0`. Their `carrying_value_paise` is established by the first `VALUATION` (cost basis equals the session-0 market value).
- At the final session close, unsettled receivables stay on the books at face value and count in NAV. No post-horizon sessions are simulated. A receivable's `due_session` may exceed `N-1`.

### 7.3 Random streams (D1)

| Component | Stream parts |
|---|---|
| Universe generator | `("universe",)` |
| Client generator | `("clients", "gen", index)` |
| Client events | `("clients", "events", client_id)` |
| Market factors | `("market", "factors", session)` |
| Regime chain | `("market", "regime", session)` |
| Ratings and defaults | `("market", "credit", session)` |
| Idiosyncratic spreads | `("market", "idio", session)` |
| Equity and gold | `("market", "equity", session)` |
| Optimizer scenarios | `("opt", "scenarios", session)` |
| Scenario tie-breaks | `("scenario", name, session)` |

Each stream is consumed by exactly one component.

### 7.4 Pricing (`pricing/`)

All pricing is in `Decimal` with the context from `core/decimal_ctx.py`.

- **Year fractions.** `30/360` (US/NASD style, day counts capped at 30) and `ACT/365F` (actual days divided by 365).
- **Coupon schedule.** Coupon dates are generated backward from `maturity_date` every `12 / coupon_frequency` months; payment dates adjust to the next business day (following convention) using the calendar; accrual periods use unadjusted dates.
- **Accrued interest per 100 face.** `100 * coupon_rate * yearfrac(last_coupon, settlement_date)` with the instrument's day count. Settlement date equals the session date.
- **Coupon bond dirty price from yield `y`** (annual, compounded at the coupon frequency `f`): `dirty = sum_k CF_k / (1 + y/f)^(f * t_k)`, where `t_k = yearfrac(settlement, coupon_date_k)` under the day count, `CF_k = 100 * coupon_rate / f` and `+100` at maturity. `clean = dirty - accrued`.
- **Zero-coupon and T-bills** (`coupon_frequency = 0`): `dirty = 100 / (1 + y * t)` with `t` in ACT/365F years; accrued is 0.
- **Modified duration.** `D_mac = sum_k(t_k * PV_k) / dirty`; `D_mod = D_mac / (1 + y/f)` (zero coupon: `t / (1 + y*t)`). Stored as `mod_duration_milli`, half-even rounded.
- **FD receipt model.** `dirty = 100 * (1 + fd_rate * days_since_issue / 365)`, duration 0.
- **Funds, equity, gold.** Price per unit in paise from the simulated NAV path (7.5); `PER_UNIT_PAISE` prices are quantized to 6 dp like all prices. Debt-fund duration is `fund_model.modeled_duration_milli`; liquid funds use 100.
- **Position value.** `core.money.position_value`: `PER_100_FACE`: `half_even(quantity * face_value_paise * dirty / 100)`; `PER_UNIT_PAISE`: `half_even(quantity * price)`.
- **Yield solver** (`yield_solver.py`): bisection on `[0, 1]` to `1e-10`, used by tests and by independent fixtures only.
- **Required fixtures** (hand-verifiable identities, written as tests): a 30/360 semiannual bond priced at its coupon rate on a coupon date has dirty price exactly 100; zero-coupon price times `(1 + y*t)` equals 100; yield-to-price-to-yield round trip within `1e-9`; accrued interest is 0 on a coupon date and approaches a full coupon the day before the next; a leap-year ACT/365F case; maturity-day price equals 100 plus final coupon; irregular first period. Fixtures are independent of the pricing code (written from the formulas above).

### 7.5 Market model (`simulation/`)

- **Regimes.** `CALM`, `RATE_SHOCK`, `CREDIT_CRUNCH`; daily Markov chain from `market_model.yaml`; starts in `CALM`; a scenario's regime schedule overrides the chain on its sessions. The regime is **hidden**.
- **Yield curve.** Nelson–Siegel zero rate `z(m) = b0 + b1 * (1 - e^{-m/tau}) / (m/tau) + b2 * ((1 - e^{-m/tau}) / (m/tau) - e^{-m/tau})`, `tau = 2.0` years. Factors `b0, b1, b2` follow `b_{t+1} = b_t + kappa * (mu_regime - b_t) + sigma_regime * eps`, with `eps` drawn jointly (Cholesky of the correlation matrix in the config) with the spread, equity and gold shocks. Scenario shocks add to the factor level.
- **Credit spreads.** `spread_{r,i,t} = s0(r) * exp(g_t) + u_{i,t}` in bps, where `s0(r)` is the base spread of the issuer's **true** rating, `g_t` is a common log multiplier following an OU process with regime-dependent mean, and `u_{i,t}` is an issuer-specific OU term. Corporate yield `= z(maturity) + spread`, clipped to `[0.01%, 60%]`.
- **Ratings.** Each issuer has a true rating that migrates by daily Bernoulli draws (annual probabilities scaled to daily, regime multipliers in the config). The **published** rating lags by `rating_lag_sessions` (default 5): the market (spreads) leads, the agencies follow. A published change is a `RATING_CHANGED` event with `event_session = available_session = publication session`.
- **Defaults.** Daily hazard `1 - (1 - PD_annual(rating, regime))^(1/252)`. On default: `DEFAULT_DECLARED {recovery_bps, recovery_session}`; every instrument of that issuer becomes `DEFAULTED`, its mark is `recovery_bps / 100` per 100 face (clean, no accrued), coupons stop, and at `recovery_session` (default declaration + 60 sessions) a `RECOVERY_PAID` event pays `recovery_bps / 10000` of face per unit and the position is removed.
- **Equity and gold.** Log-normal daily returns with regime-dependent drift and volatility, plus a small jump probability in `CREDIT_CRUNCH`. Equity instruments have a beta to the index shock.
- **Debt funds and liquid funds.** Daily NAV return `= yield_fund/252 - D * d(z at duration) - SD * d(spread_common)`; liquid funds accrue the short rate `z(0.01)`.
- **Liquidity (`liquidity_model.py`).** Per instrument and session: `half_spread_bps = base_by_tier * regime_multiplier` and capacity (units) `= floor(depth_paise(tier, regime) / unit_value)` rounded down to lot multiples, for BUY and SELL separately. Depth, spreads and multipliers are in `configs/costs_liquidity.yaml`.
- **Staleness and faults.** `PRICE_MISSING` and `PRICE_INVALID` events (from scenarios) switch an instrument's `price_state` for `duration_sessions`; quotes otherwise age by `price_as_of_session`.
- **Corporate actions** (`corporate_actions.py`): coupons (paid on the adjusted payment date), maturities (position removed, principal plus final coupon paid), recoveries, FD maturity.
- **Scenario overlays** (`scenario_overlay.py`) load `datasets/synthetic/scenarios/*.yaml`:

```yaml
name: rate_shock
regime_schedule: [{from_session: 150, to_session: 189, regime: RATE_SHOCK}]
shocks:
  - {at_session: 150, type: yield_level_bps, magnitude: 250, ramp_sessions: 15}
  - {at_session: 170, type: rating_downgrade, target: {asset_class: CORP_BOND, rating_ord: 6, rank: 0}, notches: 2}
  - {at_session: 300, type: liquidity_mult, tiers: [3, 4], magnitude: 0.1, duration: 40}
events: []        # client and rule events may also be listed here, with explicit available_session
```

Shock types: `yield_level_bps`, `yield_slope_bps`, `spread_mult`, `rating_downgrade`, `default`, `suspend`, `resume`, `gate`, `ungate`, `price_missing`, `price_invalid`, `liquidity_mult`.

### 7.6 Instrument universe (`simulation/universe.py`, `atlas generate-data universe`)

About 30 instruments generated from the universe stream with generic ids (`INS001`...), 10 corporate issuers across 6 sectors, and these counts: 3 G-secs (about 5, 10 and 14 years), 2 T-bills, 8 corporate bonds and 4 NCDs (ratings from AAA to BBB, one or two below), 3 FDs, 3 debt funds, 2 liquid funds, 2 equity, 1 gold. Lot sizes, minimum tickets and face values follow Appendix A. The universe file is committed and regenerated by a test for equality.

### 7.7 Client generator (`clients/`)

`atlas generate-data clients` produces 50 clients: 8 archetypes x 5 = 40, the 8 edge fixtures (7.8), and 2 additional clients drawn from archetypes by weight. Draws use `("clients", "gen", index)`. Sizes are uniform in the range then rounded to a lot of 1 lakh. Ranges (limits in bps, `None` = no client limit):

| Archetype | Tier | Size (lakh) | Horizon (mo) | Permitted classes | Min rating | Max tenor (mo) | Issuer / Sector / Instr | Growth | Low-rated | Illiquid | Min liquid | Max dur (milli) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CAPITAL_PRESERVATION | 1-2 | 5-50 | 12-36 | GSEC, TBILL, LIQUID_FUND, FD, DEBT_FUND | 1 | 60 | 1000 / 3000 / 3000 | 0 | 0 | 500 | 1500 | 3000 |
| INCOME_GENERATION | 2-3 | 20-150 | 36-60 | + CORP_BOND, NCD | 4 | 84 | 1500 / 3000 / 2500 | 0 | 500 | 1000 | 1000 | 4500 |
| CONSERVATIVE_GROWTH | 3 | 20-200 | 48-72 | + EQUITY, GOLD | 6 | 96 | 1500 / 3500 / 2500 | 1000 | 1000 | 1000 | 800 | 5000 |
| BALANCED | 4 | 50-300 | 60-96 | all | 9 | 120 | 2000 / 4000 / 3000 | 2500 | 2000 | 1500 | 600 | 6000 |
| GROWTH_ORIENTED | 5 | 100-500 | 84-120 | all | 9 | 120 | 2500 / 4000 / 3000 | 4500 | 3000 | 2000 | 500 | 7000 |
| LIQUIDITY_FOCUSED | 2 | 10-100 | 6-24 | GSEC, TBILL, LIQUID_FUND, FD, DEBT_FUND | 1 | 24 | 1500 / 3000 / 3000 | 0 | 0 | 0 | 4000 | 1500 |
| LIABILITY_DRIVEN | 3 | 50-300 | 36-84 | bonds, funds, FD | 4 | 84 | 1500 / 3000 / 2500 | 0 | 500 | 1000 | 1000 | 3500 |
| OPPORTUNISTIC | 5-6 | 100-500 | 60-120 | all | 11 | 120 | 2500 / 4000 / 3000 | 4000 | 3500 | 2500 | 500 | 7000 |

Other fields: `liquidity_coverage_sessions` 21 (63 for LIQUIDITY_FOCUSED, 126 for LIABILITY_DRIVEN); `cure_window_sessions` 10; `exit_deadline_sessions` 20; `cvar_limit_bps` by tier (tier 1: 150, tier 2: 250, tier 3: 400, tier 4: 600, tier 5: 900, tier 6: 1300); income and liability archetypes get monthly or semiannual scheduled withdrawals (0.3% to 0.5% of initial capital per month, or 5% to 10% every six months), announced from session 0. About 20% of clients start with legacy holdings equal to an eligible policy portfolio; the rest start all cash.

**Client events** (`event_generator.py`): deposits as a Poisson process (0.5 to 2 per year per client) of 5% to 20% of initial capital; about 10% of clients get one `PROFILE_UPDATED` (risk tier change of one step) at a random session between 100 and 400; every event carries explicit event and available sessions.

### 7.8 Edge-case fixtures (`datasets/synthetic/edge_clients.yaml`, selectors only)

| ID | Situation | Specification |
|---|---|---|
| EDGE01 | Contradictory constraints | `min_liquid_bps = 10000` with a positive income target and only GSEC permitted: only all-cash is compliant. Expected: holds cash, `profile_validation` raises `OBJECTIVE_UNATTAINABLE`, a case is opened, no unsuitable trade |
| EDGE02 | Tiny portfolio | 1 lakh; minimum tickets exclude every bond; only funds are investable |
| EDGE03 | Heavy withdrawals | scheduled withdrawals of 3% of capital per month; R17 is binding |
| EDGE04 | Sudden profile change | at session 250 risk tier falls from 5 to 2 with tighter limits; mass breaches follow |
| EDGE05 | Downgraded holding | legacy holding in an A-rated bond; the `credit_deterioration` scenario downgrades its issuer below the client's floor at about session 180 |
| EDGE06 | Illiquid in a crisis | holds tier 3 and 4 positions when `liquidity_freeze` begins (about session 300) and has a withdrawal due; expected INFEASIBLE then ESCALATED |
| EDGE07 | Concentrated legacy holding | starts with 60% of NAV in one corporate issuer: breach at session 0 with origin `PROFILE_INDUCED` (onboarding), staged cure under capacity limits |
| EDGE08 | Infeasible cure | legacy holding in an instrument suspended at about session 100 while violating an issuer cap: no basket can satisfy the cure criterion; expected INFEASIBLE then ESCALATED |

Each fixture is a permanent regression test with an asserted trajectory (states reached, cases opened).

### 7.9 Named scenarios (`datasets/synthetic/scenarios/`)

| File | Content |
|---|---|
| `baseline.yaml` | Regime chain only; no shocks |
| `rate_shock.yaml` | +250 bps level over 15 sessions from session 150; `RATE_SHOCK` for 40 sessions |
| `credit_deterioration.yaml` | Spread multiplier ramps to 2.5x over sessions 170 to 220; two issuers downgraded two notches; one default near session 260 |
| `liquidity_freeze.yaml` | Sessions 300 to 340: tier 3 and 4 liquidity multiplier 0.1, half-spreads x5, one debt fund gated |
| `redemption_pressure.yaml` | Sessions 120 to 160: extra withdrawal events at 3x normal; one debt fund gated for 20 sessions |
| `systemic_combined.yaml` | Rate shock, credit deterioration and liquidity freeze overlapping in sessions 200 to 260 |
| `rule_change.yaml` | `RULESET_ANNOUNCED` at session 250, effective 300: `ruleset_v2_example.yaml` (global rating floor BBB to AA) with per-rule `on_change` policies |

All scenarios are synthetic and stylized; they are not historical reconstructions. Every scenario is reproducible from `(seed, scenario file)`.

### 7.10 Out-of-sample variant

`atlas generate-data --variant oos --seed 7777` writes `datasets/evaluation/out_of_sample/`: a different universe (new ids, issuers, sectors, a 15-instrument and 45-instrument option), different archetype parameters (including a `BARBELL` archetype not in 7.7), 20 to 200 clients, different regime parameters and scenario timings. All tests of generalization (9.9) run on it.

### 7.11 Look-ahead and hidden-state isolation

- Facts reach agents only through `AgentView`, filtered by `available_session`.
- The hidden record (true regime, true ratings, scheduled-but-unannounced shocks) is excluded from every contract an agent sees. A test builds `AgentView` and asserts no hidden field is reachable.
- Test `tests/determinism/test_no_lookahead.py` perturbs events with `event_session > T` and asserts the ledger prefix up to the close of session `T` is byte-identical.

---
