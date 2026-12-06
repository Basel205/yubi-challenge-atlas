"""Stress matrix (`atlas stress`): every shipped scenario, compressed into a short run.

The shipped scenarios start their shocks at sessions 100-300. Each test rescales a scenario's
timeline into the first sessions, so a short run still crosses every shock, then checks that
the run completes, the independent verifier passes, and the recomputed safety counters are 0.
"""

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from atlas.cli import app as cli
from atlas.evaluation.stress import STRESS_SCENARIOS, run_stress_scenario, write_stress_summary

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = ROOT / "datasets" / "synthetic" / "scenarios"
SESSIONS = 40
FIRST, SPAN = 3, 30  # every event lands in sessions 3..33


def _compress(scenario: str, dst: Path) -> None:
    """Rescale every session number in a scenario into FIRST..FIRST+SPAN."""
    doc = yaml.safe_load((SCENARIOS / f"{scenario}.yaml").read_text(encoding="utf-8"))
    starts = [int(s["at_session"]) for s in doc.get("shocks", [])]
    starts += [int(r["from_session"]) for r in doc.get("regime_schedule", [])]
    lo = min(starts, default=0)
    hi = max(starts, default=lo)
    scale = SPAN / max(1, hi - lo)

    def at(s: int) -> int:
        return FIRST + round((s - lo) * scale)

    def length(n: int) -> int:
        return max(1, round(n * scale))

    for shock in doc.get("shocks", []):
        shock["at_session"] = at(int(shock["at_session"]))
        for key in ("duration", "ramp_sessions"):
            if key in shock:
                shock[key] = length(int(shock[key]))
    for reg in doc.get("regime_schedule", []):
        start = at(int(reg["from_session"]))
        reg["to_session"] = start + length(int(reg["to_session"]) - int(reg["from_session"]))
        reg["from_session"] = start
    (dst / f"{scenario}.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


@pytest.mark.slow
@pytest.mark.parametrize("scenario", STRESS_SCENARIOS)
def test_compressed_scenario_runs_verifies_and_executes_no_violation(
    scenario: str, tmp_path: Path
) -> None:
    scenarios_dir = tmp_path / "scenarios"
    scenarios_dir.mkdir()
    _compress(scenario, scenarios_dir)
    doc = run_stress_scenario(
        config=ROOT / "configs" / "sample.yaml",
        scenario=scenario,
        runs_dir=tmp_path / "runs",
        out_dir=tmp_path / "out",
        sessions=SESSIONS,
        workers=1,
        scenarios_dir=scenarios_dir,
    )
    assert doc["run_status"] == "OK"
    assert doc["verify_status"] == "PASS", doc["checks"]
    metrics = doc["metrics"]
    assert isinstance(metrics, dict)
    assert metrics["sessions"] == SESSIONS
    assert metrics["unauthorized_executions"] == 0
    assert metrics["executed_unsuitable_trades"] == 0
    assert metrics["unmanaged_passive_breaches"] == 0
    assert (tmp_path / "out" / "stress" / f"{scenario}.json").is_file()


def test_unknown_scenario_is_an_input_error(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        cli.app,
        ["stress", "--scenarios", "no_such_scenario", "--out", str(tmp_path / "out")],
    )
    assert result.exit_code == 3
    assert "unknown scenario" in result.output


def _fake_doc(scenario: str) -> dict[str, object]:
    stats = {
        "annualised_return_pct": 7.25,
        "volatility_pct": 1.5,
        "max_drawdown_pct": 0.8,
        "cvar95_21s_bps": 40.0,
    }
    return {
        "scenario": scenario,
        "run_status": "OK",
        "verify_status": "PASS",
        "run_seconds": 1.0,
        "verify_seconds": 0.5,
        "checks": {"V1": "PASS", "V2": "PASS"},
        "metrics": {
            "sessions": 500,
            "aggregate": stats,
            "unauthorized_executions": 0,
            "executed_unsuitable_trades": 0,
            "unmanaged_passive_breaches": 0,
            "passive_breach_sessions": 3,
            "escalated_accounts": 1,
            "infeasible_accounts": 0,
            "executed_transactions": 12,
            "withdrawal_shortfall_count": 2,
            "announced_withdrawal_shortfall_count": 0,
        },
    }


def test_summary_is_built_from_per_scenario_files_in_matrix_order(tmp_path: Path) -> None:
    per = tmp_path / "stress"
    per.mkdir()
    for name in ("systemic_combined", "baseline", "rate_shock"):
        (per / f"{name}.json").write_text(json.dumps(_fake_doc(name)), encoding="utf-8")
    json_path, md_path = write_stress_summary(tmp_path, {"command": "atlas stress"})
    doc = json.loads(json_path.read_text(encoding="utf-8"))
    assert [d["scenario"] for d in doc["scenarios"]] == [
        "baseline",
        "rate_shock",
        "systemic_combined",
    ]
    md = md_path.read_text(encoding="utf-8")
    assert "| baseline | PASS | 2/2 | 0/0/0 | 3 | 1 | 0 | 12 | 0/2 | 7.25 | 0.80 | 40 |\n" in md
    assert "- command: `atlas stress`" in md
    assert "- sessions: `500`" in md
    assert doc["header"]["sessions"] == 500
