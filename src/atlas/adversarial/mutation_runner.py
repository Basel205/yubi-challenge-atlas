"""AST mutation runner (spec 9.5): one mutation per run, targeted tests, honest score.

No external mutation tool. For each target module the runner lists every mutation site in a
fixed order, writes one mutant at a time into a private copy of ``src/atlas`` and runs that
target's test subset with ``PYTHONPATH`` pointing at the copy. A mutant is *killed* when the
tests fail or time out, and *survives* when they pass. Survivors are listed in the report; the
ones reviewed as behaviour-preserving are marked equivalent with a one-line reason in
``EQUIVALENT``, and the score is ``killed / (total - equivalent)``.

Operators: ``<``/``<=`` and ``>``/``>=`` swaps, ``==``/``!=`` swap, ``+``/``-`` swap,
``and``/``or`` swap, removal of one conjunct of an ``and``, integer constant plus or minus one,
and "return PASS" (``RuleStatus.BREACH`` or ``RuleStatus.UNKNOWN`` replaced by
``RuleStatus.PASS``; a returned failure code string replaced by ``None``).
"""

import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

# Target module (relative to the repository root) -> test files that should kill its mutants.
_RULE_TESTS = (
    "tests/unit/test_compliance_rules.py",
    "tests/differential/test_compliance_differential.py",
    "tests/data_quality/test_compliance_data_quality.py",
    "tests/rule_changes/test_rule_change_grandfather.py",
    "tests/mutation/test_rule_boundaries.py",
    "tests/mutation/test_rule_edges.py",
    "tests/mutation/test_cure_and_pro_rata.py",
)
_ACCOUNTING_TESTS = (
    "tests/property/test_accounting_properties.py",
    "tests/mutation/test_accounting_ledger.py",
)
_LEDGER_TESTS = (
    "tests/determinism/test_ledger_replay_and_recovery.py",
    "tests/mutation/test_accounting_ledger.py",
)
_MONEY_TESTS = (
    "tests/unit/test_core_money_and_decimal.py",
    "tests/unit/test_pricing_fixtures.py",
    "tests/mutation/test_money_boundaries.py",
    "tests/property/test_accounting_properties.py",
)
TARGETS: dict[str, tuple[str, ...]] = {
    "src/atlas/compliance/rules/eligibility_rules.py": _RULE_TESTS,
    "src/atlas/compliance/rules/exposure_rules.py": _RULE_TESTS,
    "src/atlas/compliance/rules/lifecycle_rules.py": _RULE_TESTS,
    "src/atlas/compliance/rules/liquidity_rules.py": _RULE_TESTS,
    "src/atlas/compliance/rules/risk_rules.py": _RULE_TESTS,
    "src/atlas/compliance/rules/trade_rules.py": _RULE_TESTS,
    "src/atlas/compliance/rules/registry.py": _RULE_TESTS,
    "src/atlas/compliance/cure_validation.py": _RULE_TESTS,
    "src/atlas/liquidity/pro_rata.py": (
        "tests/multi_account/test_liquidity_clearing.py",
        "tests/independent_verification/test_v9_differential.py",
        "tests/mutation/test_cure_and_pro_rata.py",
    ),
    "src/atlas/execution/validation.py": (
        "tests/invariants/test_toctou_and_r05.py",
        "tests/unit/test_crypto_approvals.py",
        "tests/mutation/test_r05_order.py",
    ),
    "src/atlas/accounting/postings.py": _ACCOUNTING_TESTS,
    "src/atlas/accounting/reconciliation.py": _ACCOUNTING_TESTS,
    "src/atlas/accounting/journal.py": _ACCOUNTING_TESTS,
    "src/atlas/accounting/nav.py": _ACCOUNTING_TESTS,
    "src/atlas/ledger/records.py": _LEDGER_TESTS,
    "src/atlas/ledger/reader.py": _LEDGER_TESTS,
    "src/atlas/ledger/recovery.py": _LEDGER_TESTS,
    "src/atlas/ledger/writer.py": _LEDGER_TESTS,
    "src/atlas/ledger/checkpoints.py": _LEDGER_TESTS,
    "src/atlas/ledger/replay.py": _LEDGER_TESTS,
    "src/atlas/core/money.py": _MONEY_TESTS,
}

