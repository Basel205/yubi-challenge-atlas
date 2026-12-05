"""Z3 proofs (spec 9.1) and the tests that tie the encoded model to the code.

- every proof is unsat and every negative control sat (``atlas prove``);
- all six ratio rules call the shared predicate the model encodes (production and reference);
- conformance: the model at concrete boundary values gives the same status as production
  (``_eval_upper_ratio`` then ``apply_grandfather_baselines``) and the reference
  (``_make_ratio_result``; it has no UNKNOWN path, so only known data is compared).
"""

import ast
import random
from pathlib import Path

import pytest

from atlas.compliance.reference import _make_ratio_result
from atlas.compliance.rules.exposure_rules import _eval_upper_ratio
from atlas.compliance.rules.registry import apply_grandfather_baselines
from atlas.compliance.ruleset import load_ruleset
from atlas.contracts.enums import RuleStatus
from atlas.formal.model import BREACH, MAX_PAISE, PASS, UNKNOWN, evaluate_status
from atlas.formal.proofs import CHECKS, run_all, run_check

ROOT = Path(__file__).resolve().parents[2]
RATIO_RULES = {"R11", "R12", "R13", "R14", "R15", "R18"}
STATUS = {RuleStatus.PASS: PASS, RuleStatus.BREACH: BREACH, RuleStatus.UNKNOWN: UNKNOWN}
RULESET = load_ruleset(ROOT / "policies" / "ruleset_v1.yaml")
R11 = next(r for r in RULESET.rules if r.id == "R11")


def test_fast_checks_pass() -> None:
    for check in CHECKS:
        row = run_check(check)
        assert row["passed"], row


def test_report_shape() -> None:
    report = run_all()
    assert report["all_passed"], report
    rows = report["checks"]
    assert isinstance(rows, list)
    assert {r["kind"] for r in rows} == {"proof", "negative_control", "finding"}
    literal = next(r for r in rows if r["id"] == "F1-literal")
    assert int(literal["counterexample"]["b"]) > 0  # only a grandfather baseline breaks it


def _calls_in(path: Path, func: str) -> set[str]:
    """Rule ids passed as ``rule_id=`` or found in branches that call ``func``."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == func:
            for kw in node.keywords:
                if kw.arg in ("rule_id", "breach_reason") and isinstance(kw.value, ast.Constant):
                    out.add(str(kw.value.value).split(".")[0])
    return out


def test_all_ratio_rules_use_the_modelled_predicate() -> None:
    prod = _calls_in(ROOT / "src/atlas/compliance/rules/exposure_rules.py", "_eval_upper_ratio")
    ref = _calls_in(ROOT / "src/atlas/compliance/reference.py", "_make_ratio_result")
    assert prod >= RATIO_RULES
    assert ref >= RATIO_RULES


def _production(e: int, n: int, lim: int | None, b: int, unknown: bool) -> int:
    raw = _eval_upper_ratio(
        rule_id="R11",
        rule_version=R11.version,
        key="",
        exposure_paise=e,
        limit_bps=lim,
        nav_paise=n,
        data_unknown=unknown,
        ok_reason="R11.PASS",
        not_app_reason="R11.NOT_APPLICABLE",
        breach_reason="R11.GROWTH_EXCEEDED",
        unknown_reason="R11.DATA_UNKNOWN",
    )
    (res,) = apply_grandfather_baselines([raw], {"R11|": b} if b else {}, ruleset=RULESET)
    return STATUS[res.status]


def _reference(e: int, n: int, lim: int, b: int) -> int:
    res = _make_ratio_result(
        rule_def=R11,
        key="",
        exposure_paise=e,
        limit_bps=lim,
        nav_paise=n,
        breach_reason="R11.GROWTH_EXCEEDED",
        ok_reason="R11.PASS",
        grandfather_baseline={"R11|": b} if b else {},
    )
    return STATUS[res.status]


def _samples() -> list[tuple[int, int, int | None, int, bool]]:
    rng = random.Random(91)  # noqa: S311 - deterministic test samples
    out: list[tuple[int, int, int | None, int, bool]] = []
    for _ in range(300):
        n = rng.choice([0, 1, rng.randrange(1, 10**9), rng.randrange(1, MAX_PAISE + 1)])
        lim = rng.choice([0, 1, 10_000, rng.randrange(0, 10_001)])
        rhs = lim * n
        # exposure placed at the boundary 10000*E vs L*N when possible
        e = rng.choice([0, rhs // 10_000, rhs // 10_000 + 1, rng.randrange(0, 10**9)])
        e = min(e, MAX_PAISE)
        raw = max(0, 10_000 * e - rhs) if n > 0 else (10_000 * e if e > 0 else 0)
        b = rng.choice([0, 0, raw, max(0, raw - 1), raw + 1])
        out.append((e, n, lim, b, False))
    out += [(5, 100, None, 0, False), (5, 100, 100, 0, True), (0, 0, 100, 0, False)]
    return out


@pytest.mark.parametrize("sample", _samples())
def test_conformance(sample: tuple[int, int, int | None, int, bool]) -> None:
    e, n, lim, b, unknown = sample
    model = evaluate_status(e=e, n=n, lim=lim, b=b, unknown=unknown)
    assert model == _production(e, n, lim, b, unknown)
    if lim is not None and not unknown:
        assert model == _reference(e, n, lim, b)
