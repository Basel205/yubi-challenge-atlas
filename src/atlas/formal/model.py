"""Z3 encoding of the upper-bound ratio rules R11 to R15 and R18 (spec 9.1).

The six rules share one predicate. In production it is
``compliance.rules.exposure_rules._eval_upper_ratio`` followed by
``compliance.rules.registry.apply_grandfather_baselines``; in the clean-room reference it is
``compliance.reference._make_ratio_result``. This module encodes that predicate:

- ``L`` absent (not applicable): PASS;
- data unknown: UNKNOWN;
- ``N <= 0``: BREACH with violation ``10000*E`` if ``E > 0``, else PASS;
- otherwise raw violation ``max(0, 10000*E - L*N)``;
- grandfather baseline ``b``: effective violation ``max(0, raw - b)``; BREACH iff it is > 0.

The gate's normal-mode accept predicate for one component is ``status == PASS`` (the gate
rejects on BREACH and on UNKNOWN). Quantities are 128-bit bit-vectors with explicit bounds
asserted as preconditions; all comparisons are unsigned after the bounds are asserted.
"""

from __future__ import annotations

from dataclasses import dataclass

import z3

WIDTH = 128
BPS = 10_000
MAX_PAISE = 2**62
MAX_BPS = 10_000
MAX_BASELINE = BPS * MAX_PAISE  # a violation is at most 10000 * E

PASS, BREACH, UNKNOWN = 0, 1, 2


@dataclass(frozen=True)
class Mutation:
    """Deliberate model changes used by the negative controls (all off for the real model)."""

    bps: int = BPS
    slack: int = 0  # accept when lhs <= rhs + slack
    drop_unknown: bool = False  # treat unknown data as PASS
    drop_nonpositive_nav: bool = False  # skip the N <= 0 branch


NO_MUTATION = Mutation()


@dataclass(frozen=True)
class RatioVars:
    """Symbolic inputs of one ratio-rule component."""

    e: z3.BitVecRef  # exposure paise
    n: z3.BitVecRef  # NAV paise
    lim: z3.BitVecRef  # limit bps
    b: z3.BitVecRef  # grandfather baseline
    applicable: z3.BoolRef
    unknown: z3.BoolRef


def bv(name: str, width: int = WIDTH) -> z3.BitVecRef:
    return z3.BitVec(name, width)


def const(value: int, width: int = WIDTH) -> z3.BitVecNumRef:
    return z3.BitVecVal(value, width)


# Natural widths of the bounded inputs: 2^62 needs 63 bits, 10_000 needs 14, 10000*2^62 < 2^76.
NATURAL_BITS = {"E": 63, "N": 63, "L": 14, "b": 76}


def _input(name: str, width: int) -> z3.BitVecRef:
    """Input declared at its natural width and zero-extended (smaller multiplier circuits).

    The bounds are still asserted in full by :func:`bounds`; zero-extension only removes
    bits the bounds already force to zero.
    """
    bits = min(NATURAL_BITS[name], width)
    return z3.ZeroExt(width - bits, bv(name, bits))


def make_vars(width: int = WIDTH) -> RatioVars:
    return RatioVars(
        e=_input("E", width),
        n=_input("N", width),
        lim=_input("L", width),
        b=_input("b", width),
        applicable=z3.Bool("applicable"),
        unknown=z3.Bool("unknown"),
    )


def bounds(v: RatioVars, width: int = WIDTH) -> z3.BoolRef:
    """Input bounds of spec 9.1 (unsigned)."""
    return z3.And(
        z3.ULE(v.e, const(MAX_PAISE, width)),
        z3.ULE(v.n, const(MAX_PAISE, width)),
        z3.ULE(v.lim, const(MAX_BPS, width)),
        z3.ULE(v.b, const(MAX_BASELINE, width)),
    )


def status(v: RatioVars, mut: Mutation = NO_MUTATION, width: int = WIDTH) -> z3.ExprRef:
    """Effective status (PASS/BREACH/UNKNOWN) of one component, as a 2-bit term."""
    zero = const(0, width)
    lhs = const(mut.bps, width) * v.e
    rhs = v.lim * v.n
    raw_pos = z3.UGT(lhs, rhs + const(mut.slack, width))
    raw = z3.If(raw_pos, lhs - rhs, zero)
    if not mut.drop_nonpositive_nav:
        # N is unsigned and bounded, so N <= 0 means N == 0
        raw = z3.If(v.n == zero, z3.If(z3.UGT(v.e, zero), lhs, zero), raw)
    eff_breach = z3.UGT(raw, v.b)
    s_pass, s_breach, s_unknown = (z3.BitVecVal(x, 2) for x in (PASS, BREACH, UNKNOWN))
    known = z3.If(eff_breach, s_breach, s_pass)
    unknown_status = s_pass if mut.drop_unknown else s_unknown
    return z3.If(z3.Not(v.applicable), s_pass, z3.If(v.unknown, unknown_status, known))


def accepts(v: RatioVars, mut: Mutation = NO_MUTATION, width: int = WIDTH) -> z3.BoolRef:
    """Gate normal-mode accept predicate restricted to this component."""
    return status(v, mut, width) == z3.BitVecVal(PASS, 2)


def evaluate_status(*, e: int, n: int, lim: int | None, b: int, unknown: bool) -> int:
    """Evaluate the model at concrete values (used by the conformance tests)."""
    v = make_vars()
    subs = [
        (v.e, const(e)),
        (v.n, const(n)),
        (v.lim, const(lim or 0)),
        (v.b, const(b)),
        (v.applicable, z3.BoolVal(lim is not None)),
        (v.unknown, z3.BoolVal(unknown)),
    ]
    out = z3.simplify(z3.substitute(status(v), *subs))
    return int(out.as_long())
