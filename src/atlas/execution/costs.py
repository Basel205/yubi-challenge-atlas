"""Exact execution price, FD premature penalty, fee, and settlement calculations (8.5)."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from atlas.compliance.engine import DEFAULT_FEE_BPS, DEFAULT_SETTLEMENT_LAG
from atlas.contracts.enums import AssetClass, Side
from atlas.contracts.instruments import Instrument
from atlas.core.decimal_ctx import q6
from atlas.core.errors import ContractViolation
from atlas.core.money import bps_of_half_even, position_value
from atlas.domain.market import InstrumentQuote
from atlas.pricing.fd import fd_premature_penalty


@dataclass(frozen=True, slots=True)
class LegCostBreakdown:
    """Exact monetary breakdown of a single executed leg (Sections 8.2, 8.5)."""

    exec_price: Decimal
    gross_paise: int
    penalty_paise: int
    fee_paise: int
    net_paise: int
    settlement_due_session: int


def _fee_for_class(asset_class: AssetClass, costs_config: Mapping[str, object] | None) -> int:
    if costs_config is not None and isinstance(costs_config.get("fee_bps"), Mapping):
        raw = costs_config["fee_bps"]
        assert isinstance(raw, Mapping)
        if asset_class.value in raw:
            return int(str(raw[asset_class.value]))
    return DEFAULT_FEE_BPS[asset_class]


def _lag_for_class(asset_class: AssetClass, costs_config: Mapping[str, object] | None) -> int:
    if costs_config is not None and isinstance(
        costs_config.get("settlement_lag_sessions"), Mapping
    ):
        raw = costs_config["settlement_lag_sessions"]
        assert isinstance(raw, Mapping)
        if asset_class.value in raw:
            return int(str(raw[asset_class.value]))
    return DEFAULT_SETTLEMENT_LAG[asset_class]


def compute_leg_cost(
    *,
    instrument: Instrument,
    quote: InstrumentQuote,
    side: Side,
    quantity: int,
    session: int,
    session_date: date,
    costs_config: Mapping[str, object] | None = None,
) -> LegCostBreakdown:
    """Compute execution price, gross, penalty, fee, net, and settlement session (8.5)."""
    if quote.dirty_price is None or quote.dirty_price <= 0:
        raise ContractViolation(
            f"Cannot compute execution price for {instrument.instrument_id} without dirty_price"
        )
    hs = quote.half_spread_bps
    if side == Side.BUY:
        exec_price = q6(quote.dirty_price * Decimal(10_000 + hs) / Decimal(10_000))
        gross = position_value(instrument, quantity, exec_price)
        penalty = 0
        fee = bps_of_half_even(gross, _fee_for_class(instrument.asset_class, costs_config))
        net = gross + fee
    else:
        exec_price = q6(quote.dirty_price * Decimal(10_000 - hs) / Decimal(10_000))
        gross = position_value(instrument, quantity, exec_price)
        if (
            instrument.asset_class == AssetClass.FD
            and instrument.fd_premature_penalty_bps is not None
            and instrument.maturity_date is not None
            and session_date < instrument.maturity_date
        ):
            penalty, after_penalty = fd_premature_penalty(
                gross, instrument.fd_premature_penalty_bps
            )
        else:
            penalty = 0
            after_penalty = gross
        fee = bps_of_half_even(after_penalty, _fee_for_class(instrument.asset_class, costs_config))
        net = max(0, after_penalty - fee)

    due = session + _lag_for_class(instrument.asset_class, costs_config)
    return LegCostBreakdown(
        exec_price=exec_price,
        gross_paise=gross,
        penalty_paise=penalty,
        fee_paise=fee,
        net_paise=net,
        settlement_due_session=due,
    )
