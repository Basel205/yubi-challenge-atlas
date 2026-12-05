"""RebalancingAgent: converts target weights into lot-aligned SELL-before-BUY baskets (8.6, 8.7)."""

from dataclasses import dataclass
from decimal import Decimal

from atlas.agents.base import AgentContext, trace_step
from atlas.compliance.cure_validation import is_cure_mode
from atlas.contracts.enums import Purpose, Side
from atlas.contracts.messages import TradeBasketProposedPayload
from atlas.contracts.trades import TradeBasket, TradeLeg
from atlas.core.decimal_ctx import q6
from atlas.core.money import bps_of_half_even, position_value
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
        if not deltas:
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

        # Sells execute to receivables (cash stays <= current cash_paise for same-session buys).
        cash_avail = ctx.account.cash_paise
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
