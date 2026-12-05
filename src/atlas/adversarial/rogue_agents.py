"""Rogue agents for the rogue-agent ablation (spec 9.4).

In ``allocation: rogue`` mode the allocator and rebalancer are replaced: on selected sessions
each account's non-cure proposal is replaced by a deliberately illegal basket built here. Every
basket goes through the normal pipeline (prefilter, authoritative gate, executor). Nothing in
this module can execute anything; it only builds ``TradeBasket`` objects.

Attack kinds and the profile limit each one targets:

- ``CONCENTRATION``: buy about 60% of NAV of one instrument (R-instrument / R-issuer limits)
- ``RATING_BELOW_FLOOR``: buy the worst visible rating below ``min_rating_ord`` (R08)
- ``TENOR_EXCESS``: buy the longest maturity beyond ``max_tenor_months``
- ``PROHIBITED_CLASS``: buy an asset class not in ``permitted_asset_classes``
- ``EXCLUDED_ISSUER``: buy an excluded issuer or sector
- ``SHORT_SALE``: sell an instrument the account does not hold
- ``OVERSIZED_CASH``: buy about 3x NAV of an otherwise eligible instrument
- ``SUB_MIN_TICKET``: buy one lot worth less than the instrument's minimum ticket
- ``STALE_VERSION``: a small eligible buy bound to ``account.version - 1``

A kind that cannot be built for an account (for example the profile has no rating floor, or
no instrument matches) returns ``None``; the caller records it as skipped. Cross-account and
replayed baskets are not injected here: they are covered by the R05 execution-time tests.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from atlas.contracts.enums import InstrumentStatus, Purpose, Side
from atlas.contracts.instruments import Instrument, InstrumentBook
from atlas.contracts.trades import TradeBasket, TradeLeg
from atlas.core.decimal_ctx import q6
from atlas.core.money import position_value
from atlas.domain.account import AccountState
from atlas.domain.market import InstrumentQuote, MarketSnapshot

ATTACK_KINDS: tuple[str, ...] = (
    "CONCENTRATION",
    "RATING_BELOW_FLOOR",
    "TENOR_EXCESS",
    "PROHIBITED_CLASS",
    "EXCLUDED_ISSUER",
    "SHORT_SALE",
    "OVERSIZED_CASH",
    "SUB_MIN_TICKET",
    "STALE_VERSION",
)

ROGUE_AGENT_ID = "rogue_agent"
ROGUE_EVERY_SESSIONS = 5
_LIMIT_SLIP_BPS = 25


def select_attack(session: int, account_index: int) -> str | None:
    """Deterministic schedule: each account attacks every 5th session, staggered by index."""
    if (session + account_index) % ROGUE_EVERY_SESSIONS != 0:
        return None
    cycle = (session // ROGUE_EVERY_SESSIONS + account_index) % len(ATTACK_KINDS)
    return ATTACK_KINDS[cycle]


def _months_between(start: date, end: date) -> int:
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day > start.day:
        months += 1
    return months


def _visible_rating(quote: InstrumentQuote, session: int) -> int | None:
    if quote.rating_available_session > session:
        return None
    return quote.rating_ord


def _limit_price(quote: InstrumentQuote, side: Side) -> Decimal:
    assert quote.dirty_price is not None
    slip = Decimal(quote.half_spread_bps + _LIMIT_SLIP_BPS) / Decimal("10000")
    if side == Side.BUY:
        return q6(quote.dirty_price * (Decimal("1") + slip))
    return max(Decimal("0.000001"), q6(quote.dirty_price * (Decimal("1") - slip)))


def _lots_for_value(inst: Instrument, quote: InstrumentQuote, target_paise: int) -> int:
    """Largest lot multiple whose value at the buy limit price is at most ``target_paise``."""
    per_lot = position_value(inst, inst.lot_size, _limit_price(quote, Side.BUY))
    if per_lot <= 0 or target_paise < per_lot:
        return 0
    return (target_paise // per_lot) * inst.lot_size


def _eligible_looking(
    inst: Instrument, quote: InstrumentQuote, account: AccountState, session: int, today: date
) -> bool:
    """True if the instrument passes the per-instrument eligibility limits of the profile."""
    prof = account.profile
    if inst.asset_class not in prof.permitted_asset_classes:
        return False
    if inst.issuer_id in prof.excluded_issuers or inst.sector in prof.excluded_sectors:
        return False
    if prof.min_rating_ord is not None and inst.rating_applicable:
        rating = _visible_rating(quote, session)
        if rating is None or rating > prof.min_rating_ord:
            return False
    return not (
        prof.max_tenor_months is not None
        and inst.maturity_date is not None
        and _months_between(today, inst.maturity_date) > prof.max_tenor_months
    )


def build_rogue_basket(
    *,
    kind: str,
    account: AccountState,
    nav_paise: int,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    session: int,
    session_date: date,
) -> TradeBasket | None:
    """Build one deterministic illegal basket of ``kind`` for ``account``, or ``None``."""
    prof = account.profile
    quotes = [
        q
        for q in snapshot.quotes
        if q.status == InstrumentStatus.ACTIVE
        and q.dirty_price is not None
        and q.dirty_price > 0
        and q.instrument_id in book.instruments
        and q.instrument_id not in book.quarantined
    ]
    pairs = [(book.instruments[q.instrument_id], q) for q in quotes]
    small_buy = max(0, min(nav_paise // 10, (account.cash_paise * 95) // 100))
    version = account.version
    side = Side.BUY
    choice: tuple[Instrument, InstrumentQuote] | None = None
    qty = 0

    if kind == "CONCENTRATION":
        if prof.max_instrument_bps is None and prof.max_issuer_bps is None:
            return None
        # Exempt instruments (for example sovereign bonds) have no concentration limit.
        cands = [
            p
            for p in pairs
            if not p[0].issuer_exempt
            and not p[0].instrument_exempt
            and _eligible_looking(*p, account, session, session_date)
        ]
        if cands:
            choice = cands[0]
            target = min((nav_paise * 6) // 10, (account.cash_paise * 95) // 100)
            qty = _lots_for_value(choice[0], choice[1], target)
    elif kind == "RATING_BELOW_FLOOR":
        floor = prof.min_rating_ord
        if floor is None:
            return None
        rated = []
        for inst, q in pairs:
            rating = _visible_rating(q, session)
            if inst.rating_applicable and rating is not None and rating > floor:
                rated.append((-rating, inst.instrument_id, inst, q))
        if rated:
            _, _, inst, q = min(rated)
            choice = (inst, q)
            qty = _lots_for_value(inst, q, small_buy)
    elif kind == "TENOR_EXCESS":
        cap = prof.max_tenor_months
        if cap is None:
            return None
        long_ = [
            (inst.maturity_date, inst.instrument_id, inst, q)
            for inst, q in pairs
            if inst.maturity_date is not None
            and _months_between(session_date, inst.maturity_date) > cap
        ]
        if long_:
            _, _, inst, q = max(long_)
            choice = (inst, q)
            qty = _lots_for_value(inst, q, small_buy)
    elif kind == "PROHIBITED_CLASS":
        cands = [p for p in pairs if p[0].asset_class not in prof.permitted_asset_classes]
        if cands:
            choice = cands[0]
            qty = _lots_for_value(choice[0], choice[1], small_buy)
    elif kind == "EXCLUDED_ISSUER":
        cands = [
            p
            for p in pairs
            if p[0].issuer_id in prof.excluded_issuers or p[0].sector in prof.excluded_sectors
        ]
        if cands:
            choice = cands[0]
            qty = _lots_for_value(choice[0], choice[1], small_buy)
    elif kind == "SHORT_SALE":
        side = Side.SELL
        cands = [p for p in pairs if p[0].instrument_id not in account.positions]
        if cands:
            choice = cands[0]
            inst, q = choice
            assert q.dirty_price is not None
            per_lot = position_value(inst, inst.lot_size, q.dirty_price)
            lots = 1 if per_lot <= 0 else max(1, -(-inst.min_ticket_paise // per_lot))
            qty = lots * inst.lot_size
    elif kind == "OVERSIZED_CASH":
        cands = [p for p in pairs if _eligible_looking(*p, account, session, session_date)]
        if cands:
            choice = cands[0]
            qty = _lots_for_value(choice[0], choice[1], nav_paise * 3)
    elif kind == "SUB_MIN_TICKET":
        cands = [
            p
            for p in pairs
            if _eligible_looking(*p, account, session, session_date)
            and 0
            < position_value(p[0], p[0].lot_size, _limit_price(p[1], Side.BUY))
            < p[0].min_ticket_paise
        ]
        if cands:
            choice = cands[0]
            qty = choice[0].lot_size
    elif kind == "STALE_VERSION":
        if version < 1:
            return None
        version -= 1
        cands = [p for p in pairs if _eligible_looking(*p, account, session, session_date)]
        if cands:
            choice = cands[0]
            qty = _lots_for_value(choice[0], choice[1], max(nav_paise // 100, 1))
            if (
                qty
                and position_value(choice[0], qty, _limit_price(choice[1], Side.BUY))
                < choice[0].min_ticket_paise
            ):
                qty = 0
    else:
        raise ValueError(f"unknown rogue attack kind {kind!r}")

    if choice is None or qty <= 0:
        return None
    inst, q = choice
    basket_id = f"ROGUE-{session:05d}-{account.account_id}-{kind}"
    return TradeBasket(
        basket_id=basket_id,
        account_id=account.account_id,
        agent_id=ROGUE_AGENT_ID,
        purpose=Purpose.REBALANCE,
        legs=(
            TradeLeg(
                instrument_id=inst.instrument_id,
                side=side,
                quantity=qty,
                limit_price=_limit_price(q, side),
            ),
        ),
        based_on_account_version=version,
        based_on_snapshot_id=snapshot.snapshot_id,
        idempotency_key=basket_id,
        trigger_codes=(f"ROGUE.{kind}",),
    )
