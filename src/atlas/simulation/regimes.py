"""Market regime Markov chain and scenario schedule overrides (Section 7.5)."""

from collections.abc import Mapping
from enum import StrEnum

import numpy as np


class Regime(StrEnum):
    """Hidden market regimes (Section 7.5)."""

    CALM = "CALM"
    RATE_SHOCK = "RATE_SHOCK"
    CREDIT_CRUNCH = "CREDIT_CRUNCH"


_REGIME_ORDER: tuple[Regime, ...] = (
    Regime.CALM,
    Regime.RATE_SHOCK,
    Regime.CREDIT_CRUNCH,
)


class RegimeModel:
    """Simulates daily hidden regime Markov chain with optional schedule overrides."""

    def __init__(
        self,
        transition: Mapping[str, list[float] | tuple[float, ...]],
        initial_regime: str = "CALM",
        regime_schedule: list[dict[str, object]] | None = None,
    ) -> None:
        self._initial = Regime(initial_regime)
        self._probs: dict[Regime, np.ndarray] = {}
        for r in _REGIME_ORDER:
            row = np.asarray(transition[r.value], dtype=np.float64)
            row = row / row.sum()
            self._probs[r] = row
        self._schedule: list[tuple[int, int, Regime]] = []
        if regime_schedule:
            for item in regime_schedule:
                self._schedule.append(
                    (
                        int(str(item["from_session"])),
                        int(str(item["to_session"])),
                        Regime(str(item["regime"])),
                    )
                )

    def initial(self) -> Regime:
        """Return initial regime for session 0."""
        return self._initial

    def step(self, current: Regime, session: int, rng: np.random.Generator) -> Regime:
        """Advance regime for session using schedule override if active, else Markov draw."""
        for start, end, regime in self._schedule:
            if start <= session <= end:
                return regime
        if session == 0:
            return self._initial
        probs = self._probs[current]
        idx = int(rng.choice(len(_REGIME_ORDER), p=probs))
        return _REGIME_ORDER[idx]
