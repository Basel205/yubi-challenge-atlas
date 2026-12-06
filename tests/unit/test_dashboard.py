"""dashboard.html: offline, self-contained, built only from the benchmark result files."""

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from atlas.cli.app import app
from atlas.reporting.dashboard import collect_dashboard, render_dashboard, write_dashboard

_EVIL = "</script><img src=x onerror=alert(1)><!--"


def _scenario(name: str, unauthorized: int, breaches: int) -> dict[str, object]:
    return {
        "scenario": name,
        "run_status": "OK",
        "verify_status": "PASS",
        "checks": {"V1_LEDGER_CHAIN": "PASS", "V2_CHECKPOINTS": "PASS"},
        "metrics": {
            "sessions": 500,
            "aggregate": {
                "annualised_return_pct": 2.3154,
                "volatility_pct": 0.1712,
                "max_drawdown_pct": 0.1734,
                "cvar95_21s_bps": 10.68,
                "sharpe": 13.3759,
                "sortino": 81.5387,
            },
            "unauthorized_executions": unauthorized,
            "executed_unsuitable_trades": 0,
            "unmanaged_passive_breaches": 0,
            "passive_breach_sessions": breaches,
            "escalated_accounts": 0,
            "infeasible_accounts": 0,
            "executed_transactions": 900,
            "withdrawal_shortfall_count": 32,
        },
    }


def _write(path: Path, doc: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")


@pytest.fixture
def full(tmp_path: Path) -> Path:
    root = tmp_path / "results"
    _write(
        root / "stress.json",
        {
            "header": {"command": "atlas stress --config configs/sample.yaml " + _EVIL},
            "scenarios": [_scenario("baseline", 0, 419), _scenario("rate_shock", 0, 1264)],
        },
    )
    stat = {"mean": 2.3154, "ci": [2.1, 2.5], "min": 1.9, "max": 2.7}
    _write(
        root / "seed_stats.json",
        {
            "header": {"command": "atlas benchmark-stats --runs-dir results/benchmark_runs"},
            "n_seeds": 10,
            "seeds": list(range(1000, 1010)),
            "bootstrap": {"resamples": 10000, "seed": 7, "confidence": 0.95},
            "directions": {"aggregate.annualised_return_pct": "higher"},
            "per_strategy": {
                s: {"aggregate.annualised_return_pct": stat}
                for s in ("reject_all", "static_policy", "atlas_cvar", "atlas_mv")
            },
            "paired_atlas_cvar_minus": {
                "static_policy": {
                    "aggregate.annualised_return_pct": {
                        "mean_delta": 0.4321,
                        "ci": [0.1, 0.8],
                        "wins": 9,
                        "ties": 0,
                        "excludes_zero": True,
                    }
                }
            },
        },
    )
    _write(
        root / "quick_benchmark.json",
        {
            "header": {"command": "atlas benchmark"},
            "runs": [],
            "paired_deltas_atlas_cvar_minus": {},
        },
    )
    _write(
        root / "ablation.json",
        {
            "header": {"command": "atlas ablation --config configs/ablation_rogue.yaml"},
            "per_kind": {"CONCENTRATION": {"built": 415, "gate_on_executed": 0}},
            "totals": {"built": 3711, "gate_on_executed": 0},
        },
    )
    _write(
        root / "perf.json",
        {
            "header": {"command": "atlas perf --workers 1,2"},
            "same_hash_for_every_worker_count": True,
            "runs": [
                {"workers": 1, "speedup_vs_first": 1.0},
                {"workers": 2, "speedup_vs_first": 1.87},
            ],
        },
    )
    return root


def _embedded(doc: str) -> dict[str, object]:
    m = re.search(r'<script type="application/json" id="atlas-data">(.*?)</script>', doc, re.S)
    assert m is not None
    data = json.loads(m.group(1))
    assert isinstance(data, dict)
    return data


def _assert_offline(doc: str) -> None:
    assert "default-src 'none'" in doc
    assert 'http-equiv="Content-Security-Policy"' in doc
    assert "http://" not in doc and "https://" not in doc
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", doc, re.I)
    assert not re.search(r"\bfetch\(|XMLHttpRequest|import\(|@import|url\(", doc)


def test_full_dashboard_embeds_the_files_unchanged(full: Path) -> None:
    doc = render_dashboard(full)
    _assert_offline(doc)
    data = _embedded(doc)
    for name, key in (
        ("stress.json", "stress"),
        ("seed_stats.json", "seed_stats"),
        ("quick_benchmark.json", "quick_benchmark"),
        ("ablation.json", "ablation"),
    ):
        assert data[key] == json.loads((full / name).read_text(encoding="utf-8")), name
    perf = data["perf"]
    assert isinstance(perf, list) and len(perf) == 1
    assert perf[0]["runs"][1]["speedup_vs_first"] == 1.87
    assert perf[0]["file"] == "perf.json"


def test_safety_totals_are_summed_from_the_scenarios(full: Path) -> None:
    safety = collect_dashboard(full)["safety"]
    assert safety == {
        "unauthorized_executions": 0,
        "executed_unsuitable_trades": 0,
        "unmanaged_passive_breaches": 0,
        "scenarios": 2,
        "scenarios_verified": 2,
        "checks_total": 4,
        "checks_passed": 4,
    }
    doc = json.loads((full / "stress.json").read_text(encoding="utf-8"))
    doc["scenarios"][1]["metrics"]["unauthorized_executions"] = 3
    _write(full / "stress.json", doc)
    assert collect_dashboard(full)["safety"]["unauthorized_executions"] == 3  # type: ignore[index]


def test_a_missing_counter_is_unknown_not_zero(full: Path) -> None:
    doc = json.loads((full / "stress.json").read_text(encoding="utf-8"))
    del doc["scenarios"][0]["metrics"]["executed_unsuitable_trades"]
    _write(full / "stress.json", doc)
    safety = collect_dashboard(full)["safety"]
    assert isinstance(safety, dict)
    assert safety["executed_unsuitable_trades"] is None
    assert safety["unauthorized_executions"] == 0


def test_per_scenario_files_are_used_without_stress_json(full: Path) -> None:
    (full / "stress.json").unlink()
    _write(full / "stress" / "baseline.json", _scenario("baseline", 0, 419))
    stress = collect_dashboard(full)["stress"]
    assert isinstance(stress, dict)
    assert stress["header"] is None
    assert [s["scenario"] for s in stress["scenarios"]] == ["baseline"]


def test_every_file_missing_renders_with_no_numbers(tmp_path: Path) -> None:
    data = collect_dashboard(tmp_path)
    assert data == {
        "stress": None,
        "safety": None,
        "seed_stats": None,
        "quick_benchmark": None,
        "ablation": None,
        "perf": [],
    }
    doc = render_dashboard(tmp_path)
    _assert_offline(doc)
    assert "Not produced in this build" in doc


def test_no_raw_less_than_reaches_the_script_element(full: Path) -> None:
    doc = render_dashboard(full)
    m = re.search(r'<script type="application/json" id="atlas-data">(.*?)</script>', doc, re.S)
    assert m is not None
    assert "<" not in m.group(1)
    assert _EVIL not in doc
    # The string survives intact as data, to be escaped again when the page inserts it.
    stress = _embedded(doc)["stress"]
    assert isinstance(stress, dict)
    assert _EVIL in stress["header"]["command"]


def test_cli_writes_the_dashboard(full: Path, tmp_path: Path) -> None:
    out = tmp_path / "out" / "dashboard.html"
    result = CliRunner().invoke(app, ["dashboard", "--results", str(full), "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert out.is_file()
    assert write_dashboard(full, out) == out
