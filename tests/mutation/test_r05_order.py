"""R05 (spec 8.3): the ten checks run in their frozen order, and each boundary is exact.

Written to kill mutants of ``src/atlas/execution/validation.py`` that the R05 security tests
leave alive: a swapped comparison at a window or limit-price boundary, a dropped conjunct, or a
reordered check. Order is tested by stacking defects: with defects for checks k..10 all present,
the result must be check k's code.
"""

import copy
import importlib
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

import pytest

from atlas.compliance.approvals import ApprovedBasket, mint
from atlas.contracts.approvals import ApprovedLeg
from atlas.contracts.enums import Side
from atlas.contracts.trades import TradeBasket, TradeLeg
from atlas.core.decimal_ctx import q6
from atlas.crypto.keys import RunSigner
from atlas.domain.account import AccountState
from atlas.domain.market import MarketSnapshot
from atlas.execution.idempotency import IdempotencyRegistry
from atlas.execution.validation import validate_approval_r05
from atlas.liquidity.reservations import ReservationStore
from atlas.simulation.snapshot_builder import build_market_snapshot

_setup_fixture = importlib.import_module("tests.invariants.test_toctou_and_r05")._setup_fixture
_SIGNER = RunSigner.from_test_seed(b"\x11" * 32)
_LIMIT = q6("100.010000")
_TICK = Decimal("0.000001")


@dataclass(frozen=True)
class World:
    """Every input of ``validate_approval_r05``; defects replace one field each."""

    approved: object
    basket: TradeBasket
    account: AccountState
    ruleset_hash: str
    snapshot: MarketSnapshot
    session: int
    idempotency: IdempotencyRegistry
    reservations: ReservationStore
    exec_prices: dict[str, Decimal]


def _mint(
    basket: TradeBasket,
    account: AccountState,
    snapshot: MarketSnapshot,
    *,
    side: Side = Side.BUY,
    quantity: int = 200,
    session: int = 0,
    expires: int | None = None,
    reservation_ids: tuple[str, ...] | None = None,
    signer: RunSigner = _SIGNER,
) -> ApprovedBasket:
    rid = f"R-{session:04d}-INS001-{side.value}-C001"
    return mint(
        signer=signer,
        master_seed=42,
        session=session,
        sequence_num=1,
        basket=basket,
        account_version=account.version,
        ruleset_id="RS",
        ruleset_version=1,
        ruleset_hash="h_rs1",
        market_snapshot_id=snapshot.snapshot_id,
        approved_legs=(
            ApprovedLeg(instrument_id="INS001", side=side, quantity=quantity, limit_price=_LIMIT),
        ),
        reservation_ids=(rid,) if reservation_ids is None else reservation_ids,
        evidence_hash="evh",
        expires_session=expires,
    )


def _reserved(
    session: int = 0, side: Side = Side.BUY, quantity: int = 200, account: str = "C001"
) -> ReservationStore:
    store = ReservationStore()
    store.reserve(
        session=session,
        instrument_id="INS001",
        side=side,
        account_id=account,
        quantity=quantity,
        session_capacity_units=1000,
    )
    return store


def _clean() -> World:
    _book, acct, snap, _signer, basket, approved = _setup_fixture()
    assert isinstance(snap, MarketSnapshot)
    assert isinstance(approved, ApprovedBasket)
    return World(
        approved=approved,
        basket=basket,
        account=acct,
        ruleset_hash="h_rs1",
        snapshot=snap,
        session=0,
        idempotency=IdempotencyRegistry(),
        reservations=_reserved(),
        exec_prices={"INS001": _LIMIT},
    )


def _check(w: World) -> str | None:
    return validate_approval_r05(
        approved=w.approved,
        allocated_basket=w.basket,
        account=w.account,
        active_ruleset_hash=w.ruleset_hash,
        snapshot=w.snapshot,
        session=w.session,
        verifier=_SIGNER.verifier,
        idempotency=w.idempotency,
        reservations=w.reservations,
        exec_prices_by_instrument=w.exec_prices,
    )


