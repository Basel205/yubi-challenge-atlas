"""ADR-0010: the logical ledger hash is independent of the ephemeral key and of worker count.

The runs go through the real CLI in fresh processes, so each one draws its own OS-entropy
signing key (no injected test key). Before ADR-0010 these hashes differed on every run.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

_SESSIONS = "4"


def _cli_run(out: Path, workers: int) -> dict[str, object]:
    proc = subprocess.run(  # noqa: S603 - fixed argv: this interpreter and the atlas CLI
        [
            sys.executable,
            "-m",
            "atlas.cli.app",
            "run",
            "--out",
            str(out),
            "--workers",
            str(workers),
            "--sessions",
            _SESSIONS,
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=600,
    )
    assert proc.returncode == 0, proc.stderr
    manifest = json.loads((out / "run_manifest.json").read_text(encoding="utf-8"))
    assert isinstance(manifest, dict)
    return manifest


@pytest.mark.determinism
@pytest.mark.slow
def test_cli_runs_with_different_keys_and_workers_share_logical_hash(tmp_path: Path) -> None:
    """Two CLI runs (workers 1 and 4, distinct ephemeral keys) give one logical hash."""
    m1 = _cli_run(tmp_path / "w1", workers=1)
    m4 = _cli_run(tmp_path / "w4", workers=4)

    assert m1["key_id"] != m4["key_id"], "each CLI run must draw its own ephemeral key"
    assert m1["logical_ledger_hash"] == m4["logical_ledger_hash"]
    assert m1["evidence_hash"] != m4["evidence_hash"]  # signatures differ by key (8.3)

    ledger_w1 = (tmp_path / "w1" / "ledger.jsonl").read_bytes()
    ledger_w4 = (tmp_path / "w4" / "ledger.jsonl").read_bytes()
    assert ledger_w1 == ledger_w4
    assert b"public_key_hex" not in ledger_w1
    assert b'"key_id"' not in ledger_w1
