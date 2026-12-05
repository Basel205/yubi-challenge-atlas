"""Pure-NumPy Ledoit-Wolf shrinkage covariance estimator toward scaled identity target (8.7)."""

import numpy as np


def ledoit_wolf_shrinkage(returns: np.ndarray) -> tuple[np.ndarray, float]:
    """Compute Ledoit-Wolf (2004) oracle-style shrinkage toward scaled identity mu * I.

    Input shape: (n_samples, n_features). Returns (shrunk_cov, shrinkage_delta).
    Cross-checked directly against scalar reference formula in tests (8.7).
    """
    x = np.asarray(returns, dtype=np.float64)
    if x.ndim != 2:
        raise ValueError(f"Expected 2D returns matrix, got shape {x.shape}")
    t, p = x.shape
    if p == 0:
        return np.zeros((0, 0), dtype=np.float64), 0.0
    if t <= 1:
        return np.eye(p, dtype=np.float64) * 1e-6, 1.0

    xc = x - x.mean(axis=0, keepdims=True)
    # Sample covariance with 1/t denominator matching Ledoit-Wolf (2004)
    sample = (xc.T @ xc) / float(t)
    mu = float(np.trace(sample)) / float(p)
    target = mu * np.eye(p, dtype=np.float64)

    # Frobenius norm squared of S - F
    diff = sample - target
    delta_sq = float(np.sum(diff * diff))
    if delta_sq <= 1e-18:
        return target, 1.0

    # Asymptotic variance estimator pi_hat = (1/t^2) * sum_t || x_t x_t^T - S ||_F^2
    # Equivalent vectorized formula:
    x2 = xc * xc
    sum_xx2 = float(np.sum(x2.T @ x2))
    s_sq = float(np.sum(sample * sample))
    beta_bar = (sum_xx2 / float(t) - s_sq) / float(t)
    beta = min(beta_bar, delta_sq)
    shrinkage = max(0.0, min(1.0, beta / delta_sq))

    shrunk = shrinkage * target + (1.0 - shrinkage) * sample
    # Ensure exact symmetry & small positive diagonal floor for SLSQP stability
    shrunk = 0.5 * (shrunk + shrunk.T)
    shrunk += np.eye(p, dtype=np.float64) * 1e-10
    return shrunk, shrinkage
