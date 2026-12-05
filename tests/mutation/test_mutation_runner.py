"""The mutation runner itself: operators, stable enumeration, scoring and the equivalence table."""

import ast
from pathlib import Path

from atlas.adversarial.mutation_runner import (
    EQUIVALENT,
    TARGETS,
    MutantResult,
    build_report,
    enumerate_mutants,
    mutant_source,
)

_SRC = '''
"""Docstring 1 must not be mutated."""


def f(a: int, b: int) -> bool:
    if a <= b and b > 0:
        return a + b == 3
    return False
'''


def test_operators_and_sites_are_enumerated_stably() -> None:
    first = enumerate_mutants("m.py", _SRC)
    assert first == enumerate_mutants("m.py", _SRC)
    ops = {m.operator for m in first}
    assert {"CMP_SWAP", "ADD_SUB_SWAP", "AND_OR_SWAP", "DROP_CONJUNCT"} <= ops
    assert {"CONST_PLUS_ONE", "CONST_MINUS_ONE"} <= ops
    # Annotations and the docstring are not mutation sites.
    assert all(m.line != 2 for m in first)
    assert all("int" not in m.original for m in first)


def test_each_mutant_changes_exactly_one_site_and_still_parses() -> None:
    base = ast.dump(ast.parse(_SRC))
    sources = {mutant_source(_SRC, m.index) for m in enumerate_mutants("m.py", _SRC)}
    assert len(sources) == len(enumerate_mutants("m.py", _SRC))
    for src in sources:
        assert ast.dump(ast.parse(src)) != base


def test_comparison_swap_is_the_boundary_twin() -> None:
    muts = enumerate_mutants("m.py", _SRC)
    swap = next(m for m in muts if m.operator == "CMP_SWAP" and m.original == "a <= b")
    assert "a < b" in mutant_source(_SRC, swap.index)


def test_score_counts_timeouts_as_killed_and_excludes_equivalent_and_errors() -> None:
    def row(status: str) -> MutantResult:
        return MutantResult("m.py", 1, "CMP_SWAP", "a", "b", status, 0.0)

    rows = [row(s) for s in ("KILLED", "TIMEOUT", "SURVIVED", "EQUIVALENT", "ERROR")]
    overall = build_report(rows, [])["overall"]
    assert overall == {
        "total": 5,
        "killed": 2,
        "survived": 1,
        "equivalent": 1,
        "errors": 1,
        "score": round(2 / 3, 4),
    }


def test_every_equivalence_entry_names_a_real_mutant_and_gives_a_reason() -> None:
    root = Path(__file__).resolve().parents[2]
    by_module: dict[str, set[tuple[int, str, str]]] = {}
    for module, line, operator, mutated in EQUIVALENT:
        if module not in by_module:
            source = (root / module).read_text(encoding="utf-8")
            by_module[module] = {
                (m.line, m.operator, m.mutated) for m in enumerate_mutants(module, source)
            }
        assert (line, operator, mutated) in by_module[module], (module, line, operator)
    assert set(by_module) <= set(TARGETS)
    assert all(len(reason) > 40 for reason in EQUIVALENT.values())


def test_mutant_descriptions_are_unique_within_each_target() -> None:
    root = Path(__file__).resolve().parents[2]
    for module in TARGETS:
        mutants = enumerate_mutants(module, (root / module).read_text(encoding="utf-8"))
        keys = [(m.line, m.operator, m.mutated) for m in mutants]
        assert len(keys) == len(set(keys)), module


def test_masked_violation_constants_are_marked_equivalent() -> None:
    src = """
def g(x: int) -> object:
    a = make_result(status=RuleStatus.PASS, violation=0)
    b = make_result(status=RuleStatus.BREACH, violation=0)
    c = make_result(status=x, violation=0)
    return a, b, c
"""
    marked = {m.line for m in enumerate_mutants("m.py", src) if m.equivalent}
    assert marked == {3}
