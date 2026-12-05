"""Rockafellar-Uryasev CVaR LP solver using HiGHS (Section 8.7, D7)."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

import highspy
import numpy as np
from scipy.optimize import linprog  # type: ignore[import-untyped]

from atlas.optimization.baselines import heuristic_weights, weights_float_to_bps
from atlas.optimization.constraints import OptimizationConstraints
from atlas.optimization.objective import risk_aversion_for_tier
from atlas.optimization.scenarios import ScenarioMatrix


@dataclass(frozen=True, slots=True)
class LpSolveResult:
    """Result of portfolio optimization step."""

    weights_bps: dict[str, int]
    raw_weights: tuple[float, ...]
    cash_weight: float
    solver_status: str
    objective_value: float
    fallback_used: bool


def _build_lp_matrices(
    *,
    risk_tier: int,
    constraints: OptimizationConstraints,
    scenarios: ScenarioMatrix,
    optimizer_cfg: Mapping[str, object] | None,
) -> tuple[
    np.ndarray,  # c (minimize c^T x)
    np.ndarray,  # lb
    np.ndarray,  # ub
    np.ndarray,  # A_eq
    np.ndarray,  # b_eq
    np.ndarray,  # A_ub (A_ub x <= b_ub)
    np.ndarray,  # b_ub
    int,  # n_inst
]:
    u = constraints.universe
    n = len(u.instrument_ids)
    s_cnt = scenarios.returns.shape[0]
    alpha = float(str(optimizer_cfg.get("cvar_alpha", 0.95))) if optimizer_cfg is not None else 0.95
    eta = (
        float(str(optimizer_cfg.get("eta_illiquidity", 0.0005)))
        if optimizer_cfg is not None
        else 0.0005
    )
    lam = risk_aversion_for_tier(risk_tier, optimizer_cfg)
    tail_coeff = lam / (max(1e-6, 1.0 - alpha) * float(s_cnt))

    # Variable layout:
    # [0 .. n-1]: w_j
    # [n]: w_cash
    # [n+1]: z (free)
    # [n+2 .. n+1+S]: u_s >= 0
    # [n+2+S .. n+1+S+n]: d_j^+ >= 0
    # [n+2+S+n .. n+1+S+2n]: d_j^- >= 0
    off_cash = n
    off_z = n + 1
    off_u = n + 2
    off_dp = n + 2 + s_cnt
    off_dm = n + 2 + s_cnt + n
    n_vars = 3 * n + 2 + s_cnt

    scen_idx = np.asarray(u.scenario_indices, dtype=np.int64)
    r_sub = scenarios.returns[:, scen_idx]  # shape (S, n)
    mu = scenarios.mean_returns[scen_idx]  # shape (n,)
    costs = np.asarray(u.round_trip_costs, dtype=np.float64)
    ill = np.asarray([1.0 if f else 0.0 for f in u.is_illiquid], dtype=np.float64)

    # Objective to MINIMIZE (= negative of Section 8.7 maximize expression):
    # -sum(mu_j w_j) + lambda*z + tail_coeff*sum(u_s) + sum(c_j (d^+ + d^-)) + eta*sum(ill_j w_j)
    c = np.zeros(n_vars, dtype=np.float64)
    c[:n] = -mu + eta * ill
    c[off_z] = lam
    c[off_u : off_u + s_cnt] = tail_coeff
    c[off_dp : off_dp + n] = costs
    c[off_dm : off_dm + n] = costs

    lb = np.zeros(n_vars, dtype=np.float64)
    ub = np.full(n_vars, np.inf, dtype=np.float64)
    for j in range(n):
        ub[j] = max(0.0, float(constraints.max_instrument_w[j]))
    ub[off_cash] = 1.0
    lb[off_z] = -np.inf

    # Equality constraints: (1 + n) rows
    a_eq = np.zeros((1 + n, n_vars), dtype=np.float64)
    b_eq = np.zeros(1 + n, dtype=np.float64)
    a_eq[0, :n] = 1.0
    a_eq[0, off_cash] = 1.0
    b_eq[0] = 1.0
    for j in range(n):
        a_eq[1 + j, j] = 1.0
        a_eq[1 + j, off_dp + j] = -1.0
        a_eq[1 + j, off_dm + j] = 1.0
        b_eq[1 + j] = float(constraints.current_weights[j])

    # Inequality constraints A_ub x <= b_ub
    ub_rows: list[np.ndarray] = []
    ub_rhs: list[float] = []

    def add_ub(row: np.ndarray, rhs: float) -> None:
        ub_rows.append(row)
        ub_rhs.append(rhs)

    # Issuer caps
    for iss_id in sorted(constraints.issuer_caps):
        row = np.zeros(n_vars, dtype=np.float64)
        any_j = False
        for j in range(n):
            if u.issuer_ids[j] == iss_id and not u.issuer_exempt[j]:
                row[j] = 1.0
                any_j = True
        if any_j:
            add_ub(row, constraints.issuer_caps[iss_id])

    # Sector caps
    for sec in sorted(constraints.sector_caps):
        row = np.zeros(n_vars, dtype=np.float64)
        any_j = False
        for j in range(n):
            if u.sectors[j] == sec and not u.issuer_exempt[j]:
                row[j] = 1.0
                any_j = True
        if any_j:
            add_ub(row, constraints.sector_caps[sec])

    # Growth, lowrated, illiquid caps
    if constraints.max_growth_w is not None:
        row = np.zeros(n_vars, dtype=np.float64)
        for j in range(n):
            if u.is_growth[j]:
                row[j] = 1.0
        if np.any(row[:n] > 0):
            add_ub(row, constraints.max_growth_w)

    if constraints.max_lowrated_w is not None:
        row = np.zeros(n_vars, dtype=np.float64)
        for j in range(n):
            if u.is_lowrated[j]:
                row[j] = 1.0
        if np.any(row[:n] > 0):
            add_ub(row, constraints.max_lowrated_w)

    if constraints.max_illiquid_w is not None:
        row = np.zeros(n_vars, dtype=np.float64)
        for j in range(n):
            if u.is_illiquid[j]:
                row[j] = 1.0
        if np.any(row[:n] > 0):
            add_ub(row, constraints.max_illiquid_w)

    # Liquidity floor: -(w_cash + sum liq_coeff_j w_j) <= -min_liquid_w
    if constraints.min_liquid_w > 0.0:
        row = np.zeros(n_vars, dtype=np.float64)
        row[off_cash] = -1.0
        for j in range(n):
            if constraints.liquid_coeffs[j] > 0.0:
                row[j] = -constraints.liquid_coeffs[j]
        add_ub(row, -constraints.min_liquid_w)

    # Duration cap
    if constraints.max_duration_years is not None:
        row = np.zeros(n_vars, dtype=np.float64)
        for j in range(n):
            row[j] = u.durations_years[j]
        if np.any(row[:n] > 0):
            add_ub(row, constraints.max_duration_years)

    # CVaR epigraph: -sum_j r_{s,j} w_j - z - u_s <= 0
    for s in range(s_cnt):
        row = np.zeros(n_vars, dtype=np.float64)
        row[:n] = -r_sub[s]
        row[off_z] = -1.0
        row[off_u + s] = -1.0
        add_ub(row, 0.0)

    a_ub = np.vstack(ub_rows) if ub_rows else np.zeros((0, n_vars), dtype=np.float64)
    b_ub = np.asarray(ub_rhs, dtype=np.float64)
    return c, lb, ub, a_eq, b_eq, a_ub, b_ub, n


def _solve_with_highspy(
    *,
    c: np.ndarray,
    lb: np.ndarray,
    ub: np.ndarray,
    a_eq: np.ndarray,
    b_eq: np.ndarray,
    a_ub: np.ndarray,
    b_ub: np.ndarray,
    optimizer_cfg: Mapping[str, object] | None,
) -> tuple[bool, np.ndarray | None, str, float]:
    h = highspy.Highs()  # type: ignore[no-untyped-call]
    hcfg = optimizer_cfg.get("highs", {}) if optimizer_cfg is not None else {}
    assert isinstance(hcfg, Mapping)
    h.setOptionValue("output_flag", False)
    h.setOptionValue("solver", str(hcfg.get("solver", "simplex")))
    h.setOptionValue("simplex_strategy", int(str(hcfg.get("simplex_strategy", 1))))
    h.setOptionValue("threads", int(str(hcfg.get("threads", 1))))
    h.setOptionValue("random_seed", int(str(hcfg.get("random_seed", 0))))
    h.setOptionValue("presolve", str(hcfg.get("presolve", "on")))
    h.setOptionValue(
        "primal_feasibility_tolerance",
        float(str(hcfg.get("primal_feasibility_tolerance", 1e-9))),
    )
    h.setOptionValue(
        "dual_feasibility_tolerance",
        float(str(hcfg.get("dual_feasibility_tolerance", 1e-9))),
    )

    n_vars = c.shape[0]
    inf = float(highspy.kHighsInf)
    lb_h = np.where(np.isneginf(lb), -inf, lb)
    ub_h = np.where(np.isposinf(ub), inf, ub)

    # Assemble row-wise CSC matrix across a_eq and a_ub
    a_all = np.vstack([a_eq, a_ub]) if a_ub.shape[0] > 0 else a_eq
    row_lower = np.concatenate([b_eq, np.full(b_ub.shape[0], -inf, dtype=np.float64)])
    row_upper = np.concatenate([b_eq, b_ub])

    # Build sparse CSC arrays directly (no extra scipy dependency overhead needed)
    from scipy.sparse import csc_matrix  # type: ignore[import-untyped]

    csc = csc_matrix(a_all)
    n_rows = a_all.shape[0]
    # Pass a HighsLp object: the positional passModel overload rejects these argument
    # types, and building that TypeError's message reprs every array (very slow).
    lp = highspy.HighsLp()
    lp.num_col_ = n_vars
    lp.num_row_ = n_rows
    lp.sense_ = highspy.ObjSense.kMinimize
    lp.offset_ = 0.0
    lp.col_cost_ = c.astype(np.float64, copy=False)
    lp.col_lower_ = lb_h.astype(np.float64, copy=False)
    lp.col_upper_ = ub_h.astype(np.float64, copy=False)
    lp.row_lower_ = row_lower.astype(np.float64, copy=False)
    lp.row_upper_ = row_upper.astype(np.float64, copy=False)
    lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise
    lp.a_matrix_.num_col_ = n_vars
    lp.a_matrix_.num_row_ = n_rows
    lp.a_matrix_.start_ = csc.indptr.astype(np.int32, copy=False)
    lp.a_matrix_.index_ = csc.indices.astype(np.int32, copy=False)
    lp.a_matrix_.value_ = csc.data.astype(np.float64, copy=False)
    pass_status = h.passModel(lp)
    if pass_status != highspy.HighsStatus.kOk:
        return False, None, f"PASS_MODEL:{pass_status}", 0.0
    h.run()
    status = h.getModelStatus()
    if status == highspy.HighsModelStatus.kOptimal:
        sol = np.asarray(h.getSolution().col_value, dtype=np.float64)
        obj = -float(h.getInfo().objective_function_value)
        return True, sol, "OPTIMAL", obj
    return False, None, str(status), 0.0


def solve_cvar_lp(
    *,
    archetype: str,
    risk_tier: int,
    constraints: OptimizationConstraints,
    scenarios: ScenarioMatrix,
    optimizer_cfg: Mapping[str, object] | None = None,
    policy_portfolios: Mapping[str, object] | None = None,
) -> LpSolveResult:
    """Solve Rockafellar-Uryasev CVaR LP deterministically with heuristic fallback."""
    u = constraints.universe
    n = len(u.instrument_ids)
    if n == 0:
        return LpSolveResult(
            weights_bps={"CASH": 10_000},
            raw_weights=(),
            cash_weight=1.0,
            solver_status="EMPTY_UNIVERSE",
            objective_value=0.0,
            fallback_used=False,
        )

    c, lb, ub, a_eq, b_eq, a_ub, b_ub, n_inst = _build_lp_matrices(
        risk_tier=risk_tier,
        constraints=constraints,
        scenarios=scenarios,
        optimizer_cfg=optimizer_cfg,
    )

    try:
        ok, sol, status_str, obj = _solve_with_highspy(
            c=c,
            lb=lb,
            ub=ub,
            a_eq=a_eq,
            b_eq=b_eq,
            a_ub=a_ub,
            b_ub=b_ub,
            optimizer_cfg=optimizer_cfg,
        )
    except Exception as exc:
        ok, sol, status_str, obj = False, None, f"HIGHSPY_ERR:{type(exc).__name__}", 0.0

    if not ok:
        # Spec 8.7 deterministic scipy fallback before heuristic
        bounds = list(zip(lb.tolist(), ub.tolist(), strict=True))
        res = linprog(
            c,
            A_ub=a_ub if a_ub.shape[0] > 0 else None,
            b_ub=b_ub if b_ub.shape[0] > 0 else None,
            A_eq=a_eq,
            b_eq=b_eq,
            bounds=bounds,
            method="highs-ds",
            options={
                "presolve": True,
                "primal_feasibility_tolerance": 1e-9,
                "dual_feasibility_tolerance": 1e-9,
            },
        )
        if res.success and res.x is not None:
            sol = np.asarray(res.x, dtype=np.float64)
            ok = True
            status_str = "OPTIMAL_SCIPY_HIGHS_DS"
            obj = -float(res.fun)

    if ok and sol is not None:
        raw_w = np.clip(sol[:n_inst], 0.0, np.asarray(constraints.max_instrument_w))
        w_sum = float(raw_w.sum())
        if w_sum > 1.0 + 1e-9:
            raw_w = raw_w / w_sum
        cash_w = max(0.0, 1.0 - float(raw_w.sum()))
        wbps = weights_float_to_bps(u.instrument_ids, raw_w)
        return LpSolveResult(
            weights_bps=wbps,
            raw_weights=tuple(float(x) for x in raw_w),
            cash_weight=cash_w,
            solver_status=status_str,
            objective_value=obj,
            fallback_used=False,
        )

    fb_bps = heuristic_weights(
        archetype=archetype,
        constraints=constraints,
        policy_portfolios=cast("Mapping[str, Mapping[str, int]] | None", policy_portfolios),
    )
    return LpSolveResult(
        weights_bps=fb_bps,
        raw_weights=tuple(float(fb_bps.get(iid, 0)) / 10_000.0 for iid in u.instrument_ids),
        cash_weight=float(fb_bps.get("CASH", 10_000)) / 10_000.0,
        solver_status=f"FALLBACK_HEURISTIC:{status_str}",
        objective_value=0.0,
        fallback_used=True,
    )
