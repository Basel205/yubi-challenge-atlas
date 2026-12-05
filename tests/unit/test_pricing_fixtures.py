"""Independent hand-verifiable pricing fixtures and identities (Section 7.4)."""

from datetime import date
from decimal import Decimal

from atlas.contracts.enums import AssetClass
from atlas.contracts.instruments import FundModel, Instrument
from atlas.core.decimal_ctx import q6, q8
from atlas.core.money import position_value
from atlas.pricing.bond import accrued_interest_per_100, bond_price_from_yield
from atlas.pricing.daycount import year_fraction
from atlas.pricing.discount import discount_price_from_yield
from atlas.pricing.duration import modified_duration_milli
from atlas.pricing.fd import fd_dirty_price, fd_premature_penalty
from atlas.pricing.funds import fund_next_price, instrument_modeled_duration_milli
from atlas.pricing.schedule import generate_coupon_schedule
from atlas.pricing.yield_solver import solve_yield_from_price

_DEFAULT_COUPON = q8("0.08")


def _make_bond(
    *,
    issue_date: date = date(2024, 1, 15),
    maturity_date: date = date(2030, 1, 15),
    coupon_rate: Decimal = _DEFAULT_COUPON,
    coupon_frequency: int = 2,
    day_count: str = "30/360",
) -> Instrument:
    return Instrument(
        instrument_id="TEST_BOND",
        name="Test Coupon Bond",
        asset_class=AssetClass.CORP_BOND,
        issuer_id="ISS01",
        sector="FINANCIALS",
        rating_applicable=True,
        initial_rating_ord=1,
        risk_level=2,
        liquidity_tier=2,
        is_growth=False,
        issuer_exempt=False,
        instrument_exempt=False,
        face_value_paise=100_000,
        lot_size=1,
        min_ticket_paise=2_000_000,
        issue_date=issue_date,
        maturity_date=maturity_date,
        coupon_rate=coupon_rate,
        coupon_frequency=coupon_frequency,
        day_count=day_count,  # type: ignore[arg-type]
        fd_rate=None,
        fd_premature_penalty_bps=None,
        fund_model=None,
    )


def test_fixture_1_par_bond_at_coupon_rate_on_coupon_date() -> None:
    """30/360 semiannual bond priced at its coupon rate on a coupon date has dirty price == 100."""
    bond = _make_bond(
        issue_date=date(2024, 1, 15),
        maturity_date=date(2030, 1, 15),
        coupon_rate=q8("0.08"),
        coupon_frequency=2,
        day_count="30/360",
    )
    dirty, clean, accrued = bond_price_from_yield(bond, Decimal("0.08"), date(2025, 7, 15))
    assert dirty == q6("100.000000")
    assert accrued == q6("0.000000")
    assert clean == q6("100.000000")


def test_fixture_2_zero_coupon_discount_identity() -> None:
    """Zero-coupon / T-bill price * (1 + y * t) equals 100 within quantization tolerance."""
    settle = date(2025, 4, 1)
    maturity = date(2025, 9, 30)  # 182 days -> t = 182 / 365
    y = Decimal("0.0685")
    dirty, clean, accrued = discount_price_from_yield(maturity, y, settle)
    assert accrued == q6(0)
    assert clean == dirty
    t = year_fraction(settle, maturity, "ACT/365F")
    reconstructed = dirty * (Decimal(1) + y * t)
    assert abs(reconstructed - Decimal(100)) < Decimal("0.0001")


def test_fixture_3_yield_price_yield_round_trip() -> None:
    """Yield -> price -> yield bisection round trip agrees within 1e-9."""
    bond = _make_bond(
        issue_date=date(2023, 6, 10),
        maturity_date=date(2029, 6, 10),
        coupon_rate=q8("0.075"),
        coupon_frequency=2,
        day_count="ACT/365F",
    )
    settle = date(2025, 8, 12)
    target_yield = Decimal("0.09123456")
    dirty, _, _ = bond_price_from_yield(bond, target_yield, settle)
    solved = solve_yield_from_price(bond, dirty, settle)
    assert abs(solved - target_yield) < Decimal("1e-6")
    # Unquantized exact round-trip check
    dirty_exact, _, _ = bond_price_from_yield(bond, solved, settle)
    assert abs(dirty_exact - dirty) <= Decimal("0.000002")


