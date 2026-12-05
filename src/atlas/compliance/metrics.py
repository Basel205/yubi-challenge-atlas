"""Exact integer valuation and exposure metrics for Compliance Gate and Sweep (6.2, 6.9)."""

from collections.abc import Mapping
from dataclasses import dataclass

from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.rules import RuleSetDef
from atlas.data_quality.valuation_policy import apply_valuation_policy
from atlas.domain.account import AccountState
from atlas.domain.market import InstrumentQuote, MarketSnapshot
from atlas.domain.valuation import ValuationSnapshot


@dataclass(frozen=True, slots=True)
class AccountMetrics:
    """Precomputed exact integer exposure and valuation quantities for one account state."""

    valuation: ValuationSnapshot
    session: int
    nav_paise: int
    nav_upper_paise: int
    quotes: dict[str, InstrumentQuote]
    position_values: dict[str, int]
    missing_price_ids: frozenset[str]
    growth_paise: int
    growth_unknown: bool
    issuer_exposure: dict[str, int]
    issuer_unknown: frozenset[str]
    sector_exposure: dict[str, int]
    sector_unknown: frozenset[str]
    instrument_exposure: dict[str, int]
    instrument_unknown: frozenset[str]
    lowrated_paise: int
    lowrated_unknown: bool
    illiquid_paise: int
    illiquid_unknown: bool
    liquid_paise: int
    liquid_unknown: bool
    durnum_paise_milli: int
    duration_unknown: bool


def compute_account_metrics(
    state: AccountState,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    ruleset: RuleSetDef,
    *,
    session: int,
    costs_config: Mapping[str, object] | None = None,
) -> AccountMetrics:
    """Compute all exact integer compliance measures for an account state (6.2)."""
    val_input = state
    if state.cash_paise < 0:
        val_input = state.clone()
        val_input.cash_paise = 0
    val_snap = apply_valuation_policy(
        val_input,
        book,
        snapshot,
        session=session,
        costs_config=costs_config,
    )
    quotes = {q.instrument_id: q for q in snapshot.quotes}
    pos_vals: dict[str, int] = {}
    missing_price_ids: set[str] = set()
    growth_paise = 0
    growth_unknown = False
    issuer_exp: dict[str, int] = {}
    issuer_unknown: set[str] = set()
    sector_exp: dict[str, int] = {}
    sector_unknown: set[str] = set()
    inst_exp: dict[str, int] = {}
    inst_unknown: set[str] = set()
    lowrated_paise = 0
    lowrated_unknown = False
    illiquid_paise = 0
    illiquid_unknown = False
    liquid_unknown = False
    durnum = 0
    duration_unknown = False

    low_thresh = ruleset.globals.lowrated_threshold_ord

    for pv in val_snap.positions:
        iid = pv.instrument_id
        inst = book[iid]
        v_i = pv.value_paise
        pos_vals[iid] = v_i
        is_missing = pv.price_missing_or_invalid
        if is_missing:
            missing_price_ids.add(iid)
            duration_unknown = True
            if inst.liquidity_tier <= 2:
                liquid_unknown = True

        q = quotes.get(iid)
        if q is None:
            duration_unknown = True
        else:
            durnum += v_i * q.mod_duration_milli

        if inst.is_growth:
            if is_missing:
                growth_unknown = True
            growth_paise += v_i

        if not inst.issuer_exempt:
            if is_missing:
                issuer_unknown.add(inst.issuer_id)
                sector_unknown.add(inst.sector)
            issuer_exp[inst.issuer_id] = issuer_exp.get(inst.issuer_id, 0) + v_i
            sector_exp[inst.sector] = sector_exp.get(inst.sector, 0) + v_i

        if not inst.instrument_exempt:
            if is_missing:
                inst_unknown.add(iid)
            inst_exp[iid] = v_i

        if inst.rating_applicable and not inst.instrument_exempt:
            rating_ord = (
                q.rating_ord if (q is not None and q.rating_available_session <= session) else None
            )
            if rating_ord is None:
                lowrated_unknown = True
            elif rating_ord >= low_thresh:
                if is_missing:
                    lowrated_unknown = True
                lowrated_paise += v_i

        if inst.liquidity_tier == 4:
            if is_missing:
                illiquid_unknown = True
            illiquid_paise += v_i

    neg_cash = state.cash_paise if state.cash_paise < 0 else 0
    return AccountMetrics(
        valuation=val_snap,
        session=session,
        nav_paise=val_snap.nav_paise + neg_cash,
        nav_upper_paise=val_snap.nav_upper_paise + neg_cash,
        quotes=quotes,
        position_values=pos_vals,
        missing_price_ids=frozenset(missing_price_ids),
        growth_paise=growth_paise,
        growth_unknown=growth_unknown,
        issuer_exposure=issuer_exp,
        issuer_unknown=frozenset(issuer_unknown),
        sector_exposure=sector_exp,
        sector_unknown=frozenset(sector_unknown),
        instrument_exposure=inst_exp,
        instrument_unknown=frozenset(inst_unknown),
        lowrated_paise=lowrated_paise,
        lowrated_unknown=lowrated_unknown,
        illiquid_paise=illiquid_paise,
        illiquid_unknown=illiquid_unknown,
        liquid_paise=val_snap.liquid_paise,
        liquid_unknown=liquid_unknown,
        durnum_paise_milli=durnum,
        duration_unknown=duration_unknown,
    )