_ZERO_VIOLATION = (
    "make_result forces violation to 0 unless the status is BREACH, so the constant on a PASS or "
    "UNKNOWN result is never observed"
)
_R05_RECHECKED = (
    "check_unconsumed compares the reservation's instrument_id and side with the leg's again, so "
    "dropping either pre-filter conjunct leaves the verdict unchanged"
)
_R09_REDUNDANT = (
    "equivalent under schema-validated inputs: max_tenor_months is at least 1 (ge=1), so "
    "rem_days * 12 > limit * 365 already implies rem_days > 30 and the rem_days > 0 guard "
    "cannot change the outcome"
)
_ZERO_BASELINE = (
    "a missing baseline key defaults to 0; a default of -1 is also <= 0 and skips the "
    "subtraction the same way"
)
_LEG_QTY_POSITIVE = (
    "equivalent under schema-validated inputs: TradeLeg.quantity is at least 1 (gt=0), so "
    "quantity > allowed gives the same answer for a default of 0 or -1"
)
_PRICE_SANITY_FIRST = (
    "effective_price_state already returns INVALID for a dirty price <= 0 (is_quote_price_sane), "
    "so R04's own repeat of that test cannot change the outcome"
)
_ZERO_NAV_LIMIT = (
    "at a NAV of exactly 0 the limit expression limit * NAV is 0, the same as the else value, so "
    "moving the boundary to include 0 changes nothing"
)
_ZERO_NAV_BRANCH = (
    "at a NAV of exactly 0 the general branch computes limit * 0 = 0 and gives the same status, "
    "measure, limit and violation as the non-positive-NAV branch"
)
_UNIVERSE_IN_BOOK = (
    "evaluate_eligibility_rules indexes book[iid] for every universe id before this filter runs, "
    "so an id outside the book raises first and the guard cannot change the outcome"
)

_CURE_PURPOSE_IMPLIED = (
    "outside a breach state is_cure_mode holds only for a CURE or EXIT basket, so the purpose "
    "conjunct is already false and dropping the state conjunct changes nothing"
)
_NON_BREACH_ZERO = (
    "RuleResult rejects a non-zero violation on a PASS or UNKNOWN result, so reading the "
    "violation without the BREACH test gives the same 0"
)
_NEGATIVE_DEFAULT = (
    "violations are non-negative, so a default of 0 or -1 for a non-breach component gives the "
    "same answer in va > vb and in vb > 0 and va < vb"
)
_COUNT_SIGN_ONLY = "worsened is only tested for > 0 and is not reported, so the step size is unseen"
_IMPROVEMENT_IMPLIED = (
    "va is a violation (>= 0), so va < vb already implies vb > 0; with vb = 0 the improvement "
    "would need va < 0"
)
_FULL_SELL_HELD = (
    "the check runs only for qty > 0, so qty == held_quantity already implies held_quantity > 0 "
    "(and a default of -1 can never equal qty)"
)
_ZERO_CAPACITY = (
    "equivalent for demands from TradeLeg quantities (>= 1): at capacity 0 the general path "
    "gives every account 0 and keeps the cursor, as the early return does"
)
_ZERO_QTY = "a zero allocation has value 0; zeroing it below the minimum ticket leaves it 0, as skipping it does"  # noqa: E501

_MARK_ZERO_FIRST = (
    "post_mark returns None for a delta of 0 before this test, so delta > 0 and delta >= 0 "
    "(or > -1) agree on every delta that reaches it"
)
_PLACEHOLDER_HASH = (
    "the zero hash only lets LedgerRecord validate before the real hash is computed and "
    "replaced; the hash input excludes it, so its length is never seen"
)
_NOOP_TRUNCATE = (
    "when every valid record is retained, truncating the file to the bytes of all of them "
    "leaves it unchanged, so entering the branch with equal lengths changes nothing"
)
_NO_CLOSE_SENTINEL = (
    "last_close_idx is only compared with >= 0 and passed to cut_idx, which is then tested "
    "with < 0; -1 and -2 behave the same in both"
)
_CHECKPOINT_SEQ_POSITIVE = (
    "with nothing retained, checkpoints are kept if through_seq <= max_seq; a checkpoint's "
    "through_seq is at least 1, so a bound of 0 or -1 drops every one either way"
)
_ZERO_SIGN = (
    "a numerator of 0 gives a quotient of 0, and a quotient of 0 is returned as 0 whatever "
    "the sign, so treating 0 as negative changes nothing"
)
_QUOTIENT_NON_NEGATIVE = (
    "the quotient comes from divmod of an absolute value by a positive denominator, so it is "
    "never -1; when it is 0, sign * 0 is 0, the value the guard returns"
)
_ZERO_NAV_RATIO = (
    "at a NAV of exactly 0 the ratio test reads 10000 * exposure > limit * 0, which is "
    "exposure > 0, the same as the zero-NAV branch"
)
_NONE_NOT_A_KEY = (
    "account ids are non-empty strings, so None is never a key of accounts and the "
    "is-not-None conjunct is implied by the membership test"
)

