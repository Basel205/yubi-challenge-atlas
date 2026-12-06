"""Staged evidence packages (`--stage` / `ATLAS_STAGE_DIR`): written locally, copied to --out."""

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from atlas.cli import app as cli

HASH = "c" * 64


def test_without_a_stage_root_the_package_is_written_to_out(tmp_path: Path) -> None:
    out = tmp_path / "out"
    with cli._staged(out, None) as work:
        assert work == out


def test_staged_package_is_copied_byte_for_byte_and_the_stage_removed(tmp_path: Path) -> None:
    out, stage = tmp_path / "out", tmp_path / "stage"
    payload = b'{"a": 1}\n' * 1000
    with cli._staged(out, stage) as work:
        assert work != out
        assert work.parent == stage
        (work / "ledger.jsonl").write_bytes(payload)
        (work / "sub").mkdir()
        (work / "sub" / "x.json").write_bytes(b"{}")
    assert (out / "ledger.jsonl").read_bytes() == payload
    assert (out / "sub" / "x.json").read_bytes() == b"{}"
    assert list(stage.iterdir()) == []


def test_copy_never_touches_the_metadata_of_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A Docker Desktop bind-mount root refuses chmod and utime with EPERM.
    def refuse(*_: object, **__: object) -> None:
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(shutil, "copystat", refuse)
    monkeypatch.setattr(shutil, "copymode", refuse)
    out, stage = tmp_path / "out", tmp_path / "stage"
    out.mkdir()
    with cli._staged(out, stage) as work:
        (work / "summary.json").write_text("{}", encoding="utf-8")
    assert (out / "summary.json").read_text(encoding="utf-8") == "{}"


def test_evidence_of_a_failed_run_is_still_delivered(tmp_path: Path) -> None:
    out, stage = tmp_path / "out", tmp_path / "stage"
    with pytest.raises(RuntimeError, match="verify failed"), cli._staged(out, stage) as work:
        (work / "ledger.jsonl").write_text("partial\n", encoding="utf-8")
        raise RuntimeError("verify failed")
    assert (out / "ledger.jsonl").read_text(encoding="utf-8") == "partial\n"


def test_run_all_with_a_stage_reports_the_final_location(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Path] = {}

    def fake_run(*, out: Path, **_: object) -> str:
        seen["work"] = out
        (out / "ledger.jsonl").write_text("x\n", encoding="utf-8")
        return HASH

    def fake_report(results_dir: Path) -> Path:
        path = Path(results_dir) / "report.html"
        path.write_text("<html></html>", encoding="utf-8")
        return path

    monkeypatch.setattr(cli, "_run", fake_run)
    monkeypatch.setattr(cli, "verify", lambda _out: None)
    monkeypatch.setattr(cli, "write_report", fake_report)
    out, stage = tmp_path / "out", tmp_path / "stage"
    result = CliRunner().invoke(cli.app, ["run-all", "--out", str(out), "--stage", str(stage)])
    assert result.exit_code == 0, result.output
    assert seen["work"].parent == stage
    assert (out / "ledger.jsonl").is_file()
    assert (out / "report.html").is_file()
    assert str(out / "report.html") in result.output
    assert str(stage) not in result.output


def test_resume_is_never_staged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Path] = {}

    def fake_run(*, out: Path, **_: object) -> str:
        seen["work"] = out
        return HASH

    monkeypatch.setattr(cli, "_run", fake_run)
    out = tmp_path / "out"
    result = CliRunner().invoke(
        cli.app, ["run", "--out", str(out), "--resume", "--stage", str(tmp_path / "stage")]
    )
    assert result.exit_code == 0, result.output
    assert seen["work"] == out
