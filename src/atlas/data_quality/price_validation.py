"""Quote price sanity and validity detection (Section 6.9)."""

from atlas.contracts.enums import PriceState
from atlas.domain.market import InstrumentQuote


def is_quote_price_sane(quote: InstrumentQuote) -> bool:
    """Return True iff quote has a consistent, strictly positive usable dirty price."""
    if quote.dirty_price is None or quote.dirty_price <= 0:
        return False
    if quote.clean_price is not None and quote.clean_price <= 0:
        return False
    return not (quote.clean_price is not None and quote.clean_price > quote.dirty_price)


def effective_price_state(
    quote: InstrumentQuote,
    *,
    session: int,
    stale_after_sessions: int,
    max_valuation_age_sessions: int,
) -> PriceState:
    """Determine effective PriceState combining quote state, sanity, and age (Section 6.9)."""
    if quote.price_state == PriceState.MISSING:
        return PriceState.MISSING
    if quote.price_state == PriceState.INVALID or not is_quote_price_sane(quote):
        return PriceState.INVALID
    age = max(0, session - quote.price_as_of_session)
    if age > max_valuation_age_sessions:
        return PriceState.STALE
    if quote.price_state == PriceState.STALE or age > stale_after_sessions:
        return PriceState.STALE
    return PriceState.FRESH
