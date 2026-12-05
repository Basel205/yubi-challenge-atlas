"""scripts/check_submission_words.py enforces the 800-token limit on the whole file (13.3)."""

from pathlib import Path

from scripts.check_submission_words import main


def test_within_limit_passes(tmp_path: Path) -> None:
    p = tmp_path / "S.md"
    p.write_text("# Title\n\n" + "word " * 798, encoding="utf-8")
    assert main([str(p)]) == 0


def test_over_limit_fails(tmp_path: Path) -> None:
    p = tmp_path / "S.md"
    p.write_text("word " * 801, encoding="utf-8")
    assert main([str(p)]) == 1


def test_missing_file_fails(tmp_path: Path) -> None:
    assert main([str(tmp_path / "absent.md")]) == 2
