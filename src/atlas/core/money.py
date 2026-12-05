"""Exact integer monetary, basis-point, and position-valuation arithmetic (Sections 3.2, 6.2)."""

from decimal import Decimal
from typing import Final, Protocol

from atlas.core.decimal_ctx import ATLAS_CONTEXT, DecimalInput, quantize_int_half_even, to_decimal
from atlas.core.errors import ContractViolation

BPS_DENOM: Final[int] = 10_000
PAISE_PER_RUPEE: Final[int] = 100
PAISE_PER_CRORE: Final[int] = 1_000_000_000

PER_100_FACE_CLASSES: Final[frozenset[str]] = frozenset({"GSEC", "TBILL", "CORP_BOND", "NCD", "FD"})
PER_UNIT_PAISE_CLASSES: Final[frozenset[str]] = frozenset(
    {"DEBT_FUND", "LIQUID_FUND", "EQUITY", "GOLD"}
)


class PositionInstrument(Protocol):
    """Structural interface required by position_value."""

    @property
    def asset_class(self) -> str: ...

    @property
    def face_value_paise(self) -> int: ...


def _require_strict_int(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContractViolation(f"{name} must be an int, got {type(value).__name__}")
    return value


def half_even_div(numerator: int, denominator: int) -> int:
    """Divide numerator by positive denominator with exact round-half-to-even."""
    num = _require_strict_int(numerator, "numerator")
    denom = _require_strict_int(denominator, "denominator")
    if denom <= 0:
        raise ContractViolation(f"denominator must be positive, got {denom}")

    sign = -1 if num < 0 else 1
    quotient, remainder = divmod(abs(num), denom)
    twice_remainder = 2 * remainder
    if twice_remainder > denom or (twice_remainder == denom and (quotient & 1) == 1):
        quotient += 1
    return 0 if quotient == 0 else sign * quotient


def half_even_mul_div(a: int, b: int, denominator: int) -> int:
    """Compute (a * b) / denominator with exact round-half-to-even."""
    left = _require_strict_int(a, "a")
    right = _require_strict_int(b, "b")
    return half_even_div(left * right, denominator)


def mul_div_floor(a: int, b: int, denominator: int) -> int:
    """Compute floor((a * b) / denominator) using exact integer division."""
    left = _require_strict_int(a, "a")
    right = _require_strict_int(b, "b")
    denom = _require_strict_int(denominator, "denominator")
    if denom <= 0:
        raise ContractViolation(f"denominator must be positive, got {denom}")
    return (left * right) // denom


def rupees_to_paise(rupees: DecimalInput) -> int:
    """Convert a rupee amount to exact integer paise (ROUND_HALF_EVEN)."""
    dec = to_decimal(rupees)
    return quantize_int_half_even(ATLAS_CONTEXT.multiply(dec, Decimal(PAISE_PER_RUPEE)))


def paise_to_rupees_str(paise: int) -> str:
    """Format integer paise as an exact decimal rupee string with 2 decimal places."""
    p = _require_strict_int(paise, "paise")
    sign = "-" if p < 0 else ""
    whole, frac = divmod(abs(p), PAISE_PER_RUPEE)
    return f"{sign}{whole}.{frac:02d}"


def bps_of_half_even(amount_paise: int, bps: int) -> int:
    """Compute round_half_even(amount_paise * bps / 10_000)."""
    return half_even_mul_div(amount_paise, bps, BPS_DENOM)


def bps_of_floor(amount_paise: int, bps: int) -> int:
    """Compute floor(amount_paise * bps / 10_000)."""
    return mul_div_floor(amount_paise, bps, BPS_DENOM)


def haircut_value(value_paise: int, haircut_bps: int) -> int:
    """Compute floor(V_i * (10000 - haircut_bps) / 10000) per Section 6.2."""
    val = _require_strict_int(value_paise, "value_paise")
    hc = _require_strict_int(haircut_bps, "haircut_bps")
    if val < 0:
        raise ContractViolation(f"value_paise must be non-negative, got {val}")
    if hc < 0 or hc > BPS_DENOM:
        raise ContractViolation(f"haircut_bps must be in [0, 10000], got {hc}")
    return mul_div_floor(val, BPS_DENOM - hc, BPS_DENOM)


def ratio_exceeds_bps(exposure_paise: int, nav_paise: int, limit_bps: int) -> bool:
    """Exact upper-bound ratio check without division (Sections 3.2 and 6.2).

    Returns True iff exposure breaches limit_bps * nav_paise.
    When nav_paise <= 0, breaches iff exposure_paise > 0.
    """
    exposure = _require_strict_int(exposure_paise, "exposure_paise")
    nav = _require_strict_int(nav_paise, "nav_paise")
    limit = _require_strict_int(limit_bps, "limit_bps")
    if nav <= 0:
        return exposure > 0
    return BPS_DENOM * exposure > limit * nav


def duration_years_to_milli(years: DecimalInput) -> int:
    """Convert modified duration in years to integer milli-years (Section 3.2)."""
    dec = to_decimal(years)
    return quantize_int_half_even(ATLAS_CONTEXT.multiply(dec, Decimal(1000)))


def position_value(instrument: PositionInstrument, quantity: int, dirty_price: Decimal) -> int:
    """Compute exact position value in integer paise with a single half-even rounding.

    Implements Section 3.2, 5.1, 5.2, and 6.2:
    - PER_100_FACE (GSEC, TBILL, CORP_BOND, NCD, FD):
      round_half_even(quantity * face_value_paise * dirty_price / 100)
    - PER_UNIT_PAISE (DEBT_FUND, LIQUID_FUND, EQUITY, GOLD):
      round_half_even(quantity * dirty_price)
    """
    qty = _require_strict_int(quantity, "quantity")
    if qty < 0:
        raise ContractViolation(f"quantity must be non-negative, got {qty}")

    if not isinstance(dirty_price, Decimal):
        raise ContractViolation(f"dirty_price must be a Decimal, got {type(dirty_price).__name__}")
    if not dirty_price.is_finite() or dirty_price < 0:
        raise ContractViolation(f"dirty_price must be finite and non-negative, got {dirty_price!r}")

    asset_cls = str(instrument.asset_class)
    face_value = _require_strict_int(instrument.face_value_paise, "face_value_paise")

    if asset_cls in PER_100_FACE_CLASSES:
        if face_value <= 0:
            raise ContractViolation(
                f"PER_100_FACE asset class {asset_cls} requires positive face_value_paise, "
                f"got {face_value}"
            )
        gross = ATLAS_CONTEXT.multiply(
            ATLAS_CONTEXT.multiply(Decimal(qty), Decimal(face_value)),
            dirty_price,
        )
        exact = ATLAS_CONTEXT.divide(gross, Decimal(100))
        return quantize_int_half_even(exact)

    if asset_cls in PER_UNIT_PAISE_CLASSES:
        if face_value != 0:
            raise ContractViolation(
                f"PER_UNIT_PAISE asset class {asset_cls} requires face_value_paise == 0, "
                f"got {face_value}"
            )
        exact = ATLAS_CONTEXT.multiply(Decimal(qty), dirty_price)
        return quantize_int_half_even(exact)

    raise ContractViolation(f"Unknown asset class for valuation: {asset_cls!r}")
