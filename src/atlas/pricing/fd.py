"""Fixed deposit receipt valuation and premature closure penalty (Sections 5.2, 7.4, 8.5)."""

from datetime import date
from decimal import Decimal

from atlas.contracts.instruments import Instrument
from atlas.core.decimal_ctx import ATLAS_CONTEXT, q6
from atlas.core.errors import ContractViolation
from atlas.core.money import BPS_DENOM, half_even_mul_div


def fd_dirty_price(instrument: Instrument, valuation_date: date) -> Decimal:
    """Compute FD accreted value per 100 face: 100 * (1 + fd_rate * days_since_issue / 365)."""
    if instrument.issue_date is None or instrument.fd_rate is None:
        raise ContractViolation(
            f"FD instrument {instrument.instrument_id} requires issue_date and fd_rate"
        )
    days_since_issue = max(0, (valuation_date - instrument.issue_date).days)
    if instrument.maturity_date is not None and valuation_date > instrument.maturity_date:
        days_since_issue = max(0, (instrument.maturity_date - instrument.issue_date).days)
    frac = ATLAS_CONTEXT.divide(Decimal(days_since_issue), Decimal(365))
    factor = ATLAS_CONTEXT.add(Decimal(1), ATLAS_CONTEXT.multiply(instrument.fd_rate, frac))
    return q6(ATLAS_CONTEXT.multiply(Decimal(100), factor))


def fd_premature_penalty(gross_paise: int, penalty_bps: int | None) -> tuple[int, int]:
    """Compute (penalty_paise, after_penalty_paise) per Section 8.5."""
    if penalty_bps is None or penalty_bps == 0:
        return 0, gross_paise
    after_penalty = half_even_mul_div(gross_paise, BPS_DENOM - penalty_bps, BPS_DENOM)
    penalty = gross_paise - after_penalty
    return penalty, after_penalty
