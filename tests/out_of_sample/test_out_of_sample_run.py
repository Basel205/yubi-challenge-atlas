"""Out-of-sample run (spec 7.10, HANDOFF M5).

``configs/out_of_sample.yaml`` uses a different master seed (7777), a different universe (OOS*
instruments in other sectors), different clients and the OOS stress scenario. The same code
must trade on it, pass the independent verifier and report zero safety violations. The test
runs the first 30 sessions to stay fast; the full 500-session result is recorded in
WORKSTREAM_STATUS.md with the command that produced it.
"""

import json
from pathlib import Path

import pytest

from atlas.crypto.keys import RunSigner
from atlas.orchestration.config import load_run_config
from atlas.orchestration.runner import run_simulation
from atlas.verifier import verify_package

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs" / "out_of_sample.yaml"


@pytest.mark.integration
def test_out_of_sample_run_verifies_with_zero_violations(tmp_path: Path) -> None:
    cfg = load_run_config(CONFIG, overrides={"num_sessions": 30, "workers": 2})
    assert cfg.master_seed != load_run_config(overrides={"num_sessions": 1}).master_seed
    out = tmp_path / "oos"
    result = run_simulation(cfg, output_dir=out, signer=RunSigner.from_test_seed(bytes(32)))
    assert result.manifest.status == "OK"
    counters = result.summary.counters
    assert counters.unauthorized_executions == 0
    assert counters.executed_unsuitable_trades == 0
    assert counters.unmanaged_passive_breaches == 0

    report = verify_package(out)
    assert report.status == "PASS", [c for c in report.checks if c.status != "PASS"]

    # Non-vacuous: the run traded, and only in out-of-sample instruments.
    traded: set[str] = set()
    for line in (out / "ledger.jsonl").read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        if rec["type"] == "TXN":
            traded.update(leg["instrument_id"] for leg in rec["payload"]["legs"])
    assert traded
    assert all(i.startswith("OOS") for i in traded), sorted(traded)[:5]
