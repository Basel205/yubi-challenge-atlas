"""No client or instrument id from any dataset appears as a literal in production code (M5).

Decision logic must work from inputs, not from the ids of the sample data. This scans every
string literal in ``src/`` (via the AST, so comments are ignored) for the id patterns the
generators use and for every id actually present in the committed datasets.
"""

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
ID_PATTERN = re.compile(r"\b(?:C|INS|OOS|OIS|ISS)\d{3,}\b")


def _dataset_ids() -> set[str]:
    ids: set[str] = set()
    for path in (ROOT / "datasets").rglob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            # instrument book: {"instruments": {id: spec}, "quarantined": ...}
            book = data.get("instruments", {})
            rows = list(book.values()) if isinstance(book, dict) else []
            ids.update(book if isinstance(book, dict) else [])
        else:
            rows = data
        for row in rows:
            if isinstance(row, dict):
                for key in ("client_id", "instrument_id", "issuer_id"):
                    if isinstance(row.get(key), str):
                        ids.add(row[key])
    return ids


def _string_literals(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


def test_dataset_ids_were_found() -> None:
    ids = _dataset_ids()
    assert any(i.startswith("C") for i in ids)
    assert len(ids) > 100


def test_no_dataset_id_literal_in_src() -> None:
    ids = _dataset_ids()
    hits: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        for line, value in _string_literals(path):
            if value in ids or ID_PATTERN.search(value):
                hits.append(f"{path.relative_to(ROOT)}:{line}: {value[:60]!r}")
    assert hits == []
