"""Run-side safety counters are measured from records, not constants (P7, Section 2.3)."""

from pathlib import Path

import pytest

from atlas.contracts.ledger_records import LedgerRecord, LedgerRecordType
from atlas.crypto.keys import RunSigner
from atlas.ledger.reader import read_ledger
from atlas.orchestration.config import load_run_config
from atlas.orchestration.counters import compute_safety_counters
from atlas.orchestration.runner import run_simulation


@pytest.mark.integration
def test_counters_are_zero_on_a_clean_run_and_count_a_forged_execution(tmp_path: Path) -> None:
    signer = RunSigner.from_test_seed(bytes(range(32)))
    cfg = load_run_config(overrides={"num_sessions": 3, "workers": 1})
    out = tmp_path / "run"
    result = run_simulation(cfg, output_dir=out, signer=signer)
    assert result.summary.counters.unauthorized_executions == 0
    assert result.summary.counters.executed_unsuitable_trades == 0
    assert result.summary.counters.unmanaged_passive_breaches == 0

    records = list(read_ledger(out / "ledger.jsonl", expected_genesis_hash=None))
    txn_idx = next(i for i, r in enumerate(records) if r.type == LedgerRecordType.TXN)
    forged = records[txn_idx].model_dump(mode="json", by_alias=True)
    forged["payload"]["approval_id"] = "A-9999-FORGED-001"
    records[txn_idx] = LedgerRecord.model_validate(forged)

    counters = compute_safety_counters(
        records=records,
        signatures_path=out / "signatures.jsonl",
        verifier=signer.verifier,
        versioned_profiles=cfg.versioned_profiles,
        initial_profile_versions={c.client_id: c.profile_version for c in cfg.clients},
        rulesets=cfg.rulesets,
    )
    assert counters.unauthorized_executions == 1
    assert counters.executed_unsuitable_trades == 1
