"""Independent verifier tests, including a ledger tamper negative control."""

from pathlib import Path

import pytest

from atlas.crypto.keys import RunSigner
from atlas.orchestration.config import load_run_config
from atlas.orchestration.runner import run_simulation
from atlas.verifier import verify_package


@pytest.fixture()
def evidence_dir(tmp_path: Path) -> Path:
    """Generate a compact deterministic evidence package for verifier checks."""
    cfg = load_run_config(overrides={"num_sessions": 1, "workers": 1})
    out = tmp_path / "evidence"
    run_simulation(cfg, output_dir=out, signer=RunSigner.from_test_seed(bytes(range(32))))
    return out


@pytest.mark.independent_verification
def test_independent_verifier_accepts_valid_evidence(evidence_dir: Path) -> None:
    """V1, V3, and V12 pass against untouched evidence."""
    assert verify_package(evidence_dir).status == "PASS"


@pytest.mark.independent_verification
def test_independent_verifier_detects_ledger_tamper(evidence_dir: Path) -> None:
    """Changing a stored record fails V1 at the tampered sequence."""
    ledger = evidence_dir / "ledger.jsonl"
    text = ledger.read_text(encoding="utf-8")
    ledger.write_text(text.replace('"seq":1', '"seq":2', 1), encoding="utf-8")
    report = verify_package(evidence_dir)
    assert report.status == "FAIL"
    assert report.checks[0].name == "V1_LEDGER_CHAIN"
