"""F1 and F9 proofs, a spec-statement check, and negative controls (spec 9.1).

Each check asserts its preconditions and the *negation* of its claim, then runs Z3:

- ``proof``: must be ``unsat`` (no counterexample exists in the encoded model);
- ``negative_control``: a deliberately mutated model; must be ``sat`` (else the proof suite
  could not detect that defect, and the suite fails);
- ``finding``: the literal spec statement, which the code does not satisfy; expected ``sat``,
  reported with its counterexample.

``unknown`` (timeout or incompleteness) fails every kind of check (fail closed).
F2 to F8, infeasibility cores and the conformance module of 9.1 are not implemented.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import z3

from atlas.formal.model import (
    BPS,
    MAX_BPS,
    MAX_PAISE,
    NO_MUTATION,
    WIDTH,
    Mutation,
    RatioVars,
    accepts,
    bounds,
    const,
    make_vars,
)

Kind = Literal["proof", "negative_control", "finding"]
TIMEOUT_MS = 120_000
RANDOM_SEED = 0


@dataclass(frozen=True)
class Check:
    check_id: str
    kind: Kind
    statement: str
    build: Callable[[], tuple[list[Any], Any]]  # (assertions, model-printing vars)

    @property
    def expected(self) -> str:
        return "unsat" if self.kind == "proof" else "sat"


def _f1(
    *, mut: Mutation = NO_MUTATION, baseline_zero: bool, with_baseline: bool
) -> Callable[[], tuple[list[Any], Any]]:
    def build() -> tuple[list[Any], Any]:
        v = make_vars()
        rhs = v.lim * v.n + (v.b if with_baseline else const(0))
        pre = [bounds(v), v.applicable, accepts(v, mut)]
        if baseline_zero:
            pre.append(v.b == const(0))
        return [*pre, z3.Not(z3.ULE(const(BPS) * v.e, rhs))], v

    return build


def _f9a(width: int) -> Callable[[], tuple[list[Any], Any]]:
    def build() -> tuple[list[Any], Any]:
        v = make_vars(width)
        no_overflow = z3.And(
            z3.BVMulNoOverflow(z3.BitVecVal(BPS, width), v.e, False),
            z3.BVMulNoOverflow(v.lim, v.n, False),
            z3.BVAddNoOverflow(v.lim * v.n, v.b, False),
        )
        return [bounds(v, width), z3.Not(no_overflow)], v

    return build


def _f9b(*, strict: bool) -> Callable[[], tuple[list[Any], Any]]:
    def build() -> tuple[list[Any], Any]:
        e, n, lim = z3.Ints("E N L")
        pre = [e >= 0, e <= MAX_PAISE, n >= 1, n <= MAX_PAISE, lim >= 0, lim <= MAX_BPS]
        cross = BPS * e <= lim * n
        ratio_l, ratio_r = z3.ToReal(e) / z3.ToReal(n), z3.ToReal(lim) / BPS
        ratio = ratio_l < ratio_r if strict else ratio_l <= ratio_r
        return [*pre, cross != ratio], (e, n, lim)

    return build


CHECKS: tuple[Check, ...] = (
    Check(
        "F1",
        "proof",
        "R11-R15, R18 with no grandfather baseline (b = 0): normal-mode acceptance of the "
        "component implies 10000*E <= L*N",
        _f1(baseline_zero=True, with_baseline=False),
    ),
    Check(
        "F1-general",
        "proof",
        "R11-R15, R18 with grandfather baseline b >= 0: normal-mode acceptance implies "
        "10000*E <= L*N + b",
        _f1(baseline_zero=False, with_baseline=True),
    ),
    Check(
        "F1-literal",
        "finding",
        "Spec 9.1 F1 as written (acceptance implies 10000*E <= L*N) with b free: false when "
        "a grandfather baseline b > 0 covers the excess (spec 6.7)",
        _f1(baseline_zero=False, with_baseline=False),
    ),
    Check(
        "F9a",
        "proof",
        "Exact comparison, width: with E, N <= 2^62, L <= 10000, b <= 10000*2^62, the 128-bit "
        "products 10000*E, L*N and the sum L*N + b never overflow",
        _f9a(WIDTH),
    ),
    Check(
        "F9b",
        "proof",
        "Exact comparison, meaning: for bounded integers with N > 0, 10000*E <= L*N holds "
        "iff E/N <= L/10000 over the rationals (the N = 0 branch is separate in the code)",
        _f9b(strict=False),
    ),
    Check(
        "NC-F1-slack",
        "negative_control",
        "F1 with the gate accepting lhs <= rhs + 1 (off-by-one)",
        _f1(mut=Mutation(slack=1), baseline_zero=True, with_baseline=False),
    ),
    Check(
        "NC-F1-bps",
        "negative_control",
        "F1 with the constant 1000 instead of 10000 in the gate",
        _f1(mut=Mutation(bps=1000), baseline_zero=True, with_baseline=False),
    ),
    Check(
        "NC-F1-unknown",
        "negative_control",
        "F1 with UNKNOWN data treated as PASS (fail-open gate)",
        _f1(mut=Mutation(drop_unknown=True), baseline_zero=True, with_baseline=False),
    ),
    Check(
        "NC-F9a-width64",
        "negative_control",
        "F9a with 64-bit instead of 128-bit arithmetic",
        _f9a(64),
    ),
    Check(
        "NC-F9b-strict",
        "negative_control",
        "F9b with the ratio comparison flipped from <= to <",
        _f9b(strict=True),
    ),
)


def _model_values(model: z3.ModelRef, vars_: object) -> dict[str, str]:
    if isinstance(vars_, RatioVars):
        items = [
            ("E", vars_.e),
            ("N", vars_.n),
            ("L", vars_.lim),
            ("b", vars_.b),
            ("applicable", vars_.applicable),
            ("unknown", vars_.unknown),
        ]
    else:
        assert isinstance(vars_, tuple)
        items = [(str(x), x) for x in vars_]
    return {name: str(model.eval(x, model_completion=True)) for name, x in items}


def run_check(check: Check) -> dict[str, object]:
    # Bit-vector checks use the QF_BV solver; F9b (integers and reals) the default solver.
    is_bv = not check.check_id.endswith(("F9b", "F9b-strict"))
    solver = z3.SolverFor("QF_BV") if is_bv else z3.Solver()
    solver.set("timeout", TIMEOUT_MS)
    solver.set("random_seed", RANDOM_SEED)
    assertions, vars_ = check.build()
    solver.add(*assertions)
    start = time.perf_counter()
    result = str(solver.check())
    seconds = round(time.perf_counter() - start, 3)
    row: dict[str, object] = {
        "id": check.check_id,
        "kind": check.kind,
        "statement": check.statement,
        "expected": check.expected,
        "result": result,
        "passed": result == check.expected,
        "solver_seconds": seconds,
    }
    if result == "sat":
        row["counterexample"] = _model_values(solver.model(), vars_)
    return row


def run_all() -> dict[str, object]:
    rows = [run_check(c) for c in CHECKS]
    return {
        "z3_version": z3.get_version_string(),
        "scope": (
            "Z3 proves properties of the encoded rule model in atlas.formal.model, not the "
            "Python code. tests/formal ties the model to production and reference code by "
            "concrete conformance samples and checks that all six ratio rules use the "
            "shared predicate. F2 to F8 and infeasibility cores are not implemented."
        ),
        "all_passed": all(bool(r["passed"]) for r in rows),
        "checks": rows,
    }
