"""Advisory compliance headroom calculators (Section 6.8, never authoritative)."""

from datetime import date

from atlas.compliance.cure_validation import is_cure_mode
from atlas.compliance.engine import ComplianceEngine
from atlas.contracts.enums import InstrumentStatus, PriceState, Purpose, Side
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.rules import RuleSetDef
from atlas.contracts.trades import TradeBasket, TradeLeg
from atlas.core.money import position_value
from atlas.domain.account import AccountState
from atlas.domain.market import MarketSnapshot


def max_sell_quantity(
    *,
    account: AccountState,
    instrument_id: str,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
) -> int:
    """Return advisory maximum sellable quantity min(held, capacity_sell_units) (6.8)."""
    pos = account.positions.get(instrument_id)
    if (
        pos is None
        or pos.quantity <= 0
        or instrument_id not in book
        or book.is_quarantined(instrument_id)
    ):
        return 0
    quote = snapshot.quote_for(instrument_id)
    if (
        quote is None
        or quote.status != InstrumentStatus.ACTIVE
        or quote.price_state != PriceState.FRESH
        or quote.dirty_price is None
        or quote.dirty_price <= 0
    ):
        return 0
    return min(pos.quantity, quote.capacity_sell_units)


def max_buy_quantity(
    *,
    engine: ComplianceEngine,
    account: AccountState,
    instrument_id: str,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    ruleset: RuleSetDef,
    session: int,
    session_date: date,
    pending_ruleset: RuleSetDef | None = None,
) -> int:
    """Binary search over lot multiples returning max dry-run feasible BUY quantity (6.8)."""
    if is_cure_mode(account):
        return 0
    if instrument_id not in book or book.is_quarantined(instrument_id):
        return 0
    inst = book[instrument_id]
    quote = snapshot.quote_for(instrument_id)
    if (
        quote is None
        or quote.status != InstrumentStatus.ACTIVE
        or quote.price_state != PriceState.FRESH
        or quote.dirty_price is None
        or quote.dirty_price <= 0
        or quote.capacity_buy_units <= 0
    ):
        return 0
    if account.cash_paise <= 0 or inst.lot_size <= 0:
        return 0

    lot = inst.lot_size
    max_lots_cap = quote.capacity_buy_units // lot
    if max_lots_cap <= 0:
        return 0

    unit_paise = max(1, position_value(inst, 1, quote.dirty_price))
    cash_lots = max(1, account.cash_paise // (unit_paise * lot) + 1)
    hi = min(max_lots_cap, cash_lots)

    def _feasible(qty: int) -> bool:
        lim_p = quote.dirty_price
        assert lim_p is not None
        bid = f"HDR-{session:04d}-{account.account_id}-{instrument_id}"
        basket = TradeBasket(
            basket_id=bid,
            account_id=account.account_id,
            agent_id="HEADROOM",
            purpose=Purpose.REBALANCE,
            legs=(
                TradeLeg(
                    instrument_id=instrument_id,
                    side=Side.BUY,
                    quantity=qty,
                    limit_price=lim_p,
                ),
            ),
            based_on_account_version=account.version,
            based_on_snapshot_id=snapshot.snapshot_id,
            idempotency_key=bid,
            trigger_codes=("HEADROOM",),
        )
        verdict, _ = engine.evaluate_basket(
            account=account,
            basket=basket,
            snapshot=snapshot,
            ruleset=ruleset,
            session=session,
            session_date=session_date,
            pending_ruleset=pending_ruleset,
            mint_approval=False,
            compute_evidence_hash=False,
        )
        return verdict.decision == "APPROVE"

    # Note: min_ticket_paise creates a lower hole [0] U [q_min, q_max]; check q_min first
    # Approximate min_lots needed to clear min_ticket_paise
    min_lots = max(1, (inst.min_ticket_paise + unit_paise * lot - 1) // (unit_paise * lot))
    if min_lots > hi:
        # Even hi lots might clear min_ticket if integer pricing rounds up slightly; test hi
        return hi * lot if _feasible(hi * lot) else 0

    lo = max(1, min_lots - 1)
    best = 0
    if _feasible(hi * lot):
        return hi * lot

    while lo <= hi:
        mid = (lo + hi) // 2
        if _feasible(mid * lot):
            best = mid * lot
            lo = mid + 1
        else:
            hi = mid - 1
    if best > 0:
        return best
    # Edge check: verify if hi or lo-1 alone clears min_ticket due to spread rounding
    return 0
