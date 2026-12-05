"""`atlas run-all --golden`: the golden file format and the fail-closed comparison (M4)."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from atlas.cli import app as cli

GOLDEN = Path(__file__).resolve().parents[2] / "benchmarks" / "golden" / "sample_logical_hash.txt"
HASH_A = "a" * 64
HASH_B = "b" * 64


def test_committed_golden_file_is_well_formed() -> None:
    assert len(cli._read_golden(GOLDEN)) == 64


@pytest.mark.parametrize(
    "content",
    ["", f"{HASH_A}\n{HASH_B}\n", "abc\n", HASH_A.upper() + "\n", "z" * 64 + "\n"],
)
def test_malformed_golden_file_is_rejected(tmp_path: Path, content: str) -> None:
    path = tmp_path / "golden.txt"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        cli._read_golden(path)


def _patch_pipeline(monkeypatch: pytest.MonkeyPatch, actual: str) -> None:
    def fake_run(**_: object) -> str:
        return actual

    monkeypatch.setattr(cli, "_run", fake_run)
    monkeypatch.setattr(cli, "verify", lambda _out: None)
    monkeypatch.setattr(cli, "report", lambda _out: None)


@pytest.mark.parametrize(("actual", "exit_code"), [(HASH_A, 0), (HASH_B, 4)])
def test_run_all_compares_against_golden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, actual: str, exit_code: int
) -> None:
    golden = tmp_path / "golden.txt"
    golden.write_text(f"# comment\n{HASH_A}\n", encoding="utf-8")
    _patch_pipeline(monkeypatch, actual)
    result = CliRunner().invoke(
        cli.app, ["run-all", "--out", str(tmp_path / "out"), "--golden", str(golden)]
    )
    assert result.exit_code == exit_code


def test_golden_refuses_partial_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_pipeline(monkeypatch, HASH_A)
    result = CliRunner().invoke(
        cli.app,
        ["run-all", "--out", str(tmp_path / "out"), "--golden", str(GOLDEN), "--sessions", "3"],
    )
    assert result.exit_code == 3
