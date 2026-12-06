"""Performance benchmark (`atlas perf`): smoke test on a short run.

Checks the harness, not the speed: every stage is timed, the timers are removed afterwards,
and timing a run does not change its logical ledger hash.
"""

import json
from pathlib import Path

from typer.testing import CliRunner

from atlas.cli import app as cli
from atlas.compliance.engine import ComplianceEngine
from atlas.evaluation.perf import STAGES, percentile, stage_timers
from atlas.ledger.writer import LedgerWriter
from atlas.orchestration import runner as runner_mod
from atlas.orchestration.config import load_run_config

ROOT = Path(__file__).resolve().parents[2]


def test_nearest_rank_percentile() -> None:
    vals = [float(v) for v in range(1, 101)]
    assert percentile(vals, 50) == 50.0
    assert percentile(vals, 95) == 95.0
    assert percentile(vals, 99) == 99.0
    assert percentile([3.0], 99) == 3.0


def test_timers_are_removed_after_the_block() -> None:
    originals = (
        vars(runner_mod)["run_single_session"],
        ComplianceEngine.evaluate_basket,
        LedgerWriter.append_record,
    )
    with stage_timers():
        assert vars(runner_mod)["run_single_session"] is not originals[0]
    assert (
        vars(runner_mod)["run_single_session"],
        ComplianceEngine.evaluate_basket,
        LedgerWriter.append_record,
    ) == originals


def test_perf_times_every_stage_and_keeps_the_hash(tmp_path: Path) -> None:
    out = tmp_path / "out"
    result = CliRunner().invoke(
        cli.app,
        [
            "perf",
            "--config",
            str(ROOT / "configs" / "sample.yaml"),
            "--workers",
            "1,2",
            "--sessions",
            "6",
            "--runs-dir",
            str(tmp_path / "runs"),
            "--out",
            str(out),
            "--name",
            "perf_smoke",
        ],
    )
    assert result.exit_code == 0, result.output
    doc = json.loads((out / "perf_smoke.json").read_text(encoding="utf-8"))
    assert doc["same_hash_for_every_worker_count"] is True
    assert [r["workers"] for r in doc["runs"]] == [1, 2]
    for run in doc["runs"]:
        assert run["run_status"] == "OK"
        assert run["stages"]["session"]["calls"] == 6
        for stage in ("session", "scenario_matrix", "decisions", "ledger_append"):
            assert stage in STAGES
            s = run["stages"][stage]
            assert 0 < s["p50_ms"] <= s["p95_ms"] <= s["p99_ms"] <= s["max_ms"]
    # Timing from outside must not change what the run writes.
    untimed = runner_mod.run_simulation(
        load_run_config(
            ROOT / "configs" / "sample.yaml", overrides={"workers": 1, "num_sessions": 6}
        ),
        output_dir=tmp_path / "untimed",
    )
    assert untimed.logical_ledger_hash == doc["runs"][0]["logical_ledger_hash"]
