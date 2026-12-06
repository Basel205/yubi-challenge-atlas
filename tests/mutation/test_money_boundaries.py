"""Exact arithmetic of ``core/money.py`` at its boundaries.

Written to kill mutants of ``core/money.py``: a denominator of exactly 1, numerators of -1, 0
and 1, a remainder below one half with an odd quotient, a zero or negative haircut, a full
haircut, a NAV of 1 paisa, and zero or fractional prices and quantities.
"""

from dataclasses import dataclass
from decimal import Decimal

import pytest

from atlas.core.errors import ContractViolation
from atlas.core.money import (
    PAISE_PER_CRORE,
    PAISE_PER_RUPEE,
    haircut_value,
    half_even_div,
    mul_div_floor,
    paise_to_rupees_str,
    position_value,
    ratio_exceeds_bps,
)


@dataclass(frozen=True)
class _Inst:
    asset_class: str
    face_value_paise: int


BOND = _Inst("GSEC", 10_000)
FUND = _Inst("DEBT_FUND", 0)


def test_one_crore_is_ten_million_rupees() -> None:
    assert PAISE_PER_CRORE == 10_000_000 * PAISE_PER_RUPEE


@pytest.mark.parametrize(
    ("num", "denom", "expected"),
    [
        (1, 1, 1),
        (-1, 1, -1),
        (0, 1, 0),
        (-3, 1, -3),
        (4, 3, 1),  # odd quotient, remainder below one half: no rounding up
        (-4, 3, -1),
        (3, 2, 2),  # exact half, odd quotient: rounds to even
        (5, 2, 2),  # exact half, even quotient: stays
        (-3, 2, -2),
        (1, 3, 0),
        (-1, 3, 0),
    ],
)
def test_half_even_div(num: int, denom: int, expected: int) -> None:
    assert half_even_div(num, denom) == expected


@pytest.mark.parametrize("denom", [0, -1])
def test_non_positive_denominators_are_rejected(denom: int) -> None:
    with pytest.raises(ContractViolation):
        half_even_div(1, denom)
    with pytest.raises(ContractViolation):
        mul_div_floor(1, 1, denom)


def test_mul_div_floor_accepts_a_denominator_of_one() -> None:
    assert mul_div_floor(3, 1, 1) == 3
    assert mul_div_floor(-3, 1, 2) == -2


@pytest.mark.parametrize(
    ("paise", "text"),
    [(0, "0.00"), (1, "0.01"), (-1, "-0.01"), (-100, "-1.00"), (12345, "123.45")],
)
def test_paise_to_rupees_str(paise: int, text: str) -> None:
    assert paise_to_rupees_str(paise) == text


def test_haircut_boundaries() -> None:
    assert haircut_value(0, 0) == 0
    assert haircut_value(0, 200) == 0
    assert haircut_value(100, 0) == 100
    assert haircut_value(100, 10_000) == 0
    assert haircut_value(101, 200) == 98  # floor(98.98)
    for bad in (-1, 10_001):
        with pytest.raises(ContractViolation):
            haircut_value(100, bad)
    with pytest.raises(ContractViolation):
        haircut_value(-1, 0)


def test_ratio_exceeds_bps_at_tiny_and_zero_nav() -> None:
    # NAV of 1 paisa uses the ratio: 1 paisa is exactly 100 % of it.
    assert ratio_exceeds_bps(1, 1, 10_000) is False
    assert ratio_exceeds_bps(2, 1, 10_000) is True
    # NAV of zero or below: any positive exposure breaches.
    assert ratio_exceeds_bps(1, 0, 10_000) is True
    assert ratio_exceeds_bps(0, 0, 10_000) is False
    assert ratio_exceeds_bps(1, -5, 10_000) is True
    assert ratio_exceeds_bps(0, -5, 10_000) is False


def test_position_value_at_zero_and_fractional_inputs() -> None:
    assert position_value(BOND, 0, Decimal("101.5")) == 0
    assert position_value(BOND, 3, Decimal(0)) == 0
    assert position_value(FUND, 3, Decimal("0.5")) == 2  # 1.5 rounds half to even
    assert position_value(FUND, 1, Decimal("0.5")) == 0
    assert position_value(BOND, 1, Decimal("0.5")) == 50
    with pytest.raises(ContractViolation):
        position_value(BOND, -1, Decimal(1))
    with pytest.raises(ContractViolation):
        position_value(BOND, 1, Decimal("-0.000001"))


def test_per_100_face_needs_a_positive_face_value() -> None:
    assert position_value(_Inst("GSEC", 1), 100, Decimal(1)) == 1
    with pytest.raises(ContractViolation):
        position_value(_Inst("GSEC", 0), 1, Decimal(1))
    with pytest.raises(ContractViolation):
        position_value(_Inst("GSEC", -1), 1, Decimal(1))
