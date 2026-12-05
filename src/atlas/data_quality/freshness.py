"""Market quote staleness and age classification (Section 6.9)."""

from collections.abc import Mapping

from atlas.contracts.enums import PriceState
from atlas.contracts.instruments import Instrument
from atlas.data_quality.price_validation import effective_price_state
from atlas.domain.market import InstrumentQuote
from atlas.domain.valuation import DEFAULT_STALE_AFTER_SESSIONS


def classify_quote_freshness(
    instrument: Instrument,
    quote: InstrumentQuote | None,
    *,
    session: int,
    stale_after_by_class: Mapping[str, int] | None = None,
    max_valuation_age_sessions: int = 20,
) -> tuple[PriceState, int]:
    """Return (effective PriceState, quote age in sessions) for an instrument."""
    if quote is None:
        return PriceState.MISSING, max_valuation_age_sessions + 1

    thresholds = (
        stale_after_by_class if stale_after_by_class is not None else DEFAULT_STALE_AFTER_SESSIONS
    )
    stale_after = thresholds.get(str(instrument.asset_class), max_valuation_age_sessions)
    age = max(0, session - quote.price_as_of_session)
    state = effective_price_state(
        quote,
        session=session,
        stale_after_sessions=stale_after,
        max_valuation_age_sessions=max_valuation_age_sessions,
    )
    return state, age
