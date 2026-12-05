"""Heuristic, Mean-Variance (SLSQP + Ledoit-Wolf), and Static policy baselines (8.7, 10.1)."""

from collections.abc import Mapping

import numpy as np
from scipy.optimize import minimize  # type: ignore[import-untyped]

from atlas.contracts.enums import AssetClass
from atlas.optimization.constraints import OptimizationConstraints
from atlas.optimization.covariance import ledoit_wolf_shrinkage
from atlas.optimization.scenarios import ScenarioMatrix

DEFAULT_POLICY_MIX: dict[str, dict[str, int]] = {
    "CAPITAL_PRESERVATION": {"LIQUID_FUND": 30, "TBILL": 10, "GSEC": 30, "FD": 20, "DEBT_FUND": 10},
    "INCOME_GENERATION": {
        "GSEC": 15,
        "CORP_BOND": 25,
        "NCD": 15,
        "FD": 20,
        "DEBT_FUND": 15,
        "LIQUID_FUND": 10,
    },
    "CONSERVATIVE_GROWTH": {
        "GSEC": 20,
        "CORP_BOND": 20,
        "NCD": 5,
        "FD": 10,
        "DEBT_FUND": 25,
        "LIQUID_FUND": 10,
        "EQUITY": 7,
        "GOLD": 3,
    },
    "BALANCED": {
        "GSEC": 15,
        "CORP_BOND": 20,
        "NCD": 10,
        "FD": 8,
        "DEBT_FUND": 15,
        "LIQUID_FUND": 7,
        "EQUITY": 17,
        "GOLD": 8,
    },
    "GROWTH_ORIENTED": {
        "GSEC": 10,
        "CORP_BOND": 15,
        "NCD": 10,
        "FD": 5,
        "DEBT_FUND": 10,
        "LIQUID_FUND": 5,
        "EQUITY": 35,
        "GOLD": 10,
    },
    "LIQUIDITY_FOCUSED": {"LIQUID_FUND": 50, "TBILL": 20, "GSEC": 15, "FD": 5, "DEBT_FUND": 10},
    "LIABILITY_DRIVEN": {
        "GSEC": 30,
        "CORP_BOND": 25,
        "FD": 10,
        "DEBT_FUND": 20,
        "LIQUID_FUND": 15,
    },
    "OPPORTUNISTIC": {
        "GSEC": 5,
        "CORP_BOND": 15,
        "NCD": 15,
        "FD": 10,
        "DEBT_FUND": 10,
        "LIQUID_FUND": 5,
        "EQUITY": 30,
        "GOLD": 10,
    },
}


def weights_float_to_bps(
    instrument_ids: tuple[str, ...],
    weights: np.ndarray,
) -> dict[str, int]:
    """Quantize continuous portfolio weights >= 0 (sum <= 1) into integer bps with CASH."""
    raw_bps = [max(0, round(float(w) * 10_000.0)) for w in weights]
    total = sum(raw_bps)
    if total > 10_000 and total > 0:
        scale = 10_000.0 / float(total)
        raw_bps = [int(x * scale) for x in raw_bps]
    out: dict[str, int] = {}
    for iid, wb in zip(instrument_ids, raw_bps, strict=True):
        if wb > 0:
            out[iid] = wb
    out["CASH"] = max(0, 10_000 - sum(v for k, v in out.items() if k != "CASH"))
    return out


