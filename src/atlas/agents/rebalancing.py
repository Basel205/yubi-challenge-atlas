"""RebalancingAgent: converts target weights into lot-aligned SELL-before-BUY baskets (8.6, 8.7)."""

from dataclasses import dataclass
from decimal import Decimal

from atlas.agents.base import AgentContext, trace_step
from atlas.agents.withdrawal_funding import (
    DEFAULT_SETTLEMENT_LAG,
    FUNDED_STRATEGIES,
    FundingNeed,
    funding_need,
    lead_sessions,
    net_sale_fraction,
    settlement_lags,
)
from atlas.compliance.cure_validation import is_cure_mode
from atlas.contracts.enums import Purpose, Side
from atlas.contracts.messages import TradeBasketProposedPayload
from atlas.contracts.trades import TradeBasket, TradeLeg
from atlas.core.decimal_ctx import q6
from atlas.core.money import bps_of_half_even, position_value
from atlas.domain.market import InstrumentQuote
from atlas.optimization.rounding import round_target_weights


@dataclass(frozen=True, slots=True)
class RebalancingOutput:
    """Proposal emitted by RebalancingAgent."""

    payload: TradeBasketProposedPayload | None
    trace: tuple[str, ...]


class RebalancingAgent:
    """Translate target weights to a compliant, cash-funded, lot-aligned TradeBasket."""

    role = "REBALANCING"
    name = "rebalancing_agent"

    def run(
        self,
        ctx: AgentContext,
        *,
        target_weights_bps: dict[str, int] | None,
        trigger_codes: tuple[str, ...] = (),
        objective_unattainable: bool = False,
    ) -> RebalancingOutput:
        if objective_unattainable or is_cure_mode(ctx.account) or not target_weights_bps:
            return RebalancingOutput(
                payload=None,
                trace=(trace_step("REBALANCING", "skipped"),),
            )
        if ctx.nav_paise <= 0:
            return RebalancingOutput(
                payload=None,
                trace=(trace_step("REBALANCING", "skipped_non_positive_nav"),),
            )

        band_bps = int(str(ctx.optimizer_cfg.get("band_bps", 200)))
        min_trade_bps = int(str(ctx.optimizer_cfg.get("min_trade_bps", 50)))

        deltas = round_target_weights(
            weights_bps=target_weights_bps,
            account=ctx.account,
            book=ctx.book,
            snapshot=ctx.view.snapshot,
            nav_paise=ctx.nav_paise,
            band_bps=band_bps,
            min_trade_bps=min_trade_bps,
        )
        funding = (
            funding_need(
                account=ctx.account, session=ctx.session, lead=lead_sessions(ctx.optimizer_cfg)
            )
            if ctx.strategy in FUNDED_STRATEGIES
            else FundingNeed(0, 0, None)
        )
        if not deltas and funding.gap_paise <= 0:
            return RebalancingOutput(
                payload=None,
                trace=(trace_step("REBALANCING", "within_no_trade_band"),),
            )

        quotes = {q.instrument_id: q for q in ctx.view.snapshot.quotes}
        raw_fees = (
            ctx.costs_config.get("fee_bps")
            if isinstance(ctx.costs_config.get("fee_bps"), dict)
            else {}
        )
        fee_map = (
            {str(k): int(str(v)) for k, v in raw_fees.items()} if isinstance(raw_fees, dict) else {}
        )

        sell_legs: list[TradeLeg] = []
        raw_buys = []
        for d in deltas:
            inst = ctx.book[d.instrument_id]
            q = quotes.get(d.instrument_id)
            if q is None or q.dirty_price is None or q.dirty_price <= 0:
                continue
            if d.side == "SELL":
                max_s = ctx.max_sell_qty_fn(ctx.account, d.instrument_id)
                held = ctx.account.positions[d.instrument_id].quantity
                qty = min(d.quantity, max_s)
                if qty <= 0:
                    continue
                if qty < held:
                    qty = (qty // inst.lot_size) * inst.lot_size
                    if qty <= 0:
                        continue
                    val = position_value(inst, qty, q.dirty_price)
                    if val < inst.min_ticket_paise:
                        continue
                slip = Decimal(q.half_spread_bps + 25) / Decimal("10000")
                lim_p = max(Decimal("0.000001"), q6(q.dirty_price * (Decimal("1") - slip)))
                sell_legs.append(
                    TradeLeg(
                        instrument_id=d.instrument_id,
                        side=Side.SELL,
                        quantity=qty,
                        limit_price=lim_p,
                    )
                )
            else:
                raw_buys.append((d, inst, q))

        funding_legs = _funding_sells(
            ctx=ctx, funding=funding, sell_legs=sell_legs, quotes=quotes, fee_map=fee_map
        )
        sell_legs.extend(funding_legs)
        if funding_legs:
            trigger_codes = (*trigger_codes, "WITHDRAWAL_FUNDING")

        # Sells execute to receivables (cash stays <= current cash_paise for same-session buys).
        # Cash reserved for announced withdrawals is never spent on buys (ADR-0011).
        cash_avail = ctx.account.cash_paise - funding.reserve_paise
        buy_legs: list[TradeLeg] = []
        # Deterministic largest-target buys first, ties by instrument_id
        for d, inst, q in sorted(
            raw_buys, key=lambda item: (-item[0].target_weight_bps, item[0].instrument_id)
        ):
            if cash_avail <= 0:
                break
            max_b = ctx.max_buy_qty_fn(ctx.account, d.instrument_id)
            qty = min(d.quantity, max_b)
            if qty <= 0:
                continue

            price = q.dirty_price
            assert price is not None
            exec_factor = Decimal("1") + Decimal(q.half_spread_bps) / Decimal("10000")
            exec_p = q6(price * exec_factor)
            fee_b = fee_map.get(inst.asset_class.value, 10)
            lot = inst.lot_size
            while qty > 0:
                gross = position_value(inst, qty, exec_p)
                fee = bps_of_half_even(gross, fee_b)
                if gross + fee <= cash_avail and gross >= inst.min_ticket_paise:
                    break
                qty -= lot
            if qty <= 0:
                continue

            gross = position_value(inst, qty, exec_p)
            fee = bps_of_half_even(gross, fee_b)
            if gross + fee > cash_avail or gross < inst.min_ticket_paise:
                continue
            cash_avail -= gross + fee
            lim_p = q6(price * (Decimal("1") + Decimal(q.half_spread_bps + 25) / Decimal("10000")))
            buy_legs.append(
                TradeLeg(
                    instrument_id=d.instrument_id,
                    side=Side.BUY,
                    quantity=qty,
                    limit_price=lim_p,
                )
            )

        legs = tuple(
            [
                *sorted(sell_legs, key=lambda x: x.instrument_id),
                *sorted(buy_legs, key=lambda x: x.instrument_id),
            ]
        )
        if not legs:
            return RebalancingOutput(
                payload=None,
                trace=(trace_step("REBALANCING", "zero_feasible_legs"),),
            )

        # Classify purpose cleanly within Role.REBALANCING permissions
        if sell_legs and not buy_legs:
            purpose = Purpose.RAISE_CASH
        elif (
            buy_legs
            and not sell_legs
            and (ctx.has_cash_inflow_or_settlement or ctx.account.cash_paise >= ctx.nav_paise // 5)
        ):
            purpose = Purpose.DEPLOY_CASH
        else:
            purpose = Purpose.REBALANCE

        bid = f"BSK-{ctx.session:04d}-{ctx.account.account_id}-REBAL"
        basket = TradeBasket(
            basket_id=bid,
            account_id=ctx.account.account_id,
            agent_id=self.name,
            purpose=purpose,
            legs=legs,
            based_on_account_version=ctx.account.version,
            based_on_snapshot_id=ctx.view.snapshot.snapshot_id,
            idempotency_key=bid,
            trigger_codes=trigger_codes if trigger_codes else ("REBALANCE",),
        )

        # Dry-run check with gate: if composite basket rejects, try SELL-only or single-leg trim
        verdict = ctx.dry_run_fn(ctx.account, basket)
        if verdict.decision != "APPROVE":
            trimmed = _trim_rebalance_until_approved(ctx=ctx, basket=basket, agent_name=self.name)
            if trimmed is None and funding.gap_paise > 0:
                # The rebalance failed the dry run; still raise the cash an announced
                # withdrawal needs with a basket of funding sales only (ADR-0011).
                trimmed = _funding_only_basket(
                    ctx=ctx, funding=funding, quotes=quotes, fee_map=fee_map, basket_id=bid
                )
            if trimmed is None:
                return RebalancingOutput(
                    payload=None,
                    trace=(
                        trace_step("REBALANCING", f"dry_run_rejected:{','.join(verdict.failed)}"),
                    ),
                )
            basket = trimmed

        return RebalancingOutput(
            payload=TradeBasketProposedPayload(basket=basket),
            trace=(
                trace_step(
                    "REBALANCING",
                    f"purpose={basket.purpose.value},legs={len(basket.legs)}",
                ),
            ),
        )


def _funding_only_basket(
    *,
    ctx: AgentContext,
    funding: FundingNeed,
    quotes: dict[str, InstrumentQuote],
    fee_map: dict[str, int],
    basket_id: str,
) -> TradeBasket | None:
    """A RAISE_CASH basket of funding sales only, or None if it fails the dry run."""
    legs = _funding_sells(ctx=ctx, funding=funding, sell_legs=[], quotes=quotes, fee_map=fee_map)
    if not legs:
        return None
    basket = TradeBasket(
        basket_id=basket_id,
        account_id=ctx.account.account_id,
        agent_id=RebalancingAgent.name,
        purpose=Purpose.RAISE_CASH,
        legs=tuple(sorted(legs, key=lambda x: x.instrument_id)),
        based_on_account_version=ctx.account.version,
        based_on_snapshot_id=ctx.view.snapshot.snapshot_id,
        idempotency_key=basket_id,
        trigger_codes=("WITHDRAWAL_FUNDING",),
    )
    return basket if ctx.dry_run_fn(ctx.account, basket).decision == "APPROVE" else None


def _funding_sells(
    *,
    ctx: AgentContext,
    funding: FundingNeed,
    sell_legs: list[TradeLeg],
    quotes: dict[str, InstrumentQuote],
    fee_map: dict[str, int],
) -> list[TradeLeg]:
    """SELL legs that raise ``funding.gap_paise`` before ``funding.deadline_session``.

    Proceeds of the planned sells that settle in time count first. Then held instruments are
    sold in order of settlement lag, liquidity tier and instrument id, in whole lots, rounded
    up so the estimated net proceeds (after spread and fee) cover the gap.
    """
    if funding.gap_paise <= 0 or funding.deadline_session is None:
        return []
    window = funding.deadline_session - ctx.session
    lags = settlement_lags(ctx.costs_config)

    def lag_of(iid: str) -> int:
        return lags.get(ctx.book[iid].asset_class.value, DEFAULT_SETTLEMENT_LAG)

    def net_value(iid: str, qty: int) -> int:
        inst, q = ctx.book[iid], quotes[iid]
        assert q.dirty_price is not None
        frac = net_sale_fraction(q.half_spread_bps, fee_map.get(inst.asset_class.value, 10))
        return int(Decimal(position_value(inst, qty, q.dirty_price)) * frac)

    remaining = funding.gap_paise - sum(
        net_value(leg.instrument_id, leg.quantity)
        for leg in sell_legs
        if lag_of(leg.instrument_id) <= window
    )
    planned = {leg.instrument_id for leg in sell_legs}
    candidates = sorted(
        (
            iid
            for iid, pos in ctx.account.positions.items()
            if pos.quantity > 0 and iid in ctx.book and iid not in planned
        ),
        key=lambda iid: (lag_of(iid), ctx.book[iid].liquidity_tier, iid),
    )
    legs: list[TradeLeg] = []
    for iid in candidates:
        if remaining <= 0:
            break
        if lag_of(iid) > window:
            continue
        inst = ctx.book[iid]
        q = quotes.get(iid)
        if q is None or q.dirty_price is None or q.dirty_price <= 0:
            continue
        max_s = ctx.max_sell_qty_fn(ctx.account, iid)
        if max_s <= 0:
            continue
        lot_net = net_value(iid, inst.lot_size)
        if lot_net <= 0:
            continue
        qty = -(-remaining // lot_net) * inst.lot_size
        lot_gross = position_value(inst, inst.lot_size, q.dirty_price)
        if position_value(inst, qty, q.dirty_price) < inst.min_ticket_paise and lot_gross > 0:
            qty = -(-inst.min_ticket_paise // lot_gross) * inst.lot_size
        held = ctx.account.positions[iid].quantity
        qty = min(qty, max_s, held)
        if qty < held:
            qty = (qty // inst.lot_size) * inst.lot_size
            if qty <= 0 or position_value(inst, qty, q.dirty_price) < inst.min_ticket_paise:
                continue
        slip = Decimal(q.half_spread_bps + 25) / Decimal("10000")
        legs.append(
            TradeLeg(
                instrument_id=iid,
                side=Side.SELL,
                quantity=qty,
                limit_price=max(Decimal("0.000001"), q6(q.dirty_price * (Decimal("1") - slip))),
            )
        )
        remaining -= net_value(iid, qty)
    return legs


def _trim_rebalance_until_approved(
    *,
    ctx: AgentContext,
    basket: TradeBasket,
    agent_name: str,
) -> TradeBasket | None:
    """Deterministically drop marginal BUY legs (smallest first) to rescue gate compliance."""
    sells = [leg for leg in basket.legs if leg.side == Side.SELL]
    buys = [leg for leg in basket.legs if leg.side == Side.BUY]
    for drop_k in range(1, len(buys) + 1):
        kept_buys = buys[: len(buys) - drop_k]
        cand_legs = tuple([*sells, *kept_buys])
        if not cand_legs:
            continue
        purpose = Purpose.RAISE_CASH if (sells and not kept_buys) else basket.purpose
        bid = f"BSK-{ctx.session:04d}-{ctx.account.account_id}-REBAL"
        cand = TradeBasket(
            basket_id=bid,
            account_id=ctx.account.account_id,
            agent_id=agent_name,
            purpose=purpose,
            legs=cand_legs,
            based_on_account_version=ctx.account.version,
            based_on_snapshot_id=ctx.view.snapshot.snapshot_id,
            idempotency_key=bid,
            trigger_codes=basket.trigger_codes,
        )
        if ctx.dry_run_fn(ctx.account, cand).decision == "APPROVE":
            return cand
    return None
