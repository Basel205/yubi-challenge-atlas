"""R24 cure criterion and pro-rata clearing, called directly at their boundaries.

Written to kill mutants of ``compliance/cure_validation.py`` and ``liquidity/pro_rata.py``:
components present on one side only, a violation of exactly 1, an unchanged violation, a
whole-position SELL of one unit, a leftover lot that must not exceed a request, and an
allocation valued exactly at its minimum ticket.
"""

import importlib
from decimal import Decimal

import pytest

from atlas.compliance.cure_validation import evaluate_r24_cure_criterion
from atlas.contracts.enums import ComplianceState, Purpose, RuleStatus, Side
from atlas.contracts.results import RuleResult
from atlas.contracts.trades import TradeLeg
from atlas.core.decimal_ctx import q6
from atlas.core.money import position_value
from atlas.liquidity.pro_rata import DemandSpec, allocate_pro_rata

_DIFF = importlib.import_module("tests.differential.test_compliance_differential")
RS1, _RS2, _COSTS = _DIFF._load_configs()
BOOK = _DIFF._make_book()
SNAP = _DIFF._make_snapshot(BOOK, session=10)


# R24 ------------------------------------------------------------------------------------


def _res(rule_id: str, status: RuleStatus, violation: int = 0) -> RuleResult:
    return RuleResult(
        rule_id=rule_id,
        rule_version=1,
        key="",
        status=status,
        applicable=True,
        measure=violation,
        limit=0,
        violation=violation,
        unit="paise_bps",
        reason_code=f"{rule_id}.X",
    )


def _r24(before: list[RuleResult], after: list[RuleResult]) -> str:
    account = _DIFF._make_account(
        _DIFF._make_profile(),
        positions={"INS_GSEC": 10},
        compliance_state=ComplianceState.CURING,
    )
    leg = TradeLeg(instrument_id="INS_GSEC", side=Side.SELL, quantity=10, limit_price=Decimal("90"))
    basket = _DIFF._make_basket(account, SNAP, (leg,), purpose=Purpose.CURE)
    r = evaluate_r24_cure_criterion(
        account=account,
        basket=basket,
        before_results=before,
        after_results=after,
        ruleset=RS1,
    )
    return r.reason_code


B, P, U = RuleStatus.BREACH, RuleStatus.PASS, RuleStatus.UNKNOWN


@pytest.mark.parametrize(
    ("before", "after", "reason"),
    [
        # Strict improvement of a violation of 1.
        ([_res("R14", B, 1)], [_res("R14", P)], "R24.PASS"),
        # An unchanged violation is no improvement.
        ([_res("R14", B, 5)], [_res("R14", B, 5)], "R24.NO_IMPROVEMENT"),
        ([_res("R14", B, 5)], [_res("R14", B, 4)], "R24.PASS"),
        # A component passing before and breaching by 1 after is a worsening.
        ([_res("R14", B, 5), _res("R12", P)], [_res("R14", P), _res("R12", B, 1)], "R24.WORSENED"),
        # A breach turning UNKNOWN is a new UNKNOWN.
        ([_res("R14", B, 5)], [_res("R14", U)], "R24.NEW_UNKNOWN"),
        # Components present on one side only.
        ([_res("R14", B, 5)], [_res("R14", P), _res("R12", U)], "R24.NEW_UNKNOWN"),
        ([_res("R14", B, 5)], [_res("R14", P), _res("R12", B, 1)], "R24.WORSENED"),
        ([_res("R14", B, 5)], [_res("R14", B, 5), _res("R12", P)], "R24.NO_IMPROVEMENT"),
        ([_res("R14", B, 5), _res("R12", B, 2)], [_res("R14", B, 5)], "R24.PASS"),
        # UNKNOWN resolved to PASS, or dropped, is an improvement (sell-only basket).
        ([_res("R14", U)], [_res("R14", P)], "R24.PASS"),
        ([_res("R14", U)], [], "R24.PASS"),
        ([_res("R14", U)], [_res("R14", U)], "R24.NO_IMPROVEMENT"),
    ],
)
def test_r24_cure_criterion(before: list[RuleResult], after: list[RuleResult], reason: str) -> None:
    assert _r24(before, after) == reason