def project_weights_respecting_caps(
    raw_w: np.ndarray,
    constraints: OptimizationConstraints,
) -> np.ndarray:
    """Iteratively clip/water-fill weights onto box, group, liquidity, and duration caps."""
    u = constraints.universe
    n = len(u.instrument_ids)
    w = np.clip(np.asarray(raw_w, dtype=np.float64), 0.0, np.asarray(constraints.max_instrument_w))

    # Reserve liquid weight through cash when liquid assets alone are insufficient.
    liq_c = np.asarray(u.liquidity_tiers, dtype=np.int64)
    # Conservatively clamp each group cap iteratively
    for _ in range(10):
        # Single instrument max
        w = np.minimum(w, np.asarray(constraints.max_instrument_w, dtype=np.float64))

        # Issuer caps
        for iss, cap in constraints.issuer_caps.items():
            idx = [i for i in range(n) if not u.issuer_exempt[i] and u.issuer_ids[i] == iss]
            s = float(sum(w[i] for i in idx))
            if s > cap and s > 0:
                factor = cap / s
                for i in idx:
                    w[i] *= factor

        # Sector caps
        for sec, cap in constraints.sector_caps.items():
            idx = [i for i in range(n) if not u.issuer_exempt[i] and u.sectors[i] == sec]
            s = float(sum(w[i] for i in idx))
            if s > cap and s > 0:
                factor = cap / s
                for i in idx:
                    w[i] *= factor

        # Bucket caps (growth, lowrated, illiquid)
        for mask, cap_opt in (
            (u.is_growth, constraints.max_growth_w),
            (u.is_lowrated, constraints.max_lowrated_w),
            (u.is_illiquid, constraints.max_illiquid_w),
        ):
            if cap_opt is not None:
                idx = [i for i in range(n) if mask[i]]
                s = float(sum(w[i] for i in idx))
                if s > cap_opt and s > 0:
                    factor = cap_opt / s
                    for i in idx:
                        w[i] *= factor

        # Duration cap
        if constraints.max_duration_years is not None:
            durnum = float(sum(w[i] * u.durations_years[i] for i in range(n)))
            if durnum > constraints.max_duration_years and durnum > 0:
                factor = constraints.max_duration_years / durnum
                w *= factor

        # Budget + liquidity lower bound: cash + sum(liq_coeff_i * w_i) >= min_liquid_w
        # Note cash = 1 - sum(w_i), so 1 - sum((1 - liq_coeff_i) * w_i) >= min_liquid_w
        if float(w.sum()) > 1.0:
            w /= float(w.sum())
        non_liq = sum((1.0 - constraints.liquid_coeffs[i]) * w[i] for i in range(n))
        max_non_liq = max(0.0, 1.0 - constraints.min_liquid_w)
        if non_liq > max_non_liq and non_liq > 0:
            scale_nl = max_non_liq / non_liq
            for i in range(n):
                if liq_c[i] > 2:
                    w[i] *= scale_nl
            if float(w.sum()) > 1.0:
                w /= float(w.sum())

    return np.maximum(0.0, w)


def heuristic_weights(
    *,
    archetype: str,
    constraints: OptimizationConstraints,
    policy_portfolios: Mapping[str, Mapping[str, int]] | None = None,
) -> dict[str, int]:
    """Baseline (a): Archetype policy class mix distributed pro-rata and cap-projected (8.7)."""
    u = constraints.universe
    n = len(u.instrument_ids)
    if n == 0:
        return {"CASH": 10_000}

    cfg = policy_portfolios if policy_portfolios is not None else DEFAULT_POLICY_MIX
    mix = cfg.get(archetype)
    if mix is None:
        # Unseen/OOS archetype (e.g., BARBELL): even mix across available asset classes
        avail_classes = sorted({ac.value for ac in u.asset_classes})
        class_w = {c: 100.0 / float(len(avail_classes)) for c in avail_classes}
    else:
        class_w = {str(k): float(str(v)) for k, v in mix.items()}

    # Group eligible instruments by AssetClass
    by_class: dict[AssetClass, list[int]] = {}
    for idx, ac in enumerate(u.asset_classes):
        by_class.setdefault(ac, []).append(idx)

    total_elig_w = sum(class_w.get(ac.value, 0.0) for ac in by_class)
    w = np.zeros(n, dtype=np.float64)
    if total_elig_w <= 0:
        # Equal weight across all eligible instruments
        w[:] = 1.0 / float(n)
    else:
        for ac, idxs in by_class.items():
            cw = class_w.get(ac.value, 0.0) / total_elig_w
            each = cw / float(len(idxs))
            for i in idxs:
                w[i] = each

    proj = project_weights_respecting_caps(w, constraints)
    return weights_float_to_bps(u.instrument_ids, proj)


