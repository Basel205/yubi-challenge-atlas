"""Hypothesis property-based tests for core numeric and canonical invariants."""

from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction

import pytest
from hypothesis import given
from hypothesis import strategies as st

from atlas.contracts import AssetClass, Instrument
from atlas.core import (
    SAFE_INT_LIMIT,
    canonical_bytes,
    half_even_div,
    mul_div_floor,
    position_value,
    ratio_exceeds_bps,
)


@pytest.mark.property
@given(
    num=st.integers(min_value=-(10**12), max_value=10**12),
    denom=st.integers(min_value=1, max_value=10**6),
)
def test_half_even_div_matches_decimal_round_half_even(num: int, denom: int) -> None:
    exact = (Decimal(num) / Decimal(denom)).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)
    assert half_even_div(num, denom) == int(exact)


@pytest.mark.property
@given(
    a=st.integers(min_value=-(10**9), max_value=10**9),
    b=st.integers(min_value=-(10**9), max_value=10**9),
    denom=st.integers(min_value=1, max_value=10**6),
)
def test_mul_div_floor_bounds(a: int, b: int, denom: int) -> None:
    res = mul_div_floor(a, b, denom)
    exact = Fraction(a * b, denom)
    assert res <= exact < res + 1


@pytest.mark.property
@given(
    exposure=st.integers(min_value=0, max_value=10**12),
    nav=st.integers(min_value=1, max_value=10**12),
    limit_bps=st.integers(min_value=0, max_value=10_000),
)
def test_ratio_exceeds_bps_matches_exact_fraction(exposure: int, nav: int, limit_bps: int) -> None:
    expected = Fraction(exposure, nav) > Fraction(limit_bps, 10_000)
    assert ratio_exceeds_bps(exposure, nav, limit_bps) is expected


@pytest.mark.property
@given(
    pairs=st.lists(
        st.tuples(
            st.text(min_size=1, max_size=12),
            st.one_of(
                st.none(),
                st.booleans(),
                st.integers(min_value=-(SAFE_INT_LIMIT - 1), max_value=SAFE_INT_LIMIT - 1),
                st.text(max_size=20),
                st.decimals(
                    min_value=-1000, max_value=1000, places=6, allow_nan=False, allow_infinity=False
                ),
            ),
        ),
        min_size=0,
        max_size=15,
        unique_by=lambda kv: kv[0],
    )
)
def test_canonical_bytes_invariant_to_dict_insertion_order(
    pairs: list[tuple[str, object]],
) -> None:
    forward = dict(pairs)
    reversed_dict = dict(reversed(pairs))
    assert canonical_bytes(forward) == canonical_bytes(reversed_dict)


@pytest.mark.property
@given(
    qty=st.integers(min_value=0, max_value=100_000),
    face=st.integers(min_value=100, max_value=1_000_000),
    price_int=st.integers(min_value=0, max_value=200_000_000),
)
def test_position_value_per_100_face_exact_single_rounding(
    qty: int, face: int, price_int: int
) -> None:
    price = Decimal(price_int) / Decimal("1000000")
    inst = Instrument(
        instrument_id="PROP_BOND",
        name="Prop Bond",
        asset_class=AssetClass.CORP_BOND,
        issuer_id="ISSUER",
        sector="FIN",
        rating_applicable=True,
        initial_rating_ord=1,
        risk_level=2,
        liquidity_tier=2,
        is_growth=False,
        issuer_exempt=False,
        instrument_exempt=False,
        face_value_paise=face,
        lot_size=1,
        min_ticket_paise=0,
        issue_date=None,
        maturity_date=None,
        coupon_rate=None,
        coupon_frequency=0,
        day_count=None,
        fd_rate=None,
        fd_premature_penalty_bps=None,
        fund_model=None,
    )
    expected = int(
        (Decimal(qty) * Decimal(face) * price / Decimal(100)).quantize(
            Decimal("1"), rounding=ROUND_HALF_EVEN
        )
    )
    assert position_value(inst, qty, price) == expected