# Pro-rata clearing ----------------------------------------------------------------------

INST = BOOK["INS_BOND_AAA"]  # lot size 1, minimum ticket 100_000 paise


def _alloc(
    demands: list[DemandSpec],
    *,
    capacity: int = 100,
    side: Side = Side.BUY,
    price: str = "100",
    inst: object = None,
    cursor: str = "",
    spread: int = 10,
) -> tuple[dict[str, int], str]:
    return allocate_pro_rata(
        instrument=inst or INST,  # type: ignore[arg-type]
        side=side,
        capacity_units=capacity,
        demands=demands,
        cursor_before=cursor,
        dirty_price=Decimal(price),
        half_spread_bps=spread,
    )


def _free() -> object:
    return INST.model_copy(update={"min_ticket_paise": 0})


def test_capacity_zero_or_bad_price_allocates_nothing() -> None:
    d = [DemandSpec("C1", "B1", 5)]
    assert _alloc(d, capacity=0) == ({"C1": 0}, "")
    assert _alloc(d, price="0", inst=_free()) == ({"C1": 0}, "")
    # A price of 1 is usable.
    assert _alloc(d, price="1", inst=_free()) == ({"C1": 5}, "")


def test_leftover_lots_never_exceed_a_request() -> None:
    inst = INST.model_copy(update={"min_ticket_paise": 0, "lot_size": 5})
    demands = [DemandSpec("A", "BA", 5), DemandSpec("B", "BB", 9), DemandSpec("C", "BC", 9)]
    allocs, cursor = _alloc(demands, capacity=20, inst=inst)
    assert allocs == {"A": 5, "B": 5, "C": 5}
    assert cursor == "A"
    for d in demands:
        assert allocs[d.account_id] <= d.requested


@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
def test_minimum_ticket_uses_the_spread_adjusted_price_exactly(side: Side) -> None:
    qty = 7
    mult = Decimal(10_010) if side == Side.BUY else Decimal(9_990)
    exec_price = q6(Decimal("100") * mult / Decimal(10_000))
    value = position_value(INST, qty, exec_price)
    at = INST.model_copy(update={"min_ticket_paise": value})
    above = INST.model_copy(update={"min_ticket_paise": value + 1})
    demand = [DemandSpec("C1", "B1", qty)]
    assert _alloc(demand, side=side, inst=at)[0] == {"C1": qty}
    assert _alloc(demand, side=side, inst=above)[0] == {"C1": 0}


def test_one_unit_below_the_ticket_is_zeroed_unless_it_closes_a_holding() -> None:
    big = INST.model_copy(update={"min_ticket_paise": 10**9})
    one = [DemandSpec("C1", "B1", 1)]
    assert _alloc(one, inst=big)[0] == {"C1": 0}
    assert _alloc(one, side=Side.SELL, inst=big)[0] == {"C1": 0}
    whole = [DemandSpec("C1", "B1", 1, held_quantity=1)]
    assert _alloc(whole, side=Side.SELL, inst=big)[0] == {"C1": 1}
    # A BUY of exactly the held quantity is not an exit.
    assert _alloc(whole, side=Side.BUY, inst=big)[0] == {"C1": 0}


def test_corrupted_lot_size_of_zero_clears_in_single_units() -> None:
    # The schema forbids lot_size 0; model_copy skips validation, as corrupted data would.
    inst = INST.model_copy(update={"min_ticket_paise": 0, "lot_size": 0})
    demands = [DemandSpec("A", "BA", 3), DemandSpec("B", "BB", 3)]
    allocs, _ = _alloc(demands, capacity=5, inst=inst)
    assert sum(allocs.values()) == 5