#: Reviewed equivalent mutants: (module, line, operator, mutated source) -> why no test can kill it.
EQUIVALENT: dict[tuple[str, int, str, str], str] = {
    (
        "src/atlas/compliance/rules/eligibility_rules.py",
        307,
        "DROP_CONJUNCT",
        "if rem_days * 12 > r09_limit * 365: results.append(make_result(rule_id='R09', rule_version=r09.version, key=iid, status=RuleStatus.BREACH, applicable=True, meas",  # noqa: E501
    ): _R09_REDUNDANT,
    (
        "src/atlas/compliance/rules/eligibility_rules.py",
        307,
        "CMP_SWAP",
        "rem_days >= 0",
    ): _R09_REDUNDANT,
    (
        "src/atlas/compliance/rules/eligibility_rules.py",
        307,
        "CONST_PLUS_ONE",
        "rem_days > 1",
    ): _R09_REDUNDANT,
    (
        "src/atlas/compliance/rules/eligibility_rules.py",
        307,
        "CONST_MINUS_ONE",
        "rem_days > -1",
    ): _R09_REDUNDANT,
    (
        "src/atlas/execution/validation.py",
        91,
        "DROP_CONJUNCT",
        "if r is not None and r.side == leg.side and reservations.check_unconsumed(session=session, res_id=rid, instrument_id=leg.instrument_id, side=leg.side, account_i",  # noqa: E501
    ): _R05_RECHECKED,
    (
        "src/atlas/execution/validation.py",
        91,
        "DROP_CONJUNCT",
        "if r is not None and r.instrument_id == leg.instrument_id and reservations.check_unconsumed(session=session, res_id=rid, instrument_id=leg.instrument_id, side=l",  # noqa: E501
    ): _R05_RECHECKED,
    (
        "src/atlas/compliance/rules/exposure_rules.py",
        42,
        "CMP_SWAP",
        "nav_paise >= 0",
    ): _ZERO_NAV_LIMIT,
    (
        "src/atlas/compliance/rules/exposure_rules.py",
        42,
        "CONST_MINUS_ONE",
        "nav_paise > -1",
    ): _ZERO_NAV_LIMIT,
    (
        "src/atlas/compliance/rules/liquidity_rules.py",
        53,
        "CMP_SWAP",
        "nav_upper >= 0",
    ): _ZERO_NAV_LIMIT,
    (
        "src/atlas/compliance/rules/liquidity_rules.py",
        53,
        "CONST_MINUS_ONE",
        "nav_upper > -1",
    ): _ZERO_NAV_LIMIT,
    ("src/atlas/compliance/rules/risk_rules.py", 45, "CMP_SWAP", "nav >= 0"): _ZERO_NAV_LIMIT,
    (
        "src/atlas/compliance/rules/risk_rules.py",
        45,
        "CONST_MINUS_ONE",
        "nav > -1",
    ): _ZERO_NAV_LIMIT,
    (
        "src/atlas/compliance/rules/exposure_rules.py",
        57,
        "CMP_SWAP",
        "nav_paise < 0",
    ): _ZERO_NAV_BRANCH,
    (
        "src/atlas/compliance/rules/exposure_rules.py",
        57,
        "CONST_MINUS_ONE",
        "nav_paise <= -1",
    ): _ZERO_NAV_BRANCH,
    (
        "src/atlas/compliance/rules/liquidity_rules.py",
        59,
        "CMP_SWAP",
        "nav_upper < 0",
    ): _ZERO_NAV_BRANCH,
    (
        "src/atlas/compliance/rules/liquidity_rules.py",
        59,
        "CONST_MINUS_ONE",
        "nav_upper <= -1",
    ): _ZERO_NAV_BRANCH,
    ("src/atlas/compliance/rules/risk_rules.py", 52, "CMP_SWAP", "nav < 0"): _ZERO_NAV_BRANCH,
    (
        "src/atlas/compliance/rules/risk_rules.py",
        52,
        "CONST_MINUS_ONE",
        "nav <= -1",
    ): _ZERO_NAV_BRANCH,
    (
        "src/atlas/compliance/rules/risk_rules.py",
        195,
        "CMP_SWAP",
        "account.nav_sum_paise < 0",
    ): _ZERO_NAV_BRANCH,
    (
        "src/atlas/compliance/rules/risk_rules.py",
        195,
        "CONST_MINUS_ONE",
        "account.nav_sum_paise <= -1",
    ): _ZERO_NAV_BRANCH,
    (
        "src/atlas/compliance/rules/registry.py",
        42,
        "CONST_MINUS_ONE",
        "baselines.get(cid, -1)",
    ): _ZERO_BASELINE,
    (
        "src/atlas/compliance/rules/registry.py",
        108,
        "DROP_CONJUNCT",
        "for iid in inst_uni if not book[iid].instrument_exempt",
    ): _UNIVERSE_IN_BOOK,
    (
        "src/atlas/compliance/rules/registry.py",
        110,
        "DROP_CONJUNCT",
        "for iid in inst_uni if not book[iid].issuer_exempt",
    ): _UNIVERSE_IN_BOOK,
    (
        "src/atlas/compliance/rules/registry.py",
        113,
        "DROP_CONJUNCT",
        "for iid in inst_uni if not book[iid].issuer_exempt",
    ): _UNIVERSE_IN_BOOK,
    (
        "src/atlas/compliance/rules/trade_rules.py",
        61,
        "CONST_MINUS_ONE",
        "held_pos.quantity if held_pos is not None else -1",
    ): _LEG_QTY_POSITIVE,
    (
        "src/atlas/compliance/rules/trade_rules.py",
        424,
        "CONST_MINUS_ONE",
        "reserved_quantities.get(leg.instrument_id, -1)",
    ): _LEG_QTY_POSITIVE,
    (
        "src/atlas/compliance/rules/trade_rules.py",
        347,
        "CMP_SWAP",
        "quote.dirty_price < 0",
    ): _PRICE_SANITY_FIRST,
    (
        "src/atlas/compliance/rules/trade_rules.py",
        347,
        "CONST_MINUS_ONE",
        "quote.dirty_price <= -1",
    ): _PRICE_SANITY_FIRST,
    (
        "src/atlas/compliance/cure_validation.py",
        76,
        "DROP_CONJUNCT",
        "if basket.purpose not in (Purpose.CURE, Purpose.EXIT) and has_buy: return make_result(rule_id='R24', rule_version=ver, key='', status=RuleStatus.BREACH, applica",  # noqa: E501
    ): _CURE_PURPOSE_IMPLIED,
    (
        "src/atlas/compliance/cure_validation.py",
        133,
        "DROP_CONJUNCT",
        "rb.violation if rb is not None else 0",
    ): _NON_BREACH_ZERO,
    (
        "src/atlas/compliance/cure_validation.py",
        134,
        "DROP_CONJUNCT",
        "ra.violation if ra is not None else 0",
    ): _NON_BREACH_ZERO,
    (
        "src/atlas/compliance/cure_validation.py",
        156,
        "DROP_CONJUNCT",
        "rb.violation if rb is not None else 0",
    ): _NON_BREACH_ZERO,
    (
        "src/atlas/compliance/cure_validation.py",
        157,
        "DROP_CONJUNCT",
        "ra.violation if ra is not None else 0",
    ): _NON_BREACH_ZERO,
    (
        "src/atlas/compliance/cure_validation.py",
        134,
        "CONST_MINUS_ONE",
        "ra.violation if ra is not None and ra.status == RuleStatus.BREACH else -1",
    ): _NEGATIVE_DEFAULT,
    (
        "src/atlas/compliance/cure_validation.py",
        156,
        "CONST_MINUS_ONE",
        "rb.violation if rb is not None and rb.status == RuleStatus.BREACH else -1",
    ): _NEGATIVE_DEFAULT,
    (
        "src/atlas/compliance/cure_validation.py",
        157,
        "CONST_MINUS_ONE",
        "ra.violation if ra is not None and ra.status == RuleStatus.BREACH else -1",
    ): _NEGATIVE_DEFAULT,
    (
        "src/atlas/compliance/cure_validation.py",
        136,
        "CONST_PLUS_ONE",
        "worsened += 2",
    ): _COUNT_SIGN_ONLY,
    (
        "src/atlas/compliance/cure_validation.py",
        158,
        "DROP_CONJUNCT",
        "if va < vb: improved = True break",
    ): _IMPROVEMENT_IMPLIED,
    ("src/atlas/compliance/cure_validation.py", 158, "CMP_SWAP", "vb >= 0"): _IMPROVEMENT_IMPLIED,
    (
        "src/atlas/compliance/cure_validation.py",
        158,
        "CONST_MINUS_ONE",
        "vb > -1",
    ): _IMPROVEMENT_IMPLIED,
    (
        "src/atlas/liquidity/pro_rata.py",
        19,
        "CONST_MINUS_ONE",
        "held_quantity: int = -1",
    ): _FULL_SELL_HELD,
    (
        "src/atlas/liquidity/pro_rata.py",
        94,
        "DROP_CONJUNCT",
        "is_full_sell = side == Side.SELL and qty == d.held_quantity",
    ): _FULL_SELL_HELD,
    ("src/atlas/liquidity/pro_rata.py", 94, "CMP_SWAP", "d.held_quantity >= 0"): _FULL_SELL_HELD,
    (
        "src/atlas/liquidity/pro_rata.py",
        94,
        "CONST_MINUS_ONE",
        "d.held_quantity > -1",
    ): _FULL_SELL_HELD,
    ("src/atlas/liquidity/pro_rata.py", 40, "CMP_SWAP", "capacity_units < 0"): _ZERO_CAPACITY,
    (
        "src/atlas/liquidity/pro_rata.py",
        40,
        "CONST_MINUS_ONE",
        "capacity_units <= -1",
    ): _ZERO_CAPACITY,
    ("src/atlas/liquidity/pro_rata.py", 92, "CMP_SWAP", "qty < 0"): _ZERO_QTY,
    ("src/atlas/liquidity/pro_rata.py", 92, "CONST_MINUS_ONE", "qty <= -1"): _ZERO_QTY,
    ("src/atlas/accounting/postings.py", 138, "CMP_SWAP", "delta_paise >= 0"): _MARK_ZERO_FIRST,
    (
        "src/atlas/accounting/postings.py",
        138,
        "CONST_MINUS_ONE",
        "delta_paise > -1",
    ): _MARK_ZERO_FIRST,
    ("src/atlas/ledger/records.py", 57, "CONST_PLUS_ONE", "'0' * 65"): _PLACEHOLDER_HASH,
    ("src/atlas/ledger/records.py", 57, "CONST_MINUS_ONE", "'0' * 63"): _PLACEHOLDER_HASH,
    (
        "src/atlas/ledger/recovery.py",
        177,
        "CMP_SWAP",
        "len(retained) <= len(valid)",
    ): _NOOP_TRUNCATE,
    ("src/atlas/ledger/recovery.py", 156, "CONST_PLUS_ONE", "-2"): _NO_CLOSE_SENTINEL,
    (
        "src/atlas/ledger/recovery.py",
        184,
        "CONST_MINUS_ONE",
        "retained[-1].seq if retained else -1",
    ): _CHECKPOINT_SEQ_POSITIVE,
    (
        "src/atlas/ledger/replay.py",
        109,
        "DROP_CONJUNCT",
        "if target_cid in accounts: accounts[target_cid] = apply_record(accounts[target_cid], rec, profiles_by_version=profiles_by_account.get(target_cid), settlement_la",  # noqa: E501
    ): _NONE_NOT_A_KEY,
    ("src/atlas/core/money.py", 42, "CMP_SWAP", "num <= 0"): _ZERO_SIGN,
    ("src/atlas/core/money.py", 42, "CONST_PLUS_ONE", "num < 1"): _ZERO_SIGN,
    ("src/atlas/core/money.py", 47, "CONST_MINUS_ONE", "quotient == -1"): _QUOTIENT_NON_NEGATIVE,
    ("src/atlas/core/money.py", 111, "CMP_SWAP", "nav < 0"): _ZERO_NAV_RATIO,
    ("src/atlas/core/money.py", 111, "CONST_MINUS_ONE", "nav <= -1"): _ZERO_NAV_RATIO,
}


