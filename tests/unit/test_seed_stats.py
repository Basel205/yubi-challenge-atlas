"""Seed statistics (`atlas benchmark-stats`): bootstrap intervals, paired deltas, win counts."""

import random
from pathlib import Path

import pytest

from atlas.evaluation.benchmark import BenchmarkRun
from atlas.evaluation.metrics import ReturnStats, RunMetrics
from atlas.evaluation.seed_stats import (
    bootstrap_mean_ci,
    load_bootstrap_settings,
    load_runs,
    seed_statistics,
    write_seed_stats,
)

ROOT = Path(__file__).resolve().parents[2]


def _metrics(ret: float, dd: float) -> RunMetrics:
    return RunMetrics(
        sessions=500,
        accounts=50,
        aggregate=ReturnStats(
            annualised_return_pct=ret,
            volatility_pct=2.0,
            max_drawdown_pct=dd,
            cvar95_21s_bps=50.0,
            sharpe=ret / 2.0,
            sortino=ret,
        ),
        median_client_return_pct=ret,
        bottom_decile_client_return_pct=ret - 1,
        worst_client_drawdown_pct=dd * 2,
        total_cost_paise=0,
        cost_drag_bps_per_year=0.0,
        turnover_per_year=0.0,
        executed_transactions=0,
        withdrawal_shortfall_count=0,
        withdrawal_shortfall_paise=0,
        announced_withdrawal_shortfall_count=0,
        passive_breach_sessions=0,
        escalated_accounts=0,
        infeasible_accounts=0,
        rejected_proposals=0,
        unauthorized_executions=0,
        executed_unsuitable_trades=0,
        unmanaged_passive_breaches=0,
        verify_status="PASS",
    )


def _runs() -> list[BenchmarkRun]:
    runs = []
    for i, seed in enumerate(range(1000, 1010)):
        # atlas_cvar earns 1 point more on 9 seeds and 0.5 less on one; lower drawdown always.
        delta = -0.5 if seed == 1004 else 1.0
        runs.append(BenchmarkRun("static_policy", seed, "a" * 64, _metrics(6.0 + i / 10, 3.0)))
        runs.append(BenchmarkRun("atlas_cvar", seed, "b" * 64, _metrics(6.0 + i / 10 + delta, 2.0)))
    return runs


def _rng(seed: int) -> random.Random:
    return random.Random(seed)  # noqa: S311 - reproducible statistics, not cryptography


def test_bootstrap_interval_contains_the_mean_and_is_reproducible() -> None:
    vals = [1.0, 2.0, 3.0, 4.0, 10.0]
    a = bootstrap_mean_ci(vals, resamples=2000, rng=_rng(7), confidence=0.95)
    b = bootstrap_mean_ci(vals, resamples=2000, rng=_rng(7), confidence=0.95)
    assert a == b
    assert a[0] < 4.0 < a[1]
    assert a[0] >= 1.0 and a[1] <= 10.0


def test_constant_values_give_a_degenerate_interval() -> None:
    lo, hi = bootstrap_mean_ci([2.5] * 10, resamples=500, rng=_rng(1), confidence=0.95)
    assert lo == hi == 2.5


def test_paired_deltas_count_wins_in_the_metric_direction() -> None:
    stats = seed_statistics(_runs(), resamples=2000, seed=12345, confidence=0.95)
    paired = stats["paired_atlas_cvar_minus"]
    assert isinstance(paired, dict)
    ret = paired["static_policy"]["aggregate.annualised_return_pct"]
    assert ret["wins"] == 9
    assert ret["mean_delta"] == pytest.approx(0.85)
    assert ret["excludes_zero"] is True
    dd = paired["static_policy"]["aggregate.max_drawdown_pct"]
    assert dd["wins"] == 10  # lower drawdown is better
    assert dd["ci"] == [-1.0, -1.0]
    shortfalls = paired["static_policy"]["withdrawal_shortfall_count"]
    assert shortfalls["wins"] == 0
    assert shortfalls["ties"] == 10
    assert stats["n_seeds"] == 10


def test_statistics_are_independent_of_run_order() -> None:
    runs = _runs()
    a = seed_statistics(runs, resamples=500, seed=3, confidence=0.9)
    b = seed_statistics(list(reversed(runs)), resamples=500, seed=3, confidence=0.9)
    assert a == b


def test_markdown_bolds_intervals_that_exclude_zero(tmp_path: Path) -> None:
    stats = seed_statistics(_runs(), resamples=500, seed=1, confidence=0.95)
    _, md = write_seed_stats(stats, out_dir=tmp_path, header={"command": "x"})
    text = md.read_text(encoding="utf-8")
    assert "n = 10 seeds" in text
    assert "| static_policy | aggregate.max_drawdown_pct | lower | -1.0 | **[-1.0, -1.0]** |" in (
        text
    )


def test_bootstrap_settings_come_from_the_benchmark_config() -> None:
    assert load_bootstrap_settings(ROOT / "configs" / "benchmark.yaml") == (10000, 12345, 0.95)


def test_a_missing_package_is_an_error_not_a_smaller_sample(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="atlas_cvar_seed1000"):
        load_runs(tmp_path, strategies=["atlas_cvar"], seeds=[1000])
