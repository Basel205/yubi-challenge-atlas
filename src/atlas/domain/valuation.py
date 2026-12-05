"""Deterministic account valuation policy (Sections 6.2, 6.9, 8.8, and 19.1)."""

from collections.abc import Mapping

from pydantic import Field

from atlas.contracts.base import AtlasBool, AtlasInt, Frozen, NonEmptyStr
from atlas.contracts.enums import PriceState
from atlas.contracts.instruments import InstrumentBook
from atlas.core.money import haircut_value, position_value
from atlas.domain.account import AccountState
from atlas.domain.market import MarketSnapshot

DEFAULT_LIQUID_HAIRCUT_BPS: dict[int, int] = {1: 0, 2: 200}
DEFAULT_STALE_AFTER_SESSIONS: dict[str, int] = {
    "GSEC": 1,
    "TBILL": 1,
    "CORP_BOND": 5,
    "NCD": 5,
    "DEBT_FUND": 1,
    "LIQUID_FUND": 1,
    "EQUITY": 1,
    "GOLD": 1,
}


class PositionValuation(Frozen):
    """Per-position mark-to-market breakdown (Sections 6.9 and 8.2)."""

    instrument_id: NonEmptyStr
    quantity: AtlasInt = Field(ge=0)
    gross_value_paise: AtlasInt = Field(ge=0)
    markdown_paise: AtlasInt = Field(ge=0)
    value_paise: AtlasInt = Field(ge=0)
    carrying_value_paise_after: AtlasInt = Field(ge=0)
    price_uncertain: AtlasBool
    price_missing_or_invalid: AtlasBool


class ValuationSnapshot(Frozen):
    """Account valuation output following Section 6.2, 6.9, and 8.8."""

    account_id: NonEmptyStr
    session: AtlasInt = Field(ge=0)
    cash_paise: AtlasInt = Field(ge=0)
    holdings_value_paise: AtlasInt = Field(ge=0)
    receivables_paise: AtlasInt = Field(ge=0)
    nav_paise: AtlasInt
    nav_upper_paise: AtlasInt
    liquid_paise: AtlasInt = Field(ge=0)
    markdown_total_paise: AtlasInt = Field(ge=0)
    valuation_uncertain: AtlasBool
    positions: tuple[PositionValuation, ...]
    missing_price_instruments: tuple[NonEmptyStr, ...]
    stale_instruments: tuple[NonEmptyStr, ...]

    def position_map(self) -> dict[str, PositionValuation]:
        """Return mapping instrument_id -> PositionValuation."""
        return {p.instrument_id: p for p in self.positions}


def value_account(
    state: AccountState,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    *,
    session: int,
    liquid_haircut_bps: Mapping[int, int] | None = None,
    stale_after_sessions: Mapping[str, int] | None = None,
    max_valuation_age_sessions: int = 20,
    stale_markdown_bps_per_session: int = 10,
    stale_markdown_cap_bps: int = 300,
) -> ValuationSnapshot:
    """Value an account at the given session under the Section 6.9 data-quality policy."""
    haircuts = liquid_haircut_bps if liquid_haircut_bps is not None else DEFAULT_LIQUID_HAIRCUT_BPS
    stale_thresholds = (
        stale_after_sessions if stale_after_sessions is not None else DEFAULT_STALE_AFTER_SESSIONS
    )
    quotes_by_id = {q.instrument_id: q for q in snapshot.quotes}

    pos_vals: list[PositionValuation] = []
    missing_ids: list[str] = []
    stale_ids: list[str] = []
    holdings_total = 0
    liquid_holdings = 0
    markdown_total = 0
    any_uncertain = False

    for inst_id in sorted(state.positions):
        pos = state.positions[inst_id]
        eff_qty = max(0, pos.quantity)
        inst = book[inst_id]
        quote = quotes_by_id.get(inst_id)

        age = (
            max(0, session - quote.price_as_of_session)
            if quote is not None
            else max_valuation_age_sessions + 1
        )
        stale_after = stale_thresholds.get(str(inst.asset_class), max_valuation_age_sessions)

        if (
            quote is None
            or quote.price_state in (PriceState.MISSING, PriceState.INVALID)
            or quote.dirty_price is None
            or age > max_valuation_age_sessions
        ):
            base_val = max(0, pos.carrying_value_paise)
            val = haircut_value(base_val, stale_markdown_cap_bps)
            markdown = base_val - val
            uncertain = True
            missing_flag = True
            missing_ids.append(inst_id)
        elif quote.price_state == PriceState.STALE or age > stale_after:
            base_val = position_value(inst, eff_qty, quote.dirty_price)
            stale_sessions = max(1, age - stale_after) if age > stale_after else max(1, age)
            md_bps = min(
                stale_markdown_cap_bps,
                stale_markdown_bps_per_session * stale_sessions,
            )
            val = haircut_value(base_val, md_bps)
            markdown = base_val - val
            uncertain = True
            missing_flag = False
            stale_ids.append(inst_id)
        else:
            base_val = position_value(inst, eff_qty, quote.dirty_price)
            val = base_val
            markdown = 0
            uncertain = False
            missing_flag = False

        if uncertain:
            any_uncertain = True
        holdings_total += val
        markdown_total += markdown

        if inst.liquidity_tier <= 2:
            hc_bps = haircuts.get(inst.liquidity_tier, 0)
            liquid_holdings += haircut_value(val, hc_bps)

        pos_vals.append(
            PositionValuation(
                instrument_id=inst_id,
                quantity=eff_qty,
                gross_value_paise=base_val,
                markdown_paise=markdown,
                value_paise=val,
                carrying_value_paise_after=val,
                price_uncertain=uncertain,
                price_missing_or_invalid=missing_flag,
            )
        )

    recv_total = sum(r.amount_paise for r in state.receivables)
    nav = state.cash_paise + holdings_total + recv_total
    nav_upper = nav + markdown_total
    liquid = max(0, state.cash_paise) + liquid_holdings

    return ValuationSnapshot(
        account_id=state.account_id,
        session=session,
        cash_paise=state.cash_paise,
        holdings_value_paise=holdings_total,
        receivables_paise=recv_total,
        nav_paise=nav,
        nav_upper_paise=nav_upper,
        liquid_paise=liquid,
        markdown_total_paise=markdown_total,
        valuation_uncertain=any_uncertain,
        positions=tuple(pos_vals),
        missing_price_instruments=tuple(missing_ids),
        stale_instruments=tuple(stale_ids),
    )
