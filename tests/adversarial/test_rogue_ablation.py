"""Rogue-agent ablation (spec 9.4): gate on executes no violation; gate off would."""

from pathlib import Path

import pytest

from atlas.adversarial.rogue_agents import ATTACK_KINDS, ROGUE_EVERY_SESSIONS, select_attack
from atlas.evaluation.ablation import run_ablation, write_ablation
from atlas.orchestration.config import load_run_config

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs" / "ablation_rogue.yaml"


def test_schedule_is_deterministic_and_covers_every_kind() -> None:
    hits = [select_attack(s, 0) for s in range(0, ROGUE_EVERY_SESSIONS * len(ATTACK_KINDS))]
    kinds = [k for k in hits if k is not None]
    assert len(kinds) == len(ATTACK_KINDS)
    assert set(kinds) == set(ATTACK_KINDS)
    assert select_attack(1, 0) is None
    assert select_attack(4, 1) is not None


def test_rogue_strategy_is_accepted() -> None:
    cfg = load_run_config(CONFIG, overrides={"num_sessions": 2})
    assert cfg.strategy == "rogue"


@pytest.fixture(scope="module")
def report(tmp_path_factory: pytest.TempPathFactory) -> dict[str, object]:
    run_dir = tmp_path_factory.mktemp("rogue")
    return run_ablation(config=CONFIG, run_dir=run_dir / "run", sessions=10, workers=1)


def test_gate_on_executes_no_violation(report: dict[str, object]) -> None:
    assert report["verify_status"] == "PASS"
    assert report["gate_on_verifier_counters"] == {
        "unauthorized_executions": 0,
        "executed_unsuitable_trades": 0,
        "unmanaged_passive_breaches": 0,
    }
    totals = report["totals"]
    assert isinstance(totals, dict)
    assert totals["gate_on_executed_with_new_breach"] == 0


def test_gate_off_would_execute_violations(report: dict[str, object]) -> None:
    totals = report["totals"]
    assert isinstance(totals, dict)
    assert totals["built"] > 0
    assert totals["gate_off_executed_unauthorized"] == totals["built"]
    assert totals["gate_off_executed_with_new_breach"] > 0


def test_rejections_are_not_conflated_with_prevented_executions(
    report: dict[str, object],
) -> None:
    totals = report["totals"]
    assert isinstance(totals, dict)
    decided = (
        totals["gate_on_prefilter_dropped"]
        + totals["gate_on_gate_rejected"]
        + totals["gate_on_approved"]
    )
    assert decided == totals["built"]
    assert totals["gate_on_executed"] <= totals["gate_on_approved"]


def test_write_ablation(report: dict[str, object], tmp_path: Path) -> None:
    json_path, md_path = write_ablation(report, out_dir=tmp_path, header={"command": "x"})
    assert json_path.is_file()
    assert "Executed violations per mode" in md_path.read_text(encoding="utf-8")
