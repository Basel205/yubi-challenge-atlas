"""The verifier must not import production logic (Section 9.3): only ``atlas.contracts``."""

import ast
from pathlib import Path

import pytest

VERIFIER_DIR = Path(__file__).resolve().parents[2] / "src" / "atlas" / "verifier"
ALLOWED_PREFIXES = ("atlas.contracts", "atlas.verifier")


@pytest.mark.independent_verification
def test_verifier_imports_only_contracts_and_itself() -> None:
    offenders: list[str] = []
    for path in sorted(VERIFIER_DIR.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                names = [node.module]
            for name in names:
                if name.startswith("atlas") and not name.startswith(ALLOWED_PREFIXES):
                    offenders.append(f"{path.name}: {name}")
    assert offenders == []
