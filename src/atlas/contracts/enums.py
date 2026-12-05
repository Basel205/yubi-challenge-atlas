"""Domain enumerations (Section 5.1, FROZEN)."""

from enum import StrEnum


class AssetClass(StrEnum):
    """Instrument asset classification."""

    GSEC = "GSEC"
    TBILL = "TBILL"
    CORP_BOND = "CORP_BOND"
    NCD = "NCD"
    FD = "FD"
    DEBT_FUND = "DEBT_FUND"
    LIQUID_FUND = "LIQUID_FUND"
    EQUITY = "EQUITY"
    GOLD = "GOLD"


class Side(StrEnum):
    """Order side."""

    BUY = "BUY"
    SELL = "SELL"


class Purpose(StrEnum):
    """Trade basket business purpose."""

    REBALANCE = "REBALANCE"
    DEPLOY_CASH = "DEPLOY_CASH"
    RAISE_CASH = "RAISE_CASH"
    CURE = "CURE"
    EXIT = "EXIT"


class InstrumentStatus(StrEnum):
    """Instrument tradability status (GATED = sells suspended / fund redemption gate)."""

    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    GATED = "GATED"
    DEFAULTED = "DEFAULTED"
    MATURED = "MATURED"


class PriceState(StrEnum):
    """Market quote freshness/validity state."""

    FRESH = "FRESH"
    STALE = "STALE"
    MISSING = "MISSING"
    INVALID = "INVALID"


class RuleStatus(StrEnum):
    """Tri-state rule evaluation result."""

    PASS = "PASS"  # noqa: S105
    BREACH = "BREACH"
    UNKNOWN = "UNKNOWN"


class ComplianceState(StrEnum):
    """Account-level compliance lifecycle state."""

    COMPLIANT = "COMPLIANT"
    AT_RISK = "AT_RISK"
    BREACH_DETECTED = "BREACH_DETECTED"
    CURING = "CURING"
    INFEASIBLE = "INFEASIBLE"
    ESCALATED = "ESCALATED"


class BreachOrigin(StrEnum):
    """Precedence-ordered cause when a breach first appears."""

    TRADE_INDUCED = "TRADE_INDUCED"
    MARKET_INDUCED = "MARKET_INDUCED"
    PROFILE_INDUCED = "PROFILE_INDUCED"
    FLOW_INDUCED = "FLOW_INDUCED"
    RULE_INDUCED = "RULE_INDUCED"
    OPERATIONAL = "OPERATIONAL"


class OnChange(StrEnum):
    """Policy applied when a rule tightens during a ruleset change."""

    GRANDFATHER = "GRANDFATHER"
    CURE = "CURE"
    EXIT = "EXIT"


class PriceBasis(StrEnum):
    """Quotation basis derived from AssetClass."""

    PER_100_FACE = "PER_100_FACE"
    PER_UNIT_PAISE = "PER_UNIT_PAISE"


_PER_100_FACE_ASSET_CLASSES = frozenset(
    {
        AssetClass.GSEC,
        AssetClass.TBILL,
        AssetClass.CORP_BOND,
        AssetClass.NCD,
        AssetClass.FD,
    }
)


def price_basis_for(asset_class: AssetClass) -> PriceBasis:
    """Return the PriceBasis derived from AssetClass per Section 5.1."""
    if asset_class in _PER_100_FACE_ASSET_CLASSES:
        return PriceBasis.PER_100_FACE
    return PriceBasis.PER_UNIT_PAISE
