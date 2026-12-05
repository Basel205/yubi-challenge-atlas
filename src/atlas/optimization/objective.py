"""Objective parameter helpers for CVaR and mean-variance optimizers (Section 8.7)."""

from collections.abc import Mapping


def risk_aversion_for_tier(
    risk_tier: int, optimizer_cfg: Mapping[str, object] | None = None
) -> float:
    """Return CVaR aversion lambda for client risk_tier 1..6."""
    defaults = {1: 8.0, 2: 6.0, 3: 4.0, 4: 3.0, 5: 2.0, 6: 1.5}
    if optimizer_cfg is not None and isinstance(
        optimizer_cfg.get("risk_aversion_by_tier"), Mapping
    ):
        raw = optimizer_cfg["risk_aversion_by_tier"]
        assert isinstance(raw, Mapping)
        for k, v in raw.items():
            if int(str(k)) == risk_tier:
                return float(str(v))
    return defaults.get(risk_tier, 3.0)
