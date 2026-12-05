"""Deterministic Decimal context and quantization helpers (Section 3.2)."""

from decimal import ROUND_HALF_EVEN, Context, Decimal, InvalidOperation

from atlas.core.errors import ContractViolation

DECIMAL_PRECISION: int = 40
ATLAS_CONTEXT: Context = Context(prec=DECIMAL_PRECISION, rounding=ROUND_HALF_EVEN)
PRICE_QUANT: Decimal = Decimal("0.000001")
RATE_QUANT: Decimal = Decimal("0.00000001")
INT_QUANT: Decimal = Decimal("1")

DecimalInput = Decimal | int | str


def to_decimal(value: DecimalInput) -> Decimal:
    """Convert an integer, string, or Decimal to a finite Decimal.

    Rejects floats and booleans to enforce Prohibition P1.
    """
    if isinstance(value, (bool, float)):
        raise ContractViolation(f"Decimal input must not be {type(value).__name__}: {value!r}")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        try:
            result = Decimal(value)
        except (InvalidOperation, ValueError) as exc:
            raise ContractViolation(f"Invalid decimal literal: {value!r}") from exc
    else:
        raise ContractViolation(f"Unsupported decimal input type: {type(value).__name__}")

    if not result.is_finite():
        raise ContractViolation(f"Non-finite Decimal is forbidden: {result!r}")
    return result


def _normalize_zero(value: Decimal, quantum: Decimal) -> Decimal:
    if value == 0:
        return ATLAS_CONTEXT.quantize(Decimal(0), quantum)
    return value


def q6(value: DecimalInput) -> Decimal:
    """Quantize a price value to 6 decimal places using ROUND_HALF_EVEN."""
    dec = to_decimal(value)
    try:
        quantized = ATLAS_CONTEXT.quantize(dec, PRICE_QUANT)
    except InvalidOperation as exc:
        raise ContractViolation(f"Cannot quantize {value!r} to 6 dp") from exc
    return _normalize_zero(quantized, PRICE_QUANT)


def q8(value: DecimalInput) -> Decimal:
    """Quantize a rate/yield value to 8 decimal places using ROUND_HALF_EVEN."""
    dec = to_decimal(value)
    try:
        quantized = ATLAS_CONTEXT.quantize(dec, RATE_QUANT)
    except InvalidOperation as exc:
        raise ContractViolation(f"Cannot quantize {value!r} to 8 dp") from exc
    return _normalize_zero(quantized, RATE_QUANT)


def quantize_int_half_even(value: DecimalInput) -> int:
    """Round a finite Decimal to the nearest integer using ROUND_HALF_EVEN."""
    dec = to_decimal(value)
    try:
        rounded = ATLAS_CONTEXT.quantize(dec, INT_QUANT)
    except InvalidOperation as exc:
        raise ContractViolation(f"Cannot round {value!r} to integer") from exc
    return int(rounded)
