"""Client archetype specifications (Sections 7.7 and 7.10)."""

from dataclasses import dataclass

from atlas.contracts.enums import AssetClass


@dataclass(frozen=True, slots=True)
class ArchetypeSpec:
    """Parameterized archetype range specification used by the client generator."""

    name: str
    risk_tier_min: int
    risk_tier_max: int
    size_lakh_min: int
    size_lakh_max: int
    horizon_min_mo: int
    horizon_max_mo: int
    permitted_asset_classes: tuple[AssetClass, ...]
    min_rating_ord: int
    max_tenor_months: int
    max_issuer_bps: int
    max_sector_bps: int
    max_instrument_bps: int
    max_growth_bps: int
    max_lowrated_bps: int
    max_illiquid_bps: int
    min_liquid_bps: int
    max_duration_milli: int
    liquidity_coverage_sessions: int
    withdrawal_cadence: str  # "none" | "monthly" | "semiannual"
    weight: float


_ALL_CLASSES: tuple[AssetClass, ...] = (
    AssetClass.GSEC,
    AssetClass.TBILL,
    AssetClass.CORP_BOND,
    AssetClass.NCD,
    AssetClass.FD,
    AssetClass.DEBT_FUND,
    AssetClass.LIQUID_FUND,
    AssetClass.EQUITY,
    AssetClass.GOLD,
)

_FIXED_INCOME_CLASSES: tuple[AssetClass, ...] = (
    AssetClass.GSEC,
    AssetClass.TBILL,
    AssetClass.CORP_BOND,
    AssetClass.NCD,
    AssetClass.FD,
    AssetClass.DEBT_FUND,
    AssetClass.LIQUID_FUND,
)

_CONSERVATIVE_CLASSES: tuple[AssetClass, ...] = (
    AssetClass.GSEC,
    AssetClass.TBILL,
    AssetClass.LIQUID_FUND,
    AssetClass.FD,
    AssetClass.DEBT_FUND,
)

CVAR_LIMIT_BY_TIER: dict[int, int] = {
    1: 150,
    2: 250,
    3: 400,
    4: 600,
    5: 900,
    6: 1300,
}

