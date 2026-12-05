"""Seeded deterministic instrument universe generator (Sections 7.6 and 7.10)."""

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal

from atlas.contracts.enums import AssetClass
from atlas.contracts.instruments import FundModel, Instrument, InstrumentBook
from atlas.core.decimal_ctx import q8
from atlas.core.rng import StreamFactory

DEFAULT_SECTORS: tuple[str, ...] = (
    "FINANCIALS",
    "ENERGY",
    "INFRASTRUCTURE",
    "MANUFACTURING",
    "TELECOM",
    "CONSUMER",
)

DEFAULT_DEBT_FUND_MODELS: tuple[dict[str, int], ...] = (
    {"duration_milli": 2000, "spread_duration_milli": 1500, "credit_quality_ord": 3},
    {"duration_milli": 3000, "spread_duration_milli": 2500, "credit_quality_ord": 4},
    {"duration_milli": 4500, "spread_duration_milli": 3500, "credit_quality_ord": 5},
)


def _add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(year=d.year + years, day=28)


def generate_universe(
    stream_factory: StreamFactory,
    *,
    start_date: date = date(2025, 4, 1),
    id_prefix: str = "INS",
    issuer_prefix: str = "ISS",
    sectors: Sequence[str] = DEFAULT_SECTORS,
    debt_fund_models: Sequence[Mapping[str, int]] = DEFAULT_DEBT_FUND_MODELS,
    total_target: int = 28,
) -> InstrumentBook:
    """Generate a deterministic fixed-income-centered InstrumentBook (Sections 7.6, 7.10)."""
    rng = stream_factory.stream("universe")

    # Scale counts proportionally when total_target is 15 or 45 for OOS testing
    if total_target <= 16:
        counts = dict(gsec=2, tbill=1, corp=4, ncd=2, fd=2, debt_fund=2, liq=1, eq=1, gold=1)
    elif total_target >= 40:
        counts = dict(gsec=4, tbill=3, corp=14, ncd=7, fd=5, debt_fund=5, liq=3, eq=3, gold=1)
    else:
        counts = dict(gsec=3, tbill=2, corp=8, ncd=4, fd=3, debt_fund=3, liq=2, eq=2, gold=1)

    issuers = [f"{issuer_prefix}{i:02d}" for i in range(1, 11)]
    issuer_sectors = {iss: sectors[idx % len(sectors)] for idx, iss in enumerate(issuers)}
    instruments: list[Instrument] = []
    idx = 1

    def next_id() -> str:
        nonlocal idx
        val = f"{id_prefix}{idx:03d}"
        idx += 1
        return val

    # 1. G-Secs (5, 10, 14 years)
    gsec_tenors = [5, 10, 14, 7]
    for i in range(counts["gsec"]):
        tenor = gsec_tenors[i % len(gsec_tenors)]
        cpn = q8(Decimal("0.0680") + Decimal(int(rng.integers(0, 15))) * Decimal("0.001"))
        instruments.append(
            Instrument(
                instrument_id=next_id(),
                name=f"{(cpn * 100):.2f}% Sovereign {start_date.year + tenor}",
                asset_class=AssetClass.GSEC,
                issuer_id=f"{issuer_prefix}_SOV",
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
                min_ticket_paise=2_000_000,
                issue_date=start_date - timedelta(days=365),
                maturity_date=_add_years(start_date, tenor),
                coupon_rate=cpn,
                coupon_frequency=2,
                day_count="30/360",
                fd_rate=None,
                fd_premature_penalty_bps=None,
                fund_model=None,
            )
        )

    # 2. T-Bills (182d, 364d)
    tbill_days = [182, 364, 91]
    for i in range(counts["tbill"]):
        days = tbill_days[i % len(tbill_days)]
        instruments.append(
            Instrument(
                instrument_id=next_id(),
                name=f"{days}D Treasury Bill",
                asset_class=AssetClass.TBILL,
                issuer_id=f"{issuer_prefix}_SOV",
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
                min_ticket_paise=2_000_000,
                issue_date=start_date,
                maturity_date=start_date + timedelta(days=days),
                coupon_rate=None,
                coupon_frequency=0,
                day_count="ACT/365F",
                fd_rate=None,
                fd_premature_penalty_bps=None,
                fund_model=None,
            )
        )

    # 3. Corporate Bonds (ratings AAA=1 to BBB=9, plus 1-2 below BBB=10/11)
    corp_ratings = [1, 2, 3, 4, 6, 7, 9, 10, 3, 5, 8, 11, 2, 6]
    for i in range(counts["corp"]):
        rating = corp_ratings[i % len(corp_ratings)]
        iss = issuers[i % len(issuers)]
        tenor = int(rng.integers(2, 9))
        cpn = q8(Decimal("0.0750") + Decimal(rating) * Decimal("0.0025"))
        tier = 2 if rating <= 4 else (3 if rating <= 9 else 4)
        risk = min(5, 2 + rating // 3)
        instruments.append(
            Instrument(
                instrument_id=next_id(),
                name=f"{(cpn * 100):.2f}% {iss} Bond {start_date.year + tenor}",
                asset_class=AssetClass.CORP_BOND,
                issuer_id=iss,
                sector=issuer_sectors[iss],
                rating_applicable=True,
                initial_rating_ord=rating,
                risk_level=risk,
                liquidity_tier=tier,
                is_growth=False,
                issuer_exempt=False,
                instrument_exempt=False,
                face_value_paise=100_000,
                lot_size=1,
                min_ticket_paise=2_000_000,
                issue_date=start_date - timedelta(days=180),
                maturity_date=_add_years(start_date, tenor),
                coupon_rate=cpn,
                coupon_frequency=2 if i % 2 == 0 else 1,
                day_count="ACT/365F",
                fd_rate=None,
                fd_premature_penalty_bps=None,
                fund_model=None,
            )
        )

    # 4. NCDs
    ncd_ratings = [3, 5, 8, 10, 4, 7, 9]
    for i in range(counts["ncd"]):
        rating = ncd_ratings[i % len(ncd_ratings)]
        iss = issuers[(i + 3) % len(issuers)]
        tenor = int(rng.integers(2, 6))
        cpn = q8(Decimal("0.0820") + Decimal(rating) * Decimal("0.0025"))
        tier = 3 if rating <= 7 else 4
        risk = min(5, 2 + rating // 3)
        instruments.append(
            Instrument(
                instrument_id=next_id(),
                name=f"{(cpn * 100):.2f}% {iss} NCD {start_date.year + tenor}",
                asset_class=AssetClass.NCD,
                issuer_id=iss,
                sector=issuer_sectors[iss],
                rating_applicable=True,
                initial_rating_ord=rating,
                risk_level=risk,
                liquidity_tier=tier,
                is_growth=False,
                issuer_exempt=False,
                instrument_exempt=False,
                face_value_paise=100_000,
                lot_size=1,
                min_ticket_paise=2_000_000,
                issue_date=start_date - timedelta(days=90),
                maturity_date=_add_years(start_date, tenor),
                coupon_rate=cpn,
                coupon_frequency=1,
                day_count="ACT/365F",
                fd_rate=None,
                fd_premature_penalty_bps=None,
                fund_model=None,
            )
        )

    # 5. Fixed Deposits
    for i in range(counts["fd"]):
        iss = issuers[(i + 5) % len(issuers)]
        tenor = 1 + (i % 3)
        rate = q8(Decimal("0.0700") + Decimal(i) * Decimal("0.0035"))
        instruments.append(
            Instrument(
                instrument_id=next_id(),
                name=f"{iss} {tenor}Y Fixed Deposit",
                asset_class=AssetClass.FD,
                issuer_id=iss,
                sector=issuer_sectors[iss],
                rating_applicable=True,
                initial_rating_ord=2 + (i % 3),
                risk_level=2,
                liquidity_tier=4,
                is_growth=False,
                issuer_exempt=False,
                instrument_exempt=False,
                face_value_paise=10_000,
                lot_size=1,
                min_ticket_paise=2_000_000,
                issue_date=start_date,
                maturity_date=_add_years(start_date, tenor),
                coupon_rate=None,
                coupon_frequency=0,
                day_count="ACT/365F",
                fd_rate=rate,
                fd_premature_penalty_bps=100,
                fund_model=None,
            )
        )

    # 6. Debt Funds
    for i in range(counts["debt_fund"]):
        fm = debt_fund_models[i % len(debt_fund_models)]
        iss = f"{issuer_prefix}_AMC{(i % 2) + 1:02d}"
        instruments.append(
            Instrument(
                instrument_id=next_id(),
                name=f"{iss} Debt Fund {i + 1}",
                asset_class=AssetClass.DEBT_FUND,
                issuer_id=iss,
                sector="MUTUAL_FUND",
                rating_applicable=True,
                initial_rating_ord=int(fm["credit_quality_ord"]),
                risk_level=2 + (i % 2),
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
                    modeled_duration_milli=int(fm["duration_milli"]),
                    modeled_spread_duration_milli=int(fm["spread_duration_milli"]),
                    credit_quality_ord=int(fm["credit_quality_ord"]),
                ),
            )
        )

    # 7. Liquid Funds
    for i in range(counts["liq"]):
        iss = f"{issuer_prefix}_AMC{(i % 2) + 1:02d}"
        instruments.append(
            Instrument(
                instrument_id=next_id(),
                name=f"{iss} Liquid Fund {i + 1}",
                asset_class=AssetClass.LIQUID_FUND,
                issuer_id=iss,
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
                    modeled_duration_milli=100,
                    modeled_spread_duration_milli=50,
                    credit_quality_ord=1,
                ),
            )
        )

    # 8. Equities
    for i in range(counts["eq"]):
        iss = f"{issuer_prefix}_EQ{i + 1:02d}"
        instruments.append(
            Instrument(
                instrument_id=next_id(),
                name=f"{iss} Equity Basket {i + 1}",
                asset_class=AssetClass.EQUITY,
                issuer_id=iss,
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
            )
        )

    # 9. Gold
    for i in range(counts["gold"]):
        iss = f"{issuer_prefix}_GOLD{i + 1:02d}"
        instruments.append(
            Instrument(
                instrument_id=next_id(),
                name=f"Sovereign Gold ETF {i + 1}",
                asset_class=AssetClass.GOLD,
                issuer_id=iss,
                sector="COMMODITY",
                rating_applicable=False,
                initial_rating_ord=None,
                risk_level=5,
                liquidity_tier=2,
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
            )
        )

    return InstrumentBook.from_instruments(instruments)