@dataclass(frozen=True, slots=True)
class Mutant:
    """One mutation of one site."""

    module: str
    index: int
    line: int
    operator: str
    original: str
    mutated: str
    equivalent: str = ""  # set when a structural rule proves the mutant equivalent


@dataclass(frozen=True, slots=True)
class MutantResult:
    """Outcome of running a mutant's test subset."""

    module: str
    line: int
    operator: str
    original: str
    mutated: str
    status: str  # KILLED, SURVIVED, TIMEOUT, EQUIVALENT, ERROR
    seconds: float
    reason: str = ""


_SWAP_CMP: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
}
_FAIL_STATUS = {"BREACH", "UNKNOWN"}


def _is_docstring(node: ast.AST, parents: dict[int, ast.AST]) -> bool:
    parent = parents.get(id(node))
    return isinstance(parent, ast.Expr) and isinstance(getattr(node, "value", None), str)


def _annotation_nodes(tree: ast.AST) -> set[int]:
    """ids of every node inside a type annotation; constants there are not behaviour."""
    out: set[int] = set()
    for node in ast.walk(tree):
        anns: list[ast.AST | None] = []
        if isinstance(node, (ast.AnnAssign, ast.arg)):
            anns.append(node.annotation)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            anns.append(node.returns)
        for ann in anns:
            if ann is not None:
                out.update(id(n) for n in ast.walk(ann))
    return out