ARCHETYPES: tuple[ArchetypeSpec, ...] = (
    ArchetypeSpec(
        name="CAPITAL_PRESERVATION",
        risk_tier_min=1,
        risk_tier_max=2,
        size_lakh_min=5,
        size_lakh_max=50,
        horizon_min_mo=12,
        horizon_max_mo=36,
        permitted_asset_classes=_CONSERVATIVE_CLASSES,
        min_rating_ord=1,
        max_tenor_months=60,
        max_issuer_bps=1000,
        max_sector_bps=3000,
        max_instrument_bps=3000,
        max_growth_bps=0,
        max_lowrated_bps=0,
        max_illiquid_bps=500,
        min_liquid_bps=1500,
        max_duration_milli=3000,
        liquidity_coverage_sessions=21,
        withdrawal_cadence="none",
        weight=0.14,
    ),
    ArchetypeSpec(
        name="INCOME_GENERATION",
        risk_tier_min=2,
        risk_tier_max=3,
        size_lakh_min=20,
        size_lakh_max=150,
        horizon_min_mo=36,
        horizon_max_mo=60,
        permitted_asset_classes=_FIXED_INCOME_CLASSES,
        min_rating_ord=4,
        max_tenor_months=84,
        max_issuer_bps=1500,
        max_sector_bps=3000,
        max_instrument_bps=2500,
        max_growth_bps=0,
        max_lowrated_bps=500,
        max_illiquid_bps=1000,
        min_liquid_bps=1000,
        max_duration_milli=4500,
        liquidity_coverage_sessions=21,
        withdrawal_cadence="monthly",
        weight=0.18,
    ),
    ArchetypeSpec(
        name="CONSERVATIVE_GROWTH",
        risk_tier_min=3,
        risk_tier_max=3,
        size_lakh_min=20,
        size_lakh_max=200,
        horizon_min_mo=48,
        horizon_max_mo=72,
        permitted_asset_classes=_ALL_CLASSES,
        min_rating_ord=6,
        max_tenor_months=96,
        max_issuer_bps=1500,
        max_sector_bps=3500,
        max_instrument_bps=2500,
        max_growth_bps=1000,
        max_lowrated_bps=1000,
        max_illiquid_bps=1000,
        min_liquid_bps=800,
        max_duration_milli=5000,
        liquidity_coverage_sessions=21,
        withdrawal_cadence="none",
        weight=0.14,
    ),
    ArchetypeSpec(
        name="BALANCED",
        risk_tier_min=4,
        risk_tier_max=4,
        size_lakh_min=50,
        size_lakh_max=300,
        horizon_min_mo=60,
        horizon_max_mo=96,
        permitted_asset_classes=_ALL_CLASSES,
        min_rating_ord=9,
        max_tenor_months=120,
        max_issuer_bps=2000,
        max_sector_bps=4000,
        max_instrument_bps=3000,
        max_growth_bps=2500,
        max_lowrated_bps=2000,
        max_illiquid_bps=1500,
        min_liquid_bps=600,
        max_duration_milli=6000,
        liquidity_coverage_sessions=21,
        withdrawal_cadence="none",
        weight=0.16,
    ),
    ArchetypeSpec(
        name="GROWTH_ORIENTED",
        risk_tier_min=5,
        risk_tier_max=5,
        size_lakh_min=100,
        size_lakh_max=500,
        horizon_min_mo=84,
        horizon_max_mo=120,
        permitted_asset_classes=_ALL_CLASSES,
        min_rating_ord=9,
        max_tenor_months=120,
        max_issuer_bps=2500,
        max_sector_bps=4000,
        max_instrument_bps=3000,
        max_growth_bps=4500,
        max_lowrated_bps=3000,
        max_illiquid_bps=2000,
        min_liquid_bps=500,
        max_duration_milli=7000,
        liquidity_coverage_sessions=21,
        withdrawal_cadence="none",
        weight=0.12,
    ),
    ArchetypeSpec(
        name="LIQUIDITY_FOCUSED",
        risk_tier_min=2,
        risk_tier_max=2,
        size_lakh_min=10,
        size_lakh_max=100,
        horizon_min_mo=6,
        horizon_max_mo=24,
        permitted_asset_classes=_CONSERVATIVE_CLASSES,
        min_rating_ord=1,
        max_tenor_months=24,
        max_issuer_bps=1500,
        max_sector_bps=3000,
        max_instrument_bps=3000,
        max_growth_bps=0,
        max_lowrated_bps=0,
        max_illiquid_bps=0,
        min_liquid_bps=4000,
        max_duration_milli=1500,
        liquidity_coverage_sessions=63,
        withdrawal_cadence="monthly",
        weight=0.10,
    ),
    ArchetypeSpec(
        name="LIABILITY_DRIVEN",
        risk_tier_min=3,
        risk_tier_max=3,
        size_lakh_min=50,
        size_lakh_max=300,
        horizon_min_mo=36,
        horizon_max_mo=84,
        permitted_asset_classes=_FIXED_INCOME_CLASSES,
        min_rating_ord=4,
        max_tenor_months=84,
        max_issuer_bps=1500,
        max_sector_bps=3000,
        max_instrument_bps=2500,
        max_growth_bps=0,
        max_lowrated_bps=500,
        max_illiquid_bps=1000,
        min_liquid_bps=1000,
        max_duration_milli=3500,
        liquidity_coverage_sessions=126,
        withdrawal_cadence="semiannual",
        weight=0.10,
    ),
    ArchetypeSpec(
        name="OPPORTUNISTIC",
        risk_tier_min=5,
        risk_tier_max=6,
        size_lakh_min=100,
        size_lakh_max=500,
        horizon_min_mo=60,
        horizon_max_mo=120,
        permitted_asset_classes=_ALL_CLASSES,
        min_rating_ord=11,
        max_tenor_months=120,
        max_issuer_bps=2500,
        max_sector_bps=4000,
        max_instrument_bps=3000,
        max_growth_bps=4000,
        max_lowrated_bps=3500,
        max_illiquid_bps=2500,
        min_liquid_bps=500,
        max_duration_milli=7000,
        liquidity_coverage_sessions=21,
        withdrawal_cadence="none",
        weight=0.06,
    ),
)

BARBELL_OOS_ARCHETYPE = ArchetypeSpec(
    name="BARBELL",
    risk_tier_min=4,
    risk_tier_max=4,
    size_lakh_min=40,
    size_lakh_max=250,
    horizon_min_mo=48,
    horizon_max_mo=96,
    permitted_asset_classes=_ALL_CLASSES,
    min_rating_ord=6,
    max_tenor_months=120,
    max_issuer_bps=2000,
    max_sector_bps=3500,
    max_instrument_bps=2500,
    max_growth_bps=2000,
    max_lowrated_bps=1500,
    max_illiquid_bps=1000,
    min_liquid_bps=2500,
    max_duration_milli=5500,
    liquidity_coverage_sessions=42,
    withdrawal_cadence="semiannual",
    weight=0.15,
)

ARCHETYPE_BY_NAME: dict[str, ArchetypeSpec] = {spec.name: spec for spec in ARCHETYPES}
