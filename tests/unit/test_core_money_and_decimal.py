"""Unit tests for core.decimal_ctx and core.money."""

from decimal import Decimal

import pytest

from atlas.contracts import Instrument
from atlas.core import (
    ContractViolation,
    bps_of_floor,
    bps_of_half_even,
    duration_years_to_milli,
    haircut_value,
    half_even_div,
    half_even_mul_div,
    mul_div_floor,
    paise_to_rupees_str,
    position_value,
    q6,
    q8,
    ratio_exceeds_bps,
    rupees_to_paise,
    to_decimal,
)


@pytest.mark.unit
def test_decimal_quantization_half_even_and_zero_sign() -> None:
    assert q6("100.1234565") == Decimal("100.123456")
    assert q6("100.1234575") == Decimal("100.123458")
    assert q8("0.071250005") == Decimal("0.07125000")
    assert q8("0.071250015") == Decimal("0.07125002")

    neg_zero = q6("-0.0000001")
    assert neg_zero == Decimal("0.000000")
    assert not neg_zero.is_signed()


@pytest.mark.unit
@pytest.mark.parametrize("bad", [1.5, True, False, "nan", Decimal("NaN"), Decimal("Infinity")])
def test_to_decimal_rejects_floats_bools_and_non_finite(bad: object) -> None:
    with pytest.raises(ContractViolation):
        to_decimal(bad)  # type: ignore[arg-type]


@pytest.mark.unit
def test_half_even_div_ties_and_signs() -> None:
    assert half_even_div(5, 2) == 2
    assert half_even_div(7, 2) == 4
    assert half_even_div(-5, 2) == -2
    assert half_even_div(-7, 2) == -4
    assert half_even_div(1, 2) == 0
    assert half_even_div(-1, 2) == 0
    assert half_even_mul_div(3, 5, 2) == 8
    assert mul_div_floor(3, 5, 2) == 7

    with pytest.raises(ContractViolation):
        half_even_div(10, 0)
    with pytest.raises(ContractViolation):
        half_even_div(10, -2)
    with pytest.raises(ContractViolation):
        half_even_div(True, 2)


@pytest.mark.unit
def test_bps_haircut_ratio_and_conversions() -> None:
    assert rupees_to_paise("123.45") == 12_345
    assert paise_to_rupees_str(12_345) == "123.45"
    assert paise_to_rupees_str(-5) == "-0.05"
    assert bps_of_half_even(10_005, 5000) == 5_002
    assert bps_of_floor(10_005, 5000) == 5_002
    assert haircut_value(10_000, 200) == 9_800
    assert duration_years_to_milli("4.1235") == 4124

    with pytest.raises(ContractViolation):
        haircut_value(-1, 200)
    with pytest.raises(ContractViolation):
        haircut_value(10_000, 10_001)
    with pytest.raises(ContractViolation):
        mul_div_floor(10, 2, 0)

    # Exact ratio comparison without division
    assert not ratio_exceeds_bps(1_000, 10_000, 1_000)
    assert ratio_exceeds_bps(1_001, 10_000, 1_000)
    assert not ratio_exceeds_bps(0, 0, 1_000)
    assert ratio_exceeds_bps(1, 0, 1_000)
    assert ratio_exceeds_bps(1, -100, 1_000)


@pytest.mark.unit
def test_position_value_for_per_100_face_and_per_unit_paise(
    sample_instruments: tuple[Instrument, ...],
) -> None:
    by_id = {inst.instrument_id: inst for inst in sample_instruments}

    # GSEC: face_value_paise = 10_000, qty = 3, dirty = 101.25 -> 3 * 10000 * 101.25 / 100 = 30375
    gsec = by_id["GSEC_2030"]
    assert position_value(gsec, 3, Decimal("101.250000")) == 30_375

    # Half-even tie: 1 * 100 * 10.005 / 100 = 10.005 -> rounds to 10 (even)
    # 1 * 10000 * 10.005 / 100 = 1000.5 -> rounds to 1000 (even)
    assert position_value(gsec, 1, Decimal("10.005000")) == 1_000
    # 1 * 10000 * 10.015 / 100 = 1001.5 -> rounds to 1002 (even)
    assert position_value(gsec, 1, Decimal("10.015000")) == 1_002

    # EQUITY: face_value_paise = 0, dirty_price per unit in paise
    eq = by_id["EQ_INDEX_1"]
    assert position_value(eq, 5, Decimal("2500.500000")) == 12_502
    assert position_value(eq, 5, Decimal("2500.700000")) == 12_504

    with pytest.raises(ContractViolation):
        position_value(gsec, -1, Decimal("100.000000"))
    with pytest.raises(ContractViolation):
        position_value(gsec, 1, Decimal("-1.000000"))
    with pytest.raises(ContractViolation):
        position_value(gsec, 1, 100.0)  # type: ignore[arg-type]

    class _BadFaceInstrument:
        asset_class = "EQUITY"
        face_value_paise = 100

    class _UnknownClassInstrument:
        asset_class = "CRYPTO"
        face_value_paise = 0

    with pytest.raises(ContractViolation):
        position_value(_BadFaceInstrument(), 1, Decimal("10.000000"))
    with pytest.raises(ContractViolation):
        position_value(_UnknownClassInstrument(), 1, Decimal("10.000000"))
