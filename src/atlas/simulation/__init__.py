"""Stochastic fixed-income and multi-asset market simulator (Section 7)."""

from atlas.simulation.corporate_actions import (
    compute_coupon_and_maturity_dates,
    coupon_per_unit_paise,
    is_coupon_paying_status,
)
from atlas.simulation.credit import ORDINAL_TO_RATING, RATING_ORDINALS, CreditModel
from atlas.simulation.engine import MarketSimulator, SimulationStep
from atlas.simulation.liquidity_model import LiquidityModel
from atlas.simulation.regimes import Regime, RegimeModel
from atlas.simulation.scenario_overlay import ScenarioOverlay, resolve_selector
from atlas.simulation.snapshot_builder import build_market_snapshot
from atlas.simulation.universe import generate_universe
from atlas.simulation.yield_curve import NelsonSiegelModel

__all__ = [
    "ORDINAL_TO_RATING",
    "RATING_ORDINALS",
    "CreditModel",
    "LiquidityModel",
    "MarketSimulator",
    "NelsonSiegelModel",
    "Regime",
    "RegimeModel",
    "ScenarioOverlay",
    "SimulationStep",
    "build_market_snapshot",
    "compute_coupon_and_maturity_dates",
    "coupon_per_unit_paise",
    "generate_universe",
    "is_coupon_paying_status",
    "resolve_selector",
]
