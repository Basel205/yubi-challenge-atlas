"""Benchmark metrics (spec 10.3) and strategy selection (10.1) for M6."""

import json
from pathlib import Path

import pytest

from atlas.evaluation.metrics import return_stats
from atlas.orchestration.config import load_run_config
from atlas.orchestration.runner import run_simulation
from atlas.verifier import verify_package


def test_flat_series_has_zero_stats() -> None:
    s = return_stats([100] * 30, [0] * 30)
    assert (s.annualised_return_pct, s.volatility_pct, s.max_drawdown_pct) == (0.0, 0.0, 0.0)
    assert s.cvar95_21s_bps == 0.0


def test_external_flows_are_not_returns() -> None:
    # A deposit of 50 in session 2 is a flow, not a gain: the return stays zero.
    s = return_stats([100, 100, 150, 150], [0, 0, 50, 0])
    assert s.annualised_return_pct == 0.0


def test_drawdown_and_cvar_measure_a_loss() -> None:
    navs = [100] * 5 + [80] * 30
    s = return_stats(navs, [0] * len(navs))
    assert s.max_drawdown_pct == pytest.approx(20.0)
    assert s.cvar95_21s_bps == pytest.approx(2000.0)


def test_annualised_return_is_geometric_over_252_sessions() -> None:
    navs = [100, 110]  # one session, +10%
    s = return_stats(navs, [0, 0])
    assert s.annualised_return_pct == pytest.approx((1.1**252 - 1) * 100, rel=1e-6)


def test_unknown_allocation_fails_closed() -> None:
    with pytest.raises(ValueError, match="allocation"):
        load_run_config(overrides={"allocation": "reject-all-typo", "num_sessions": 1})


@pytest.mark.integration
def test_reject_all_submits_no_basket_and_verifies(tmp_path: Path) -> None:
    cfg = load_run_config(overrides={"allocation": "reject_all", "num_sessions": 3, "workers": 1})
    out = tmp_path / "reject_all"
    run_simulation(cfg, output_dir=out)
    types = {
        json.loads(line)["type"]
        for line in (out / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
    }
    assert not types & {"PROPOSAL", "VERDICT", "APPROVAL", "TXN"}
    assert (out / "signatures.jsonl").read_bytes() == b""
    assert verify_package(out).status == "PASS"
