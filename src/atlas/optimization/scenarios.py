"""Shared daily horizon scenario matrix generated from assumed regime mix (Section 8.7)."""

import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

from atlas.contracts.enums import AssetClass, InstrumentStatus
from atlas.contracts.instruments import InstrumentBook
from atlas.core.rng import StreamFactory
from atlas.domain.market import MarketSnapshot
from atlas.simulation.credit import ORDINAL_TO_RATING


@dataclass(frozen=True, slots=True)
class ScenarioMatrix:
    """S x N forward horizon return scenarios shared across accounts on a session (8.7)."""

    session: int
    horizon_sessions: int
    instrument_ids: tuple[str, ...]
    returns: np.ndarray  # shape (num_scenarios, num_instruments), float64
    mean_returns: np.ndarray  # shape (num_instruments,), float64
    assumed_regime_mix: tuple[tuple[str, float], ...]


def build_scenario_matrix(
    *,
    session: int,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    market_model_cfg: Mapping[str, object],
    optimizer_cfg: Mapping[str, object],
    stream_factory: StreamFactory,
) -> ScenarioMatrix:
    """Generate S=300 H=21-session scenario returns once per decision session (8.7).

    Uses only public MarketSnapshot (never hidden true regimes or true ratings).
    """
    num_scenarios = int(str(optimizer_cfg.get("scenarios", 300)))
    horizon = int(str(optimizer_cfg.get("horizon_sessions", 21)))
    raw_mix = optimizer_cfg.get(
        "assumed_regime_mix", {"CALM": 0.7, "RATE_SHOCK": 0.2, "CREDIT_CRUNCH": 0.1}
    )
    assert isinstance(raw_mix, Mapping)
    regimes = sorted(str(k) for k in raw_mix)
    probs = np.array([float(str(raw_mix[r])) for r in regimes], dtype=np.float64)
    probs = probs / probs.sum()

    rng = stream_factory.stream("opt", "scenarios", session)
    inst_ids = tuple(book.ids())
    n_inst = len(inst_ids)
    quotes = {q.instrument_id: q for q in snapshot.quotes}

    # Parse market parameters cleanly for forward horizon draws
    ns_cfg = market_model_cfg.get("nelson_siegel", {})
    assert isinstance(ns_cfg, Mapping)
    spread_cfg = market_model_cfg.get("spread", {})
    assert isinstance(spread_cfg, Mapping)
    base_spread_raw = spread_cfg.get("base_bps", {})
    assert isinstance(base_spread_raw, Mapping)
    credit_cfg = market_model_cfg.get("credit", {})
    assert isinstance(credit_cfg, Mapping)
    pd_raw = credit_cfg.get("annual_pd_bps", {})
    assert isinstance(pd_raw, Mapping)
    pd_mult_raw = credit_cfg.get("pd_regime_multiplier", {})
    assert isinstance(pd_mult_raw, Mapping)
    rec_raw = credit_cfg.get("recovery_bps", {})
    assert isinstance(rec_raw, Mapping)
    eq_cfg = market_model_cfg.get("equity", {})
    assert isinstance(eq_cfg, Mapping)
    gold_cfg = market_model_cfg.get("gold", {})
    assert isinstance(gold_cfg, Mapping)

    # Pre-draw regime choices per scenario
    reg_indices = rng.choice(len(regimes), size=num_scenarios, p=probs)
    dy_map = {
        "CALM": (0.0, 0.0020),
        "RATE_SHOCK": (0.0120, 0.0060),
        "CREDIT_CRUNCH": (-0.0040, 0.0050),
    }
    ds_map = {
        "CALM": (0.0, 0.0010),
        "RATE_SHOCK": (0.0025, 0.0020),
        "CREDIT_CRUNCH": (0.0120, 0.0060),
    }

    dy_vec = np.empty(num_scenarios, dtype=np.float64)
    dspread_mult_vec = np.empty(num_scenarios, dtype=np.float64)
    eq_ret_vec = np.empty(num_scenarios, dtype=np.float64)
    gold_ret_vec = np.empty(num_scenarios, dtype=np.float64)
    dt = horizon / 252.0
    sqrt_dt = math.sqrt(dt)

    z_dy = rng.standard_normal(num_scenarios)
    z_ds = rng.standard_normal(num_scenarios)
    z_eq = rng.standard_normal(num_scenarios)
    z_gd = rng.standard_normal(num_scenarios)
    u_def = rng.random((num_scenarios, n_inst))

    for s in range(num_scenarios):
        reg = regimes[int(reg_indices[s])]
        mu_y, sig_y = dy_map.get(reg, (0.0, 0.003))
        mu_s, sig_s = ds_map.get(reg, (0.0, 0.002))
        dy_vec[s] = mu_y + sig_y * float(z_dy[s])
        dspread_mult_vec[s] = mu_s + sig_s * float(z_ds[s])

        e_c = eq_cfg.get(reg, {"mu": 0.08, "sigma": 0.18})
        assert isinstance(e_c, Mapping)
        mu_e = float(str(e_c.get("mu", 0.08)))
        sig_e = float(str(e_c.get("sigma", 0.18)))
        eq_ret_vec[s] = (mu_e - 0.5 * sig_e * sig_e) * dt + sig_e * sqrt_dt * float(z_eq[s])
        if (
            reg == "CREDIT_CRUNCH"
            and "jump_prob" in e_c
            and float(rng.random()) < float(str(e_c["jump_prob"])) * horizon
        ):
            eq_ret_vec[s] += float(str(e_c.get("jump_size", -0.05)))

        g_c = gold_cfg.get(reg, {"mu": 0.06, "sigma": 0.14})
        assert isinstance(g_c, Mapping)
        mu_g = float(str(g_c.get("mu", 0.06)))
        sig_g = float(str(g_c.get("sigma", 0.14)))
        gold_ret_vec[s] = (mu_g - 0.5 * sig_g * sig_g) * dt + sig_g * sqrt_dt * float(z_gd[s])

    mat = np.zeros((num_scenarios, n_inst), dtype=np.float64)
    for j, iid in enumerate(inst_ids):
        inst = book[iid]
        q = quotes.get(iid)
        if (
            q is None
            or q.status != InstrumentStatus.ACTIVE
            or q.dirty_price is None
            or q.dirty_price <= 0
        ):
            continue

        carry = float(q.yield_) if q.yield_ is not None else 0.065
        if inst.asset_class == AssetClass.EQUITY:
            mat[:, j] = eq_ret_vec
            continue
        if inst.asset_class == AssetClass.GOLD:
            mat[:, j] = gold_ret_vec
            continue
        if inst.asset_class == AssetClass.FD:
            fd_y = float(inst.fd_rate) if inst.fd_rate is not None else 0.07
            mat[:, j] = fd_y * dt
            continue
        if inst.asset_class == AssetClass.LIQUID_FUND:
            mat[:, j] = carry * dt
            continue

        # Bonds, T-bills, NCDs, Debt Funds
        dur = float(q.mod_duration_milli) / 1000.0
        sd = (
            float(inst.fund_model.spread_duration_milli) / 1000.0
            if inst.fund_model is not None and hasattr(inst.fund_model, "spread_duration_milli")
            else (
                float(inst.fund_model.modeled_spread_duration_milli) / 1000.0
                if inst.fund_model is not None
                else dur * 0.8
            )
        )
        rating_ord = (
            q.rating_ord
            if q.rating_ord is not None
            else (inst.initial_rating_ord if inst.initial_rating_ord is not None else 3)
        )
        r_label = ORDINAL_TO_RATING.get(rating_ord, "AAA")
        base_pd_ann = float(str(pd_raw.get(r_label, 0.0))) / 10_000.0
        sp_scale = 0.25 if inst.issuer_exempt else 1.0

        for s in range(num_scenarios):
            reg = regimes[int(reg_indices[s])]
            pd_m = float(str(pd_mult_raw.get(reg, 1.0)))
            rec_frac = float(str(rec_raw.get(reg, 4000))) / 10_000.0
            p_def = (
                0.0
                if (not inst.rating_applicable or inst.issuer_exempt)
                else min(0.95, 1.0 - max(0.0, 1.0 - base_pd_ann * pd_m) ** dt)
            )
            lgd = max(0.0, 1.0 - rec_frac)
            def_loss = lgd if float(u_def[s, j]) < p_def else 0.0
            ret = carry * dt - dur * dy_vec[s] - sd * sp_scale * dspread_mult_vec[s] - def_loss
            mat[s, j] = max(-0.99, ret)

    means = mat.mean(axis=0)
    return ScenarioMatrix(
        session=session,
        horizon_sessions=horizon,
        instrument_ids=inst_ids,
        returns=mat,
        mean_returns=means,
        assumed_regime_mix=tuple((r, float(str(raw_mix[r]))) for r in regimes),
    )