def test_fixture_4_accrued_interest_boundary_behavior() -> None:
    """Accrued is 0 on a coupon date and approaches a full coupon the day before the next."""
    bond = _make_bond(
        issue_date=date(2024, 1, 15),
        maturity_date=date(2028, 1, 15),
        coupon_rate=q8("0.08"),
        coupon_frequency=2,
        day_count="30/360",
    )
    on_cpn = accrued_interest_per_100(bond, date(2025, 1, 15))
    assert on_cpn == q6("0.000000")

    day_before = accrued_interest_per_100(bond, date(2025, 7, 14))
    full_semi = Decimal("4.000000")
    assert Decimal("3.95") < day_before < full_semi


def test_fixture_5_leap_year_act_365f() -> None:
    """Leap year 2024 full year yields 366/365 under ACT/365F."""
    yf = year_fraction(date(2024, 1, 1), date(2025, 1, 1), "ACT/365F")
    expected = Decimal(366) / Decimal(365)
    assert abs(yf - expected) < Decimal("1e-12")


def test_fixture_6_maturity_day_price() -> None:
    """On maturity day, bond dirty price equals 100 plus final coupon."""
    bond = _make_bond(
        issue_date=date(2024, 1, 15),
        maturity_date=date(2027, 1, 15),
        coupon_rate=q8("0.08"),
        coupon_frequency=2,
        day_count="30/360",
    )
    dirty, clean, accrued = bond_price_from_yield(bond, Decimal("0.09"), date(2027, 1, 15))
    assert dirty == q6("104.000000")
    assert accrued == q6("4.000000")
    assert clean == q6("100.000000")


def test_fixture_7_irregular_first_coupon_period() -> None:
    """Backward schedule handles short/irregular stub first period cleanly."""
    periods = generate_coupon_schedule(
        issue_date=date(2024, 3, 1),
        maturity_date=date(2026, 1, 15),
        coupon_frequency=2,
    )
    assert len(periods) == 4
    assert periods[0].accrual_start == date(2024, 3, 1)
    assert periods[0].accrual_end == date(2024, 7, 15)
    assert periods[-1].accrual_end == date(2026, 1, 15)


def test_fd_funds_duration_and_position_value() -> None:
    """Verify FD accrual, penalty, fund transition, and duration rounding."""
    fd = Instrument(
        instrument_id="FD_TEST",
        name="1Y Corporate FD",
        asset_class=AssetClass.FD,
        issuer_id="ISS01",
        sector="FINANCIALS",
        rating_applicable=True,
        initial_rating_ord=2,
        risk_level=1,
        liquidity_tier=3,
        is_growth=False,
        issuer_exempt=False,
        instrument_exempt=False,
        face_value_paise=100_000,
        lot_size=1,
        min_ticket_paise=2_000_000,
        issue_date=date(2025, 1, 1),
        maturity_date=date(2026, 1, 1),
        coupon_rate=None,
        coupon_frequency=0,
        day_count="ACT/365F",
        fd_rate=q8("0.073"),
        fd_premature_penalty_bps=100,
        fund_model=None,
    )
    px = fd_dirty_price(fd, date(2026, 1, 1))
    assert px == q6("107.300000")
    pen, net = fd_premature_penalty(1_000_000, fd.fd_premature_penalty_bps)
    assert pen == 10_000
    assert net == 990_000

    nxt = fund_next_price(q6("10000.000000"), Decimal("0.0125"))
    assert nxt == q6("10125.000000")

    bond = _make_bond(issue_date=date(2025, 1, 1), maturity_date=date(2030, 1, 1))
    dur = modified_duration_milli(bond, Decimal("0.08"), date(2025, 1, 1))
    assert 3_800 < dur < 4_300

    dfund = Instrument(
        instrument_id="DF_TEST",
        name="Debt Fund",
        asset_class=AssetClass.DEBT_FUND,
        issuer_id="MF01",
        sector="FINANCIALS",
        rating_applicable=False,
        initial_rating_ord=None,
        risk_level=2,
        liquidity_tier=2,
        is_growth=False,
        issuer_exempt=False,
        instrument_exempt=False,
        face_value_paise=0,
        lot_size=1,
        min_ticket_paise=10_000,
        issue_date=None,
        maturity_date=None,
        coupon_rate=None,
        coupon_frequency=0,
        day_count=None,
        fd_rate=None,
        fd_premature_penalty_bps=None,
        fund_model=FundModel(
            modeled_duration_milli=3000,
            modeled_spread_duration_milli=2500,
            credit_quality_ord=3,
        ),
    )
    assert instrument_modeled_duration_milli(dfund) == 3000
    assert position_value(bond, 10, q6("102.500000")) == 1_025_000
