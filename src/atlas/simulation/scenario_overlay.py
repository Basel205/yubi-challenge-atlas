"""Scenario YAML loader, attribute selector resolution, and timed shock overlays (7.1, 7.5)."""

from collections.abc import Mapping
from pathlib import Path

import yaml

from atlas.contracts.enums import AssetClass
from atlas.contracts.instruments import Instrument, InstrumentBook


def resolve_selector(book: InstrumentBook, selector: Mapping[str, object]) -> list[Instrument]:
    """Resolve an attribute selector dict to matching Instruments in sorted id order (7.1).

    Supports asset_class, rating_ord, sector, liquidity_tier, is_growth, and optional rank.
    Never hardcodes instrument or issuer IDs.
    """
    matches: list[Instrument] = []
    for inst_id in book.ids():
        inst = book[inst_id]
        if "asset_class" in selector and inst.asset_class != AssetClass(
            str(selector["asset_class"])
        ):
            continue
        if "rating_ord" in selector and inst.initial_rating_ord != int(str(selector["rating_ord"])):
            continue
        if "sector" in selector and inst.sector != str(selector["sector"]):
            continue
        if "liquidity_tier" in selector and inst.liquidity_tier != int(
            str(selector["liquidity_tier"])
        ):
            continue
        if "is_growth" in selector and inst.is_growth != bool(selector["is_growth"]):
            continue
        matches.append(inst)

    if not matches:
        return []
    if "rank" in selector:
        rank = int(str(selector["rank"]))
        return [matches[rank % len(matches)]]
    return matches


class ScenarioOverlay:
    """Loaded scenario YAML providing regime schedule, shocks, and explicit events."""

    def __init__(self, data: Mapping[str, object]) -> None:
        self.name: str = str(data.get("name", "baseline"))
        raw_sched = data.get("regime_schedule", [])
        self.regime_schedule: list[dict[str, object]] = (
            [dict(item) for item in raw_sched] if isinstance(raw_sched, list) else []
        )
        raw_shocks = data.get("shocks", [])
        self.shocks: list[dict[str, object]] = (
            [dict(item) for item in raw_shocks] if isinstance(raw_shocks, list) else []
        )
        raw_events = data.get("events", [])
        self.events: list[dict[str, object]] = (
            [dict(item) for item in raw_events] if isinstance(raw_events, list) else []
        )

    @classmethod
    def from_yaml(cls, path: Path) -> "ScenarioOverlay":
        """Load scenario definition from YAML file."""
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if loaded is None:
            return cls({"name": path.stem})
        if not isinstance(loaded, Mapping):
            raise ValueError(f"Scenario YAML {path} must be a mapping")
        return cls(loaded)

    def yield_deltas_for_session(self, session: int) -> tuple[float, float]:
        """Return incremental (level_delta, slope_delta) applied at this session."""
        level_delta = 0.0
        slope_delta = 0.0
        for shock in self.shocks:
            stype = str(shock["type"])
            if stype not in ("yield_level_bps", "yield_slope_bps"):
                continue
            start = int(str(shock["at_session"]))
            ramp = max(1, int(str(shock.get("ramp_sessions", 1))))
            if start <= session < start + ramp:
                step_val = (float(str(shock["magnitude"])) / 10_000.0) / float(ramp)
                if stype == "yield_level_bps":
                    level_delta += step_val
                else:
                    slope_delta += step_val
        return level_delta, slope_delta

    def spread_multiplier_for_session(self, session: int) -> float:
        """Return active spread multiplier (>= 1.0) at session."""
        mult = 1.0
        for shock in self.shocks:
            if str(shock["type"]) != "spread_mult":
                continue
            start = int(str(shock["at_session"]))
            duration = int(str(shock.get("duration", 1)))
            ramp = max(1, int(str(shock.get("ramp_sessions", 1))))
            if start <= session < start + duration:
                target = float(str(shock["magnitude"]))
                progress = min(1.0, float(session - start + 1) / float(ramp))
                mult *= 1.0 + (target - 1.0) * progress
        return mult

    def liquidity_multiplier_for_tier(self, session: int, tier: int) -> float:
        """Return active liquidity depth multiplier for tier at session."""
        mult = 1.0
        for shock in self.shocks:
            if str(shock["type"]) != "liquidity_mult":
                continue
            start = int(str(shock["at_session"]))
            duration = int(str(shock.get("duration", 1)))
            raw_tiers = shock.get("tiers", [1, 2, 3, 4])
            tiers = [int(str(t)) for t in raw_tiers] if isinstance(raw_tiers, list) else []
            if start <= session < start + duration and tier in tiers:
                mult *= float(str(shock["magnitude"]))
        return mult

    def withdrawal_multiplier_for_session(self, session: int) -> float:
        """Return active extra-withdrawal rate multiplier at session."""
        mult = 1.0
        for shock in self.shocks:
            if str(shock["type"]) != "withdrawal_mult":
                continue
            start = int(str(shock["at_session"]))
            duration = int(str(shock.get("duration", 1)))
            if start <= session < start + duration:
                mult *= float(str(shock["magnitude"]))
        return mult
