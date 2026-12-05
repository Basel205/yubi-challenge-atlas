"""Nelson-Siegel yield curve factor dynamics (Section 7.5)."""

import math
from collections.abc import Mapping, Sequence
from typing import Any, cast

import numpy as np

from atlas.core.errors import DataQualityError


class NelsonSiegelModel:
    """Simulates Nelson-Siegel yield curve factors (b0, b1, b2) and Cholesky-correlated shocks."""

    def __init__(self, market_model: Mapping[str, object]) -> None:
        ns = cast(Mapping[str, Any], market_model["nelson_siegel"])
        self.tau: float = float(ns["tau"])
        init = cast(Mapping[str, Any], ns["initial"])
        self.b0: float = float(init["b0"])
        self.b1: float = float(init["b1"])
        self.b2: float = float(init["b2"])
        self.kappa: float = float(ns["kappa"])
        raw_mu = cast(Mapping[str, Sequence[Any]], ns["mu"])
        self.mu: dict[str, tuple[float, float, float]] = {
            str(k): (float(v[0]), float(v[1]), float(v[2])) for k, v in raw_mu.items()
        }
        raw_sigma = cast(Mapping[str, Sequence[Any]], ns["sigma"])
        self.sigma: dict[str, tuple[float, float, float]] = {
            str(k): (float(v[0]), float(v[1]), float(v[2])) for k, v in raw_sigma.items()
        }
        corr = np.asarray(market_model["correlation"], dtype=np.float64)
        try:
            self.cholesky: np.ndarray = np.linalg.cholesky(corr)
        except np.linalg.LinAlgError as exc:
            raise DataQualityError(
                "Correlation matrix in market_model.yaml is not positive definite"
            ) from exc

    def draw_correlated_shocks(self, rng: np.random.Generator) -> np.ndarray:
        """Draw 6 correlated standard normals (level, slope, curv, spread, equity, gold)."""
        z = rng.standard_normal(6)
        return self.cholesky @ z

    def step(
        self,
        regime: str,
        eps_factors: np.ndarray,
        *,
        level_shock_delta: float = 0.0,
        slope_shock_delta: float = 0.0,
    ) -> tuple[float, float, float]:
        """Advance (b0, b1, b2) one session with mean reversion and shock overlays."""
        mu0, mu1, mu2 = self.mu[regime]
        s0, s1, s2 = self.sigma[regime]
        self.b0 = (
            self.b0 + self.kappa * (mu0 - self.b0) + s0 * float(eps_factors[0]) + level_shock_delta
        )
        self.b1 = (
            self.b1 + self.kappa * (mu1 - self.b1) + s1 * float(eps_factors[1]) + slope_shock_delta
        )
        self.b2 = self.b2 + self.kappa * (mu2 - self.b2) + s2 * float(eps_factors[2])
        return self.b0, self.b1, self.b2

    def zero_rate(self, maturity_years: float) -> float:
        """Evaluate Nelson-Siegel spot rate z(m) clipped to [0.0001, 0.60]."""
        m = max(0.01, maturity_years)
        x = m / self.tau
        term1 = (1.0 - math.exp(-x)) / x
        term2 = term1 - math.exp(-x)
        z = self.b0 + self.b1 * term1 + self.b2 * term2
        return min(0.60, max(0.0001, z))