def _with_payload(approved: object, **update: object) -> ApprovedBasket:
    """An approval whose payload was edited after signing (the envelope is unchanged)."""
    assert isinstance(approved, ApprovedBasket)
    edited = copy.copy(approved)
    object.__setattr__(edited, "_payload", approved.payload.model_copy(update=update))
    return edited


def _leg(quantity: int = 200, side: Side = Side.BUY) -> TradeLeg:
    return TradeLeg(instrument_id="INS001", side=side, quantity=quantity, limit_price=_LIMIT)


def _defect_legs(w: World) -> World:
    return replace(w, basket=w.basket.model_copy(update={"legs": (_leg(210),)}))


def _defect_nonce(w: World) -> World:
    used = IdempotencyRegistry()
    assert isinstance(w.approved, ApprovedBasket)
    used.mark_executed(nonce=w.approved.payload.nonce, idempotency_key="OTHER")
    return replace(w, idempotency=used)


def _defect_version(w: World) -> World:
    acct = w.account.clone()
    acct.version += 1
    return replace(w, account=acct)


def _defect_ruleset(w: World) -> World:
    return replace(w, ruleset_hash="h_rs2")


def _defect_snapshot(w: World) -> World:
    return replace(w, snapshot=build_market_snapshot(1, date(2025, 4, 2), list(w.snapshot.quotes)))


def _defect_window(w: World) -> World:
    return replace(w, session=1)


def _defect_reservation(w: World) -> World:
    return replace(w, reservations=ReservationStore())


def _defect_limit(w: World) -> World:
    return replace(w, exec_prices={"INS001": _LIMIT + _TICK})


ORDERED: tuple[tuple[str, Callable[[World], World]], ...] = (
    ("R05.LEGS_MISMATCH", _defect_legs),
    ("R05.NONCE_REUSED", _defect_nonce),
    ("R05.ACCOUNT_VERSION_MISMATCH", _defect_version),
    ("R05.RULESET_HASH_MISMATCH", _defect_ruleset),
    ("R05.SNAPSHOT_MISMATCH", _defect_snapshot),
    ("R05.EXPIRED_OR_NOT_YET_VALID", _defect_window),
    ("R05.RESERVATION_INVALID", _defect_reservation),
    ("R05.LIMIT_PRICE_BREACHED", _defect_limit),
)


def test_clean_world_passes() -> None:
    assert _check(_clean()) is None


@pytest.mark.parametrize("k", range(len(ORDERED)))
def test_each_defect_alone_gives_its_code(k: int) -> None:
    code, defect = ORDERED[k]
    assert _check(defect(_clean())) == code


@pytest.mark.parametrize("k", range(len(ORDERED)))
def test_earliest_failing_check_wins(k: int) -> None:
    """Defects for checks k..10 together: the result is check k's code."""
    w = _clean()
    for _code, defect in ORDERED[k:]:
        w = defect(w)
    assert _check(w) == ORDERED[k][0]


def test_payload_hash_is_checked_before_signature_and_both_before_legs() -> None:
    w = _clean()
    _book, acct, snap, _s, basket, _a = _setup_fixture()
    assert isinstance(snap, MarketSnapshot)
    foreign = _mint(basket, acct, snap, signer=RunSigner.from_test_seed(b"\x22" * 32))
    w_bad = _defect_legs(w)
    assert _check(replace(w_bad, approved=foreign)) == "R05.SIGNATURE_INVALID"
    edited_foreign = _with_payload(foreign, expires_session=9)
    assert _check(replace(w_bad, approved=edited_foreign)) == "R05.PAYLOAD_HASH_MISMATCH"
    assert _check(replace(w, approved="not an approval")) == "R05.SIGNATURE_INVALID"


