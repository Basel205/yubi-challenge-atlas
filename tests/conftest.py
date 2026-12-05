"""Shared pytest fixtures and Hypothesis configuration for ATLAS."""

import os
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import settings

from atlas.contracts import (
    AssetClass,
    ClientProfile,
    FundModel,
    Instrument,
    InstrumentBook,
    ScheduledWithdrawal,
)
from atlas.core import BusinessCalendar, StreamFactory

settings.register_profile("ci", max_examples=200, derandomize=True)
settings.register_profile("deep", max_examples=5000, derandomize=True)
settings.load_profile(os.environ.get("ATLAS_HYPOTHESIS_PROFILE", "ci"))


@pytest.fixture
def sample_calendar() -> BusinessCalendar:
    """Small deterministic business calendar for unit tests."""
    return BusinessCalendar(
        start_date=date(2025, 4, 1),
        end_date=date(2025, 4, 30),
        holidays=[date(2025, 4, 14)],
    )


@pytest.fixture
def sample_stream_factory() -> StreamFactory:
    """Seeded deterministic stream factory."""
    return StreamFactory(master_seed=42)


@pytest.fixture
def sample_instruments() -> tuple[Instrument, ...]:
    """Minimal multi-asset instrument universe for contract tests."""
    return (
        Instrument(
            instrument_id="GSEC_2030",
            name="7.10% GOI 2030",
            asset_class=AssetClass.GSEC,
            issuer_id="GOI",
            sector="SOVEREIGN",
            rating_applicable=True,
            initial_rating_ord=0,
            risk_level=1,
            liquidity_tier=1,
            is_growth=False,
            issuer_exempt=True,
            instrument_exempt=True,
            face_value_paise=10_000,
            lot_size=10,
            min_ticket_paise=100_000,
            issue_date=date(2020, 4, 15),
            maturity_date=date(2030, 4, 15),
            coupon_rate=Decimal("0.07100000"),
            coupon_frequency=2,
            day_count="30/360",
            fd_rate=None,
            fd_premature_penalty_bps=None,
            fund_model=None,
        ),
        Instrument(
            instrument_id="CORP_AAA_2028",
            name="8.25% Corp Bond 2028",
            asset_class=AssetClass.CORP_BOND,
            issuer_id="ISSUER_ALPHA",
            sector="FINANCIALS",
            rating_applicable=True,
            initial_rating_ord=1,
            risk_level=3,
            liquidity_tier=2,
            is_growth=False,
            issuer_exempt=False,
            instrument_exempt=False,
            face_value_paise=100_000,
            lot_size=1,
            min_ticket_paise=100_000,
            issue_date=date(2023, 1, 10),
            maturity_date=date(2028, 1, 10),
            coupon_rate=Decimal("0.08250000"),
            coupon_frequency=1,
            day_count="ACT/365F",
            fd_rate=None,
            fd_premature_penalty_bps=None,
            fund_model=None,
        ),
        Instrument(
            instrument_id="FD_BANK_2026",
            name="Fixed Deposit 7.5%",
            asset_class=AssetClass.FD,
            issuer_id="ISSUER_BETA",
            sector="BANKING",
            rating_applicable=True,
            initial_rating_ord=2,
            risk_level=2,
            liquidity_tier=4,
            is_growth=False,
            issuer_exempt=False,
            instrument_exempt=False,
            face_value_paise=10_000,
            lot_size=1,
            min_ticket_paise=50_000,
            issue_date=date(2025, 1, 1),
            maturity_date=date(2026, 1, 1),
            coupon_rate=None,
            coupon_frequency=0,
            day_count="ACT/365F",
            fd_rate=Decimal("0.07500000"),
            fd_premature_penalty_bps=100,
            fund_model=None,
        ),
        Instrument(
            instrument_id="LIQUID_FUND_1",
            name="Liquid Fund Direct",
            asset_class=AssetClass.LIQUID_FUND,
            issuer_id="AMC_ONE",
            sector="MUTUAL_FUND",
            rating_applicable=True,
            initial_rating_ord=1,
            risk_level=1,
            liquidity_tier=1,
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
                modeled_duration_milli=90,
                modeled_spread_duration_milli=50,
                credit_quality_ord=1,
            ),
        ),
        Instrument(
            instrument_id="EQ_INDEX_1",
            name="Large Cap Equity",
            asset_class=AssetClass.EQUITY,
            issuer_id="INDEX_TRUST",
            sector="EQUITY_BROAD",
            rating_applicable=False,
            initial_rating_ord=None,
            risk_level=6,
            liquidity_tier=1,
            is_growth=True,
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
            fund_model=None,
        ),
    )


@pytest.fixture
def sample_instrument_book(sample_instruments: tuple[Instrument, ...]) -> InstrumentBook:
    """Sorted InstrumentBook fixture."""
    return InstrumentBook.from_instruments(sample_instruments)


@pytest.fixture
def sample_client_profile() -> ClientProfile:
    """Valid ClientProfile fixture."""
    return ClientProfile(
        client_id="C001",
        profile_version=1,
        archetype="CONSERVATIVE_INCOME",
        effective_from_session=0,
        valid_until_session=None,
        risk_tier=3,
        horizon_months=36,
        initial_cash_paise=5_000_000_00,
        initial_holdings=(("GSEC_2030", 100),),
        permitted_asset_classes=(
            AssetClass.GSEC,
            AssetClass.TBILL,
            AssetClass.CORP_BOND,
            AssetClass.LIQUID_FUND,
        ),
        excluded_issuers=("ISSUER_BAD",),
        excluded_sectors=("TOBACCO",),
        min_rating_ord=3,
        max_tenor_months=120,
        max_issuer_bps=1500,
        max_sector_bps=3000,
        max_instrument_bps=1000,
        max_growth_bps=0,
        max_lowrated_bps=500,
        max_illiquid_bps=1000,
        min_liquid_bps=1500,
        max_duration_milli=5000,
        liquidity_coverage_sessions=5,
        scheduled_withdrawals=(
            ScheduledWithdrawal(session=20, amount_paise=250_000_00, available_session=0),
        ),
        monthly_income_target_paise=0,
        cvar_limit_bps=400,
        cost_budget_bps_per_year=50,
        cure_window_sessions=5,
        exit_deadline_sessions=10,
        notes="Conservative income client",
    )
