"""Regression: the CVaR LP is solved by HiGHS itself, not by the silent scipy fallback.

The first version passed the model with a positional ``passModel`` overload that raised
``TypeError`` on every call; ``solve_cvar_lp`` caught it and fell back to scipy, so the
pinned HiGHS options were never used (docs/AI_AUDIT_LOG.md). This test calls the HiGHS path
directly on a small LP with a known optimum.
"""

import numpy as np

from atlas.optimization.cvar_lp import _solve_with_highspy


def test_highspy_path_solves_without_error() -> None:
    # minimise -x0 - 2 x1  s.t.  x0 + x1 = 1,  x1 <= 0.75,  0 <= x <= 1
    ok, sol, status, _obj = _solve_with_highspy(
        c=np.array([-1.0, -2.0]),
        lb=np.zeros(2),
        ub=np.ones(2),
        a_eq=np.array([[1.0, 1.0]]),
        b_eq=np.array([1.0]),
        a_ub=np.array([[0.0, 1.0]]),
        b_ub=np.array([0.75]),
        optimizer_cfg=None,
    )
    assert ok, status
    assert status == "OPTIMAL"
    assert sol is not None
    assert np.allclose(sol, [0.25, 0.75])