def test_every_leg_field_is_compared() -> None:
    w = _clean()
    basket = w.basket
    sell = basket.model_copy(update={"legs": (_leg(side=Side.SELL),)})
    assert _check(replace(w, basket=sell)) == "R05.LEGS_MISMATCH"
    two = basket.model_copy(update={"legs": (_leg(), _leg())})
    assert _check(replace(w, basket=two)) == "R05.LEGS_MISMATCH"
    other_id = basket.model_copy(update={"basket_id": "B-0000-C001-REB-002"})
    assert _check(replace(w, basket=other_id)) == "R05.LEGS_MISMATCH"
    other_acct = basket.model_copy(update={"account_id": "C002"})
    assert _check(replace(w, basket=other_acct)) == "R05.LEGS_MISMATCH"
    other_inst = basket.model_copy(
        update={
            "legs": (
                TradeLeg(instrument_id="INS999", side=Side.BUY, quantity=200, limit_price=_LIMIT),
            )
        }
    )
    assert _check(replace(w, basket=other_inst)) == "R05.LEGS_MISMATCH"


def test_account_id_is_bound_as_well_as_version() -> None:
    w = _clean()
    acct = w.account.clone()
    acct.account_id = "C002"
    assert _check(replace(w, account=acct)) == "R05.ACCOUNT_VERSION_MISMATCH"


@pytest.mark.parametrize(
    ("session", "ok"), [(4, False), (5, True), (6, True), (7, True), (8, False)]
)
def test_session_window_is_inclusive_at_both_ends(session: int, ok: bool) -> None:
    w = _clean()
    approved = _mint(w.basket, w.account, w.snapshot, session=5, expires=7)
    # The reservation id names the issuing session (5); only the window check is asserted.
    world = replace(w, approved=approved, session=session, reservations=_reserved(session=5))
    result = _check(world)
    if ok:
        assert result != "R05.EXPIRED_OR_NOT_YET_VALID"
    else:
        assert result == "R05.EXPIRED_OR_NOT_YET_VALID"


@pytest.mark.parametrize(
    ("side", "delta", "ok"),
    [
        (Side.BUY, Decimal(0), True),
        (Side.BUY, -_TICK, True),
        (Side.BUY, _TICK, False),
        (Side.SELL, Decimal(0), True),
        (Side.SELL, _TICK, True),
        (Side.SELL, -_TICK, False),
    ],
)
def test_limit_price_boundary_is_exact(side: Side, delta: Decimal, ok: bool) -> None:
    w = _clean()
    approved = _mint(w.basket, w.account, w.snapshot, side=side)
    basket = w.basket.model_copy(update={"legs": (_leg(side=side),)})
    world = replace(
        w,
        approved=approved,
        basket=basket,
        reservations=_reserved(side=side),
        exec_prices={"INS001": _LIMIT + delta},
    )
    assert _check(world) == (None if ok else "R05.LIMIT_PRICE_BREACHED")


def test_missing_execution_price_fails_closed() -> None:
    assert _check(replace(_clean(), exec_prices={})) == "R05.LIMIT_PRICE_BREACHED"


def test_reservation_must_match_side_account_and_cover_quantity() -> None:
    w = _clean()
    assert _check(replace(w, reservations=_reserved(side=Side.SELL))) == "R05.RESERVATION_INVALID"
    assert _check(replace(w, reservations=_reserved(account="C002"))) == "R05.RESERVATION_INVALID"
    assert _check(replace(w, reservations=_reserved(quantity=199))) == "R05.RESERVATION_INVALID"
    assert _check(replace(w, reservations=_reserved(quantity=200))) is None


def test_fewer_reservation_ids_than_legs_is_rejected() -> None:
    w = _clean()
    approved = _mint(w.basket, w.account, w.snapshot, reservation_ids=())
    assert _check(replace(w, approved=approved)) == "R05.RESERVATION_INVALID"