def mean_variance_weights(
    *,
    archetype: str,
    constraints: OptimizationConstraints,
    scenarios: ScenarioMatrix,
    risk_aversion_gamma: float = 5.0,
    policy_portfolios: Mapping[str, Mapping[str, int]] | None = None,
) -> tuple[dict[str, int], str]:
    """Baseline (b): Ledoit-Wolf + SLSQP mean-variance optimization (8.7)."""
    u = constraints.universe
    n = len(u.instrument_ids)
    if n == 0:
        return {"CASH": 10_000}, "NO_ELIGIBLE"

    sub_rets = scenarios.returns[:, list(u.scenario_indices)]
    mu = scenarios.mean_returns[list(u.scenario_indices)]
    sigma, _ = ledoit_wolf_shrinkage(sub_rets)

    # Inequality constraints fun(w) >= 0 for scipy SLSQP
    liquid_coeffs = np.asarray(constraints.liquid_coeffs)
    ineqs: list[dict[str, object]] = [
        {"type": "ineq", "fun": lambda w: 1.0 - float(np.sum(w))},
        {
            "type": "ineq",
            "fun": lambda w, ml=constraints.min_liquid_w, lc=liquid_coeffs: (
                (1.0 - float(np.sum(w)) + float(np.dot(lc, w))) - ml
            ),
        },
    ]

    for iss, cap in constraints.issuer_caps.items():
        mask = np.array(
            [1.0 if (not u.issuer_exempt[i] and u.issuer_ids[i] == iss) else 0.0 for i in range(n)]
        )
        ineqs.append({"type": "ineq", "fun": lambda w, m=mask, c=cap: c - float(np.dot(m, w))})

    for sec, cap in constraints.sector_caps.items():
        mask = np.array(
            [1.0 if (not u.issuer_exempt[i] and u.sectors[i] == sec) else 0.0 for i in range(n)]
        )
        ineqs.append({"type": "ineq", "fun": lambda w, m=mask, c=cap: c - float(np.dot(m, w))})

    for bmask, cap_opt in (
        (u.is_growth, constraints.max_growth_w),
        (u.is_lowrated, constraints.max_lowrated_w),
        (u.is_illiquid, constraints.max_illiquid_w),
    ):
        if cap_opt is not None:
            mvec = np.array([1.0 if bmask[i] else 0.0 for i in range(n)])
            ineqs.append(
                {"type": "ineq", "fun": lambda w, m=mvec, c=cap_opt: c - float(np.dot(m, w))}
            )

    if constraints.max_duration_years is not None:
        dvec = np.asarray(u.durations_years, dtype=np.float64)
        ineqs.append(
            {
                "type": "ineq",
                "fun": lambda w, dv=dvec, md=constraints.max_duration_years: (
                    md - float(np.dot(dv, w))
                ),
            }
        )

    def _obj(w: np.ndarray) -> float:
        ret_term = float(np.dot(mu, w))
        risk_term = 0.5 * risk_aversion_gamma * float(w @ sigma @ w)
        return -(ret_term - risk_term)

    w0 = np.zeros(n, dtype=np.float64)
    bounds = [(0.0, float(m)) for m in constraints.max_instrument_w]
    try:
        res = minimize(
            _obj,
            w0,
            method="SLSQP",
            bounds=bounds,
            constraints=ineqs,
            options={"maxiter": 200, "ftol": 1e-8},
        )
        if res.success and np.all(np.isfinite(res.x)):
            proj = project_weights_respecting_caps(res.x, constraints)
            return weights_float_to_bps(u.instrument_ids, proj), "SLSQP_OPTIMAL"
    except Exception:  # noqa: S110
        pass

    return (
        heuristic_weights(
            archetype=archetype,
            constraints=constraints,
            policy_portfolios=policy_portfolios,
        ),
        "FALLBACK_HEURISTIC",
    )


def static_policy_weights(
    *,
    archetype: str,
    constraints: OptimizationConstraints,
    policy_portfolios: Mapping[str, Mapping[str, int]] | None = None,
) -> dict[str, int]:
    """Baseline (c): Identical to heuristic at session 0, static thereafter (8.7, 10.1)."""
    return heuristic_weights(
        archetype=archetype,
        constraints=constraints,
        policy_portfolios=policy_portfolios,
    )
