"""Half-spread and daily market depth capacity model (Section 7.5)."""

from collections.abc import Mapping
from typing import Any, cast

from atlas.contracts.instruments import Instrument
from atlas.core.money import PAISE_PER_CRORE


class LiquidityModel:
    """Computes per-instrument half-spreads and lot-aligned daily capacities."""

    def __init__(self, costs_cfg: Mapping[str, object]) -> None:
        raw_hs = cast(Mapping[Any, Any], costs_cfg["half_spread_bps_base"])
        self.half_spread_base: dict[int, int] = {int(k): int(v) for k, v in raw_hs.items()}
        raw_rm = cast(Mapping[Any, Any], costs_cfg["half_spread_regime_multiplier"])
        self.regime_mult: dict[str, float] = {str(k): float(v) for k, v in raw_rm.items()}
        raw_dc = cast(Mapping[Any, Mapping[Any, Any]], costs_cfg["depth_crore"])
        self.depth_crore: dict[int, dict[str, float]] = {
            int(tier): {str(reg): float(val) for reg, val in reg_map.items()}
            for tier, reg_map in raw_dc.items()
        }

    def half_spread_bps(self, tier: int, regime: str) -> int:
        """Compute half-spread in bps for tier and regime."""
        base = self.half_spread_base[tier]
        mult = self.regime_mult[regime]
        return max(1, round(base * mult))

    def daily_capacity_units(
        self,
        instrument: Instrument,
        unit_value_paise: int,
        regime: str,
        *,
        liquidity_mult: float = 1.0,
    ) -> int:
        """Compute lot-aligned daily trading capacity in units (Section 7.5)."""
        if unit_value_paise <= 0:
            return 0
        depth_paise = int(
            self.depth_crore[instrument.liquidity_tier][regime] * PAISE_PER_CRORE * liquidity_mult
        )
        raw_units = depth_paise // unit_value_paise
        lot = instrument.lot_size
        return max(0, (raw_units // lot) * lot)
