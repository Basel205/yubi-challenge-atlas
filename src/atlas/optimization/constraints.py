"""Account eligibility filtering and linear portfolio constraints for optimization (8.7)."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from atlas.compliance.ruleset import effective_rule_limit, rule_enabled
from atlas.contracts.enums import AssetClass, InstrumentStatus, PriceState
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.rules import RuleSetDef
from atlas.domain.account import AccountState
from atlas.domain.market import MarketSnapshot
from atlas.domain.valuation import DEFAULT_LIQUID_HAIRCUT_BPS


@dataclass(frozen=True, slots=True)
class EligibleUniverse:
    """Indices and metadata of eligible tradable instruments for one account."""

    instrument_ids: tuple[str, ...]
    scenario_indices: tuple[int, ...]
    asset_classes: tuple[AssetClass, ...]
    issuer_ids: tuple[str, ...]
    sectors: tuple[str, ...]
    issuer_exempt: tuple[bool, ...]
    instrument_exempt: tuple[bool, ...]
    is_growth: tuple[bool, ...]
    is_lowrated: tuple[bool, ...]
    is_illiquid: tuple[bool, ...]
    liquidity_tiers: tuple[int, ...]
    durations_years: tuple[float, ...]
    round_trip_costs: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class OptimizationConstraints:
    """Tightened linear portfolio bounds aligned with compliance rules (8.7)."""

    universe: EligibleUniverse
    current_weights: list[float]
    max_instrument_w: list[float]
    issuer_caps: dict[str, float]
    sector_caps: dict[str, float]
    max_growth_w: float | None
    max_lowrated_w: float | None
    max_illiquid_w: float | None
    min_liquid_w: float
    liquid_coeffs: list[float]
    max_duration_years: float | None


def build_constraints(
    *,
    account: AccountState,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    ruleset: RuleSetDef,
    scenario_instrument_ids: tuple[str, ...],
    session: int,
    session_date: date,
    nav_paise: int,
    costs_config: Mapping[str, object] | None = None,
    optimizer_cfg: Mapping[str, object] | None = None,
) -> OptimizationConstraints:
    """Filter eligible instruments and assemble margin-tightened linear constraints."""
    prof = account.profile
    quotes = {q.instrument_id: q for q in snapshot.quotes}
    scen_idx_by_id = {iid: idx for idx, iid in enumerate(scenario_instrument_ids)}

    safety_bps = (
        int(str(optimizer_cfg.get("safety_margin_bps_of_limit", 100)))
        if optimizer_cfg is not None
        else 100
    )
    cap_scale = max(0.5, 1.0 - float(safety_bps) / 10_000.0)
    floor_scale = min(1.5, 1.0 + float(safety_bps) / 10_000.0)

    r08_def = rule_enabled(ruleset, "R08")
    r09_def = rule_enabled(ruleset, "R09")
    min_rating_ord = effective_rule_limit(r08_def, prof, ruleset) if r08_def else None
    max_tenor_mo = effective_rule_limit(r09_def, prof, ruleset) if r09_def else None

    def enabled_limit(rule_id: str) -> int | None:
        rule = rule_enabled(ruleset, rule_id)
        return effective_rule_limit(rule, prof, ruleset) if rule is not None else None

    r11 = enabled_limit("R11")
    r12 = enabled_limit("R12")
    r13 = enabled_limit("R13")
    r14 = enabled_limit("R14")
    r15 = enabled_limit("R15")
    r16 = enabled_limit("R16")
    r18 = enabled_limit("R18")
    r20 = enabled_limit("R20")

    low_thresh = ruleset.globals.lowrated_threshold_ord
    permitted = set(prof.permitted_asset_classes)
    excl_iss = set(prof.excluded_issuers)
    excl_sec = set(prof.excluded_sectors)

    raw_fees = costs_config.get("fee_bps") if costs_config is not None else None
    default_fee_bps = {
        "GSEC": 3,
        "TBILL": 2,
        "CORP_BOND": 15,
        "NCD": 20,
        "FD": 0,
        "DEBT_FUND": 10,
        "LIQUID_FUND": 0,
        "EQUITY": 12,
        "GOLD": 12,
    }
    fee_map = (
        {str(k): int(str(v)) for k, v in raw_fees.items()}
        if isinstance(raw_fees, Mapping)
        else default_fee_bps
    )
    raw_hc = costs_config.get("liquid_haircut_bps") if costs_config is not None else None
    hc_map = (
        {int(str(k)): int(str(v)) for k, v in raw_hc.items()}
        if isinstance(raw_hc, Mapping)
        else dict(DEFAULT_LIQUID_HAIRCUT_BPS)
    )

    e_ids: list[str] = []
    e_sidx: list[int] = []
    e_ac: list[AssetClass] = []
    e_iss: list[str] = []
    e_sec: list[str] = []
    e_iex: list[bool] = []
    e_xex: list[bool] = []
    e_grw: list[bool] = []
    e_low: list[bool] = []
    e_ill: list[bool] = []
    e_tier: list[int] = []
    e_dur: list[float] = []
    e_cost: list[float] = []
    max_w: list[float] = []
    liq_coeff: list[float] = []

    for iid in book.ids():
        if book.is_quarantined(iid) or iid not in scen_idx_by_id:
            continue
        inst = book[iid]
        q = quotes.get(iid)
        if (
            q is None
            or q.status != InstrumentStatus.ACTIVE
            or q.price_state != PriceState.FRESH
            or q.dirty_price is None
            or q.dirty_price <= 0
        ):
            continue
        if inst.asset_class not in permitted:
            continue
        if inst.issuer_id in excl_iss or inst.sector in excl_sec:
            continue
        if inst.risk_level > prof.risk_tier:
            continue
        if inst.rating_applicable and min_rating_ord is not None:
            r_ord = q.rating_ord if q.rating_available_session <= session else None
            if r_ord is None or r_ord > min_rating_ord:
                continue
        if max_tenor_mo is not None and inst.maturity_date is not None:
            rem_days = (inst.maturity_date - session_date).days
            if rem_days > 0 and rem_days * 12 > max_tenor_mo * 365:
                continue

        r_ord_eff = (
            q.rating_ord
            if (inst.rating_applicable and q.rating_available_session <= session)
            else None
        )
        is_low = bool(
            inst.rating_applicable
            and not inst.instrument_exempt
            and r_ord_eff is not None
            and r_ord_eff >= low_thresh
        )
        fee_b = fee_map.get(inst.asset_class.value, 10)
        rt_cost = float(q.half_spread_bps + fee_b) / 10_000.0
        w_lim = 1.0
        if not inst.instrument_exempt and r14 is not None:
            w_lim = min(1.0, (float(r14) / 10_000.0) * cap_scale)

        tier = inst.liquidity_tier
        l_c = (1.0 - float(hc_map.get(tier, 0)) / 10_000.0) if tier <= 2 else 0.0

        e_ids.append(iid)
        e_sidx.append(scen_idx_by_id[iid])
        e_ac.append(inst.asset_class)
        e_iss.append(inst.issuer_id)
        e_sec.append(inst.sector)
        e_iex.append(inst.issuer_exempt)
        e_xex.append(inst.instrument_exempt)
        e_grw.append(inst.is_growth)
        e_low.append(is_low)
        e_ill.append(tier == 4)
        e_tier.append(tier)
        e_dur.append(float(q.mod_duration_milli) / 1000.0)
        e_cost.append(rt_cost)
        max_w.append(w_lim)
        liq_coeff.append(l_c)

    # Current holdings weight vector across eligible instruments
    cur_w: list[float] = []
    if nav_paise > 0:
        from atlas.core.money import position_value

        for iid in e_ids:
            pos = account.positions.get(iid)
            q = quotes.get(iid)
            if pos is not None and q is not None and q.dirty_price is not None:
                v_i = position_value(book[iid], pos.quantity, q.dirty_price)
                cur_w.append(float(v_i) / float(nav_paise))
            else:
                cur_w.append(0.0)
    else:
        cur_w = [0.0 for _ in e_ids]

    issuer_caps: dict[str, float] = {}
    if r12 is not None:
        val_iss = min(1.0, (float(r12) / 10_000.0) * cap_scale)
        for iss, is_ex in zip(e_iss, e_iex, strict=True):
            if not is_ex:
                issuer_caps[iss] = val_iss

    sector_caps: dict[str, float] = {}
    if r13 is not None:
        val_sec = min(1.0, (float(r13) / 10_000.0) * cap_scale)
        for sec, is_ex in zip(e_sec, e_iex, strict=True):
            if not is_ex:
                sector_caps[sec] = val_sec

    cov = prof.liquidity_coverage_sessions
    obl_paise = sum(
        w.amount_paise
        for w in prof.scheduled_withdrawals
        if w.available_session <= session < w.session <= session + cov
    )
    obl_frac = float(obl_paise) / float(nav_paise) if nav_paise > 0 else 0.0
    base_liq = float(r16) / 10_000.0 if r16 is not None else 0.0
    min_liq_w = (
        min(1.0, max(base_liq, obl_frac) * floor_scale) if max(base_liq, obl_frac) > 0 else 0.0
    )

    return OptimizationConstraints(
        universe=EligibleUniverse(
            instrument_ids=tuple(e_ids),
            scenario_indices=tuple(e_sidx),
            asset_classes=tuple(e_ac),
            issuer_ids=tuple(e_iss),
            sectors=tuple(e_sec),
            issuer_exempt=tuple(e_iex),
            instrument_exempt=tuple(e_xex),
            is_growth=tuple(e_grw),
            is_lowrated=tuple(e_low),
            is_illiquid=tuple(e_ill),
            liquidity_tiers=tuple(e_tier),
            durations_years=tuple(e_dur),
            round_trip_costs=tuple(e_cost),
        ),
        current_weights=cur_w,
        max_instrument_w=max_w,
        issuer_caps=issuer_caps,
        sector_caps=sector_caps,
        max_growth_w=(min(1.0, (float(r11) / 10_000.0) * cap_scale) if r11 is not None else None),
        max_lowrated_w=(min(1.0, (float(r15) / 10_000.0) * cap_scale) if r15 is not None else None),
        max_illiquid_w=(min(1.0, (float(r18) / 10_000.0) * cap_scale) if r18 is not None else None),
        min_liquid_w=min_liq_w,
        liquid_coeffs=liq_coeff,
        max_duration_years=((float(r20) / 1000.0) * cap_scale if r20 is not None else None),
    )