def _sites(tree: ast.AST) -> Iterator[tuple[ast.AST, str, int]]:
    """Yield (node, operator, variant) for every mutation site, in a deterministic order."""
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    skip = _annotation_nodes(tree)
    for node in ast.walk(tree):
        if id(node) in skip:
            continue
        if isinstance(node, ast.Compare):
            for k, op in enumerate(node.ops):
                if type(op) in _SWAP_CMP:
                    yield node, "CMP_SWAP", k
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
            yield node, "ADD_SUB_SWAP", 0
        elif isinstance(node, ast.BoolOp):
            yield node, "AND_OR_SWAP", 0
            if isinstance(node.op, ast.And):
                for k in range(len(node.values)):
                    yield node, "DROP_CONJUNCT", k
        elif (
            isinstance(node, ast.Constant)
            and type(node.value) is int
            and not _is_docstring(node, parents)
        ):
            yield node, "CONST_PLUS_ONE", 0
            yield node, "CONST_MINUS_ONE", 0
        elif (
            isinstance(node, ast.Attribute)
            and node.attr in _FAIL_STATUS
            and isinstance(node.value, ast.Name)
            and node.value.id == "RuleStatus"
        ) or (
            isinstance(node, ast.Return)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            yield node, "RETURN_PASS", 0


def _apply(node: ast.AST, operator: str, variant: int, parents: dict[int, ast.AST]) -> None:
    if operator == "CMP_SWAP":
        cmp_node = cast(ast.Compare, node)
        cmp_node.ops[variant] = _SWAP_CMP[type(cmp_node.ops[variant])]()
    elif operator == "ADD_SUB_SWAP":
        bin_node = cast(ast.BinOp, node)
        bin_node.op = ast.Sub() if isinstance(bin_node.op, ast.Add) else ast.Add()
    elif operator == "AND_OR_SWAP":
        bool_node = cast(ast.BoolOp, node)
        bool_node.op = ast.Or() if isinstance(bool_node.op, ast.And) else ast.And()
    elif operator == "DROP_CONJUNCT":
        bool_node = cast(ast.BoolOp, node)
        del bool_node.values[variant]
        if len(bool_node.values) == 1:
            _replace(parents, node, bool_node.values[0])
    elif operator in ("CONST_PLUS_ONE", "CONST_MINUS_ONE"):
        const = cast(ast.Constant, node)
        const.value = cast(int, const.value) + (1 if operator == "CONST_PLUS_ONE" else -1)
    elif operator == "RETURN_PASS":
        if isinstance(node, ast.Attribute):
            node.attr = "PASS"
        else:
            cast(ast.Return, node).value = ast.Constant(value=None)
    else:  # pragma: no cover - operators are a closed set
        raise ValueError(operator)


def _replace(parents: dict[int, ast.AST], old: ast.AST, new: ast.AST) -> None:
    parent = parents[id(old)]
    for field, value in ast.iter_fields(parent):
        if value is old:
            setattr(parent, field, new)
            return
        if isinstance(value, list):
            for k, item in enumerate(value):
                if item is old:
                    value[k] = new
                    return
    raise ValueError("node not found in parent")  # pragma: no cover


def _segment(source: str, node: ast.AST) -> str:
    seg = ast.get_source_segment(source, node) or ast.unparse(node)
    return " ".join(seg.split())[:160]


def _masked_violation(node: ast.AST, parents: dict[int, ast.AST]) -> bool:
    """True for a constant passed as ``violation=`` to ``make_result`` with a literal non-BREACH
    status: ``make_result`` replaces the violation with 0 unless the status is BREACH."""
    kw = parents.get(id(node))
    call = parents.get(id(kw)) if kw is not None else None
    if not (isinstance(kw, ast.keyword) and kw.arg == "violation" and isinstance(call, ast.Call)):
        return False
    if not (isinstance(call.func, ast.Name) and call.func.id == "make_result"):
        return False
    status = next((k.value for k in call.keywords if k.arg == "status"), None)
    return (
        isinstance(status, ast.Attribute)
        and isinstance(status.value, ast.Name)
        and status.value.id == "RuleStatus"
        and status.attr in ("PASS", "UNKNOWN")
    )


def enumerate_mutants(module: str, source: str) -> list[Mutant]:
    """Every mutant of one module, in a stable order."""
    tree = ast.parse(source)
    tree_parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    out: list[Mutant] = []
    for index, (node, operator, variant) in enumerate(_sites(tree)):
        mutated_tree = ast.parse(source)
        mnode, mop, mvar = list(_sites(mutated_tree))[index]
        assert (mop, mvar) == (operator, variant)
        target = mnode
        parents = {id(c): p for p in ast.walk(mutated_tree) for c in ast.iter_child_nodes(p)}
        holder = parents.get(id(target))
        _apply(mnode, mop, mvar, parents)
        # A dropped conjunct and a changed constant are shown with their enclosing expression,
        # so two mutants on one line never share a description.
        shows_holder = operator == "DROP_CONJUNCT" or operator.startswith("CONST")
        shown = holder if shows_holder and holder is not None else target
        out.append(
            Mutant(
                module=module,
                index=index,
                line=getattr(node, "lineno", 0),
                operator=operator,
                original=_segment(source, node),
                mutated=" ".join(ast.unparse(shown).split())[:160],
                equivalent=(
                    _ZERO_VIOLATION
                    if operator.startswith("CONST") and _masked_violation(node, tree_parents)
                    else ""
                ),
            )
        )
    return out


def mutant_source(source: str, index: int) -> str:
    """Return the module source with mutation ``index`` applied."""
    tree = ast.parse(source)
    node, operator, variant = list(_sites(tree))[index]
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    _apply(node, operator, variant, parents)
    return ast.unparse(ast.fix_missing_locations(tree)) + "\n"


def _run_tests(
    root: Path, src_copy: Path, tests: Sequence[str], timeout: float
) -> tuple[str, float]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(src_copy) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    present = [t for t in tests if (root / t).exists()]
    cmd = [sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", *present]
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            cmd, cwd=root, env=env, capture_output=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        return "TIMEOUT", time.perf_counter() - t0
    elapsed = time.perf_counter() - t0
    if proc.returncode == 0:
        return "PASSED", elapsed
    if proc.returncode == 1:
        return "FAILED", elapsed
    return f"ERROR_{proc.returncode}", elapsed


def run(
    root: Path,
    *,
    modules: Sequence[str] | None = None,
    workers: int = 4,
    limit: int | None = None,
    timeout_factor: float = 5.0,
    audit_equivalent: bool = False,
) -> dict[str, object]:
    """Run every mutant of the selected target modules and return the report.

    With ``audit_equivalent`` only the mutants labelled equivalent are run, with the labels
    ignored: a KILLED result there disproves the label.
    """
    chosen = list(modules) if modules else list(TARGETS)
    work = Path(tempfile.mkdtemp(prefix="atlas-mutation-"))
    try:
        sources = {m: (root / m).read_text(encoding="utf-8") for m in chosen}
        copies = []
        for w in range(workers):
            dst = work / f"w{w}" / "atlas"
            shutil.copytree(
                root / "src" / "atlas", dst, ignore=shutil.ignore_patterns("__pycache__")
            )
            # Mutants are written as unparsed source, so the baseline is unparsed source too:
            # the baseline run then also checks that unparsing alone changes no behaviour.
            for m, src in sources.items():
                (dst.parent / Path(m).relative_to("src")).write_text(
                    ast.unparse(ast.parse(src)) + "\n", encoding="utf-8"
                )
            copies.append(dst.parent)

        test_files = sorted({t for m in chosen for t in TARGETS[m] if (root / t).exists()})
        fingerprint = _fingerprint(root, test_files)
        baselines: dict[str, float] = {}
        for module in chosen:
            tests = TARGETS[module]
            if tuple(tests) in {tuple(TARGETS[m]) for m in baselines}:
                baselines[module] = next(baselines[m] for m in baselines if TARGETS[m] == tests)
                continue
            status, secs = _run_tests(root, copies[0], tests, timeout=1800)
            if status != "PASSED":
                raise RuntimeError(f"baseline tests fail for {module}: {status}")
            baselines[module] = secs

        jobs: list[tuple[Mutant, str]] = []
        for module in chosen:
            source = sources[module]
            mutants = enumerate_mutants(module, source)
            if audit_equivalent:
                mutants = [m for m in mutants if m.equivalent or _key(m) in EQUIVALENT]
            jobs.extend((m, source) for m in (mutants[:limit] if limit else mutants))

        def one(slot: int, job: tuple[Mutant, str]) -> MutantResult:
            mutant, source = job
            if not audit_equivalent:
                if mutant.equivalent:
                    return _result(mutant, "EQUIVALENT", 0.0, mutant.equivalent)
                if _key(mutant) in EQUIVALENT:
                    return _result(mutant, "EQUIVALENT", 0.0, EQUIVALENT[_key(mutant)])
            rel = Path(mutant.module).relative_to("src")
            target = copies[slot] / rel
            original = target.read_text(encoding="utf-8")
            try:
                target.write_text(mutant_source(source, mutant.index), encoding="utf-8")
                status, secs = _run_tests(
                    root,
                    copies[slot],
                    TARGETS[mutant.module],
                    timeout=max(60.0, baselines[mutant.module] * timeout_factor),
                )
            finally:
                target.write_text(original, encoding="utf-8")
            # pytest exit 2 is a collection error: the mutant broke an import, which the tests
            # detect, so it counts as killed (the reason says how).
            verdict = {
                "FAILED": "KILLED",
                "PASSED": "SURVIVED",
                "TIMEOUT": "TIMEOUT",
                "ERROR_2": "KILLED",
            }.get(status, "ERROR")
            reason = {"ERROR_2": "collection error", "TIMEOUT": "timeout"}.get(status, "")
            if verdict == "ERROR":
                reason = status
            return _result(mutant, verdict, round(secs, 2), reason)

        results: list[MutantResult] = [None] * len(jobs)  # type: ignore[list-item]
        queue = list(enumerate(jobs))

        def worker(slot: int) -> None:
            while True:
                try:
                    k, job = queue.pop(0)
                except IndexError:
                    return
                results[k] = one(slot, job)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            for f in [pool.submit(worker, s) for s in range(workers)]:
                f.result()

        # Tests are read from the working tree, so an edit during the run would score mutants
        # against a moving target (a failing test kills every mutant). Refuse such a run.
        if _fingerprint(root, test_files) != fingerprint:
            raise RuntimeError("target test files changed during the mutation run; rerun")
        for module in chosen:
            status, _ = _run_tests(root, copies[0], TARGETS[module], timeout=1800)
            if status != "PASSED":
                raise RuntimeError(f"baseline tests fail after the run for {module}: {status}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    report = build_report(results, chosen)
    report["test_files_sha256"] = fingerprint
    return report


def _key(m: Mutant) -> tuple[str, int, str, str]:
    return (m.module, m.line, m.operator, m.mutated)


def _fingerprint(root: Path, files: Sequence[str]) -> dict[str, str]:
    return {f: hashlib.sha256((root / f).read_bytes()).hexdigest() for f in files}


def _result(m: Mutant, status: str, seconds: float, reason: str) -> MutantResult:
    return MutantResult(
        module=m.module,
        line=m.line,
        operator=m.operator,
        original=m.original,
        mutated=m.mutated,
        status=status,
        seconds=seconds,
        reason=reason,
    )


def build_report(results: Sequence[MutantResult], modules: Sequence[str]) -> dict[str, object]:
    """Score per module and overall; TIMEOUT counts as killed, ERROR is reported apart."""

    def score(rows: Sequence[MutantResult]) -> dict[str, object]:
        killed = sum(r.status in ("KILLED", "TIMEOUT") for r in rows)
        equivalent = sum(r.status == "EQUIVALENT" for r in rows)
        errors = sum(r.status == "ERROR" for r in rows)
        scored = len(rows) - equivalent - errors
        return {
            "total": len(rows),
            "killed": killed,
            "survived": sum(r.status == "SURVIVED" for r in rows),
            "equivalent": equivalent,
            "errors": errors,
            "score": round(killed / scored, 4) if scored else None,
        }

    by_module = {m: score([r for r in results if r.module == m]) for m in modules}
    return {
        "method": "AST mutation, one mutant per run, targeted tests (spec 9.5)",
        "score_formula": "killed / (total - equivalent - errors); TIMEOUT counts as killed",
        "targets": {m: list(TARGETS[m]) for m in modules},
        "overall": score(list(results)),
        "by_module": by_module,
        "by_operator": {
            op: score([r for r in results if r.operator == op])
            for op in sorted({r.operator for r in results})
        },
        "survivors": [asdict(r) for r in results if r.status == "SURVIVED"],
        "equivalent": [asdict(r) for r in results if r.status == "EQUIVALENT"],
        "errors": [asdict(r) for r in results if r.status == "ERROR"],
        "mutants": [asdict(r) for r in results],
    }


def main(argv: Sequence[str] | None = None) -> int:
    """``python -m atlas.adversarial.mutation_runner [--out FILE] [--workers N] [MODULE ...]``."""
    import argparse

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("modules", nargs="*")
    parser.add_argument("--out", default="benchmarks/results/mutation_report.json")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--audit-equivalent",
        action="store_true",
        help="run only the mutants labelled equivalent, ignoring the labels",
    )
    args = parser.parse_args(argv)
    root = Path.cwd()
    t0 = time.perf_counter()
    report = run(
        root,
        modules=args.modules or None,
        workers=args.workers,
        limit=args.limit,
        audit_equivalent=args.audit_equivalent,
    )
    report["wall_seconds"] = round(time.perf_counter() - t0, 1)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    overall = cast(dict[str, object], report["overall"])
    lines = [json.dumps(overall)]
    for name, row in cast(dict[str, dict[str, object]], report["by_module"]).items():
        lines.append(f"{name}: {row['killed']}/{row['total']} killed, score {row['score']}")
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
