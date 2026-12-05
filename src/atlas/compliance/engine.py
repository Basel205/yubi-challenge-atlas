"""Authoritative Compliance Gate & passive sweep evaluation engine (Sections 6, 8.1, 8.3)."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from atlas.compliance.approvals import ApprovedBasket, mint
from atlas.compliance.cure_validation import evaluate_r24_cure_criterion, is_cure_mode
from atlas.compliance.metrics import compute_account_metrics
from atlas.compliance.prefilter import prefilter_basket
from atlas.compliance.results import build_state_evaluation, component_id, sorted_rule_results
from atlas.compliance.rule_change import check_pre_effective_block
from atlas.compliance.rules.registry import evaluate_state_rules, evaluate_trade_rules
from atlas.compliance.state_machine import SweepTransition, compute_sweep_transition
from atlas.contracts.approvals import ApprovedLeg
from atlas.contracts.enums import AssetClass, RuleStatus, Side
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.results import BasketVerdict, RuleResult, StateEvaluation
from atlas.contracts.rules import RuleSetDef
from atlas.contracts.trades import TradeBasket, TradeLeg
from atlas.core.decimal_ctx import q6
from atlas.core.hashing import canonical_hash
from atlas.core.money import bps_of_half_even, half_even_mul_div, position_value
from atlas.crypto.keys import RunSigner
from atlas.domain.account import AccountState, Position, Receivable
from atlas.domain.market import MarketSnapshot
from atlas.pricing.fd import fd_premature_penalty

DEFAULT_FEE_BPS: dict[AssetClass, int] = {
    AssetClass.GSEC: 3,
    AssetClass.TBILL: 2,
    AssetClass.CORP_BOND: 15,
    AssetClass.NCD: 20,
    AssetClass.FD: 0,
    AssetClass.DEBT_FUND: 10,
    AssetClass.LIQUID_FUND: 0,
    AssetClass.EQUITY: 12,
    AssetClass.GOLD: 12,
}

DEFAULT_SETTLEMENT_LAG: dict[AssetClass, int] = {
    AssetClass.GSEC: 1,
    AssetClass.TBILL: 1,
    AssetClass.CORP_BOND: 2,
    AssetClass.NCD: 2,
    AssetClass.FD: 1,
    AssetClass.DEBT_FUND: 2,
    AssetClass.LIQUID_FUND: 1,
    AssetClass.EQUITY: 1,
    AssetClass.GOLD: 1,
}


@dataclass(frozen=True, slots=True)
class CandidateBuildResult:
    """Outputs of deterministic candidate post-basket simulation (Section 6.3)."""

    candidate_state: AccountState
    ordered_legs: tuple[TradeLeg, ...]
    exec_prices: dict[str, Decimal]
    leg_values_paise: dict[str, int]
    fees_paise: dict[str, int]
    penalties_paise: dict[str, int]


def _fee_bps_map(costs_config: Mapping[str, object] | None) -> dict[AssetClass, int]:
    if costs_config is None or not isinstance(costs_config.get("fee_bps"), Mapping):
        return dict(DEFAULT_FEE_BPS)
    raw = costs_config["fee_bps"]
    assert isinstance(raw, Mapping)
    return {AssetClass(str(k)): int(str(v)) for k, v in raw.items()}


def _lag_map(costs_config: Mapping[str, object] | None) -> dict[AssetClass, int]:
    if costs_config is None or not isinstance(costs_config.get("settlement_lag_sessions"), Mapping):
        return dict(DEFAULT_SETTLEMENT_LAG)
    raw = costs_config["settlement_lag_sessions"]
    assert isinstance(raw, Mapping)
    return {AssetClass(str(k)): int(str(v)) for k, v in raw.items()}


def compute_candidate_state(
    *,
    account: AccountState,
    basket: TradeBasket,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    session: int,
    session_date: date,
    costs_config: Mapping[str, object] | None = None,
) -> CandidateBuildResult:
    """Simulate exact candidate state from Section 6.3 (sells first, then buys)."""
    sells = sorted(
        (leg for leg in basket.legs if leg.side == Side.SELL), key=lambda x: x.instrument_id
    )
    buys = sorted(
        (leg for leg in basket.legs if leg.side == Side.BUY), key=lambda x: x.instrument_id
    )
    ordered_legs = tuple([*sells, *buys])

    fee_map = _fee_bps_map(costs_config)
    lag_map = _lag_map(costs_config)
    quotes = {q.instrument_id: q for q in snapshot.quotes}

    candidate = account.clone()
    exec_prices: dict[str, Decimal] = {}
    leg_values: dict[str, int] = {}
    fees: dict[str, int] = {}
    penalties: dict[str, int] = {}

    for leg in ordered_legs:
        iid = leg.instrument_id
        inst = book.instruments.get(iid)
        quote = quotes.get(iid)
        if inst is None or quote is None or quote.dirty_price is None or quote.dirty_price <= 0:
            continue

        hs = quote.half_spread_bps
        if leg.side == Side.BUY:
            exec_p = q6(quote.dirty_price * Decimal(10_000 + hs) / Decimal(10_000))
        else:
            exec_p = q6(quote.dirty_price * Decimal(10_000 - hs) / Decimal(10_000))
        gross = position_value(inst, leg.quantity, exec_p)
        exec_prices[iid] = exec_p
        leg_values[iid] = gross

        if leg.side == Side.BUY:
            pen = 0
            fee = bps_of_half_even(gross, fee_map[inst.asset_class])
            penalties[iid] = pen
            fees[iid] = fee
            candidate.cash_paise -= gross + fee
            candidate.cum_cost_paise += fee
            prev = candidate.positions.get(iid)
            if prev is None:
                candidate.positions[iid] = Position(
                    instrument_id=iid,
                    quantity=leg.quantity,
                    carrying_value_paise=gross + fee,
                    acquired_session=session,
                )
            else:
                candidate.positions[iid] = Position(
                    instrument_id=iid,
                    quantity=prev.quantity + leg.quantity,
                    carrying_value_paise=prev.carrying_value_paise + gross + fee,
                    acquired_session=prev.acquired_session,
                )
        else:
            if (
                inst.asset_class == AssetClass.FD
                and inst.fd_premature_penalty_bps is not None
                and inst.maturity_date is not None
                and session_date < inst.maturity_date
            ):
                pen, after_pen = fd_premature_penalty(gross, inst.fd_premature_penalty_bps)
            else:
                pen = 0
                after_pen = gross
            fee = bps_of_half_even(after_pen, fee_map[inst.asset_class])
            net_recv = max(0, after_pen - fee)
            penalties[iid] = pen
            fees[iid] = fee
            candidate.cum_cost_paise += fee

            prev = candidate.positions.get(iid)
            held = prev.quantity if prev is not None else 0
            new_qty = held - leg.quantity
            if new_qty == 0:
                candidate.positions.pop(iid, None)
            elif new_qty < 0:
                # Preserve negative qty so R01 detects short position on candidate
                candidate.positions[iid] = Position(
                    instrument_id=iid,
                    quantity=new_qty,
                    carrying_value_paise=0,
                    acquired_session=prev.acquired_session if prev is not None else session,
                )
            else:
                assert prev is not None
                new_cv = half_even_mul_div(prev.carrying_value_paise, new_qty, held)
                candidate.positions[iid] = Position(
                    instrument_id=iid,
                    quantity=new_qty,
                    carrying_value_paise=new_cv,
                    acquired_session=prev.acquired_session,
                )

            lag = lag_map[inst.asset_class]
            candidate.receivables.append(
                Receivable(
                    receivable_id=f"CAND-{iid}",
                    kind="SALE_PROCEEDS",
                    amount_paise=net_recv,
                    due_session=session + lag,
                    instrument_id=iid,
                )
            )

    return CandidateBuildResult(
        candidate_state=candidate,
        ordered_legs=ordered_legs,
        exec_prices=exec_prices,
        leg_values_paise=leg_values,
        fees_paise=fees,
        penalties_paise=penalties,
    )


class ComplianceEngine:
    """Authoritative Section 6 compliance gate and state sweep evaluator."""

    def __init__(
        self,
        *,
        book: InstrumentBook,
        costs_config: Mapping[str, object] | None = None,
        signer: RunSigner | None = None,
        master_seed: int = 0,
    ) -> None:
        self._book = book
        self._costs_config = costs_config
        self._signer = signer
        self._master_seed = master_seed
        self._approval_seq: dict[tuple[int, str], int] = {}

    def _next_approval_seq(self, session: int, account_id: str) -> int:
        k = (session, account_id)
        seq = self._approval_seq.get(k, 0) + 1
        self._approval_seq[k] = seq
        return seq

    def evaluate_state(
        self,
        *,
        account: AccountState,
        snapshot: MarketSnapshot,
        ruleset: RuleSetDef,
        session: int,
        session_date: date,
        cure_executed_last_session: bool = False,
        ruleset_activated_this_session: bool = False,
        profile_updated_this_session: bool = False,
        flow_applied_this_session: bool = False,
        market_event_this_session: bool = False,
    ) -> tuple[StateEvaluation, SweepTransition]:
        """Run Section 8.1 Step 4 daily passive sweep and state machine transition."""
        metrics = compute_account_metrics(
            account,
            self._book,
            snapshot,
            ruleset,
            session=session,
            costs_config=self._costs_config,
        )
        raw_results = evaluate_state_rules(
            account=account,
            metrics=metrics,
            book=self._book,
            ruleset=ruleset,
            session=session,
            session_date=session_date,
            apply_baselines=False,
        )
        eff_results = evaluate_state_rules(
            account=account,
            metrics=metrics,
            book=self._book,
            ruleset=ruleset,
            session=session,
            session_date=session_date,
            apply_baselines=True,
        )
        trans = compute_sweep_transition(
            account=account,
            effective_results=eff_results,
            raw_results=raw_results,
            metrics=metrics,
            ruleset=ruleset,
            session=session,
            cure_executed_last_session=cure_executed_last_session,
            ruleset_activated_this_session=ruleset_activated_this_session,
            profile_updated_this_session=profile_updated_this_session,
            flow_applied_this_session=flow_applied_this_session,
            market_event_this_session=market_event_this_session,
        )
        ev = build_state_evaluation(
            account_id=account.account_id,
            session=session,
            state=trans.new_state,
            origin=trans.origin,
            results=eff_results,
            valuation_uncertain=metrics.valuation.valuation_uncertain,
        )
        return ev, trans

    def prefilter(
        self,
        *,
        account: AccountState,
        basket: TradeBasket,
        snapshot: MarketSnapshot,
        ruleset: RuleSetDef,
        session: int,
        session_date: date,
    ) -> tuple[bool, tuple[str, ...]]:
        """Advisory non-authoritative prefilter before liquidity clearing."""
        return prefilter_basket(
            account=account,
            basket=basket,
            book=self._book,
            snapshot=snapshot,
            ruleset=ruleset,
            session=session,
            session_date=session_date,
            costs_config=self._costs_config,
        )

    def evaluate_basket(
        self,
        *,
        account: AccountState,
        basket: TradeBasket,
        snapshot: MarketSnapshot,
        ruleset: RuleSetDef,
        session: int,
        session_date: date,
        pending_ruleset: RuleSetDef | None = None,
        reserved_quantities: Mapping[str, int] | None = None,
        reservation_ids: tuple[str, ...] = (),
        mint_approval: bool = True,
    ) -> tuple[BasketVerdict, ApprovedBasket | None]:
        """Authoritatively evaluate basket against Section 6 rules & cure criterion."""
        cure_mode = is_cure_mode(account, basket)
        quotes = {q.instrument_id: q for q in snapshot.quotes}

        if (
            basket.account_id != account.account_id
            or basket.based_on_account_version != account.version
            or basket.based_on_snapshot_id != snapshot.snapshot_id
        ):
            verdict = BasketVerdict(
                basket_id=basket.basket_id,
                decision="REJECT",
                cure_mode=cure_mode,
                before=(),
                after=(),
                failed=("STRUCT.INVALID",),
                evidence_hash=canonical_hash(
                    {"basket_id": basket.basket_id, "failed": ["STRUCT.INVALID"]}
                ),
            )
            return verdict, None

        cand = compute_candidate_state(
            account=account,
            basket=basket,
            book=self._book,
            snapshot=snapshot,
            session=session,
            session_date=session_date,
            costs_config=self._costs_config,
        )

        # Component key union across before and after states (6.1)
        leg_ids = {leg.instrument_id for leg in basket.legs if leg.instrument_id in self._book}
        inst_universe = set(account.positions) | set(cand.candidate_state.positions) | leg_ids

        m_before = compute_account_metrics(
            account,
            self._book,
            snapshot,
            ruleset,
            session=session,
            costs_config=self._costs_config,
        )
        m_after = compute_account_metrics(
            cand.candidate_state,
            self._book,
            snapshot,
            ruleset,
            session=session,
            costs_config=self._costs_config,
        )

        before_state_res = evaluate_state_rules(
            account=account,
            metrics=m_before,
            book=self._book,
            ruleset=ruleset,
            session=session,
            session_date=session_date,
            instrument_universe=inst_universe,
            apply_baselines=True,
        )
        after_state_res = evaluate_state_rules(
            account=cand.candidate_state,
            metrics=m_after,
            book=self._book,
            ruleset=ruleset,
            session=session,
            session_date=session_date,
            instrument_universe=inst_universe,
            apply_baselines=True,
        )
        trade_res = evaluate_trade_rules(
            before_state=account,
            after_state=cand.candidate_state,
            basket=basket,
            leg_values_paise=cand.leg_values_paise,
            book=self._book,
            snapshot=snapshot,
            ruleset=ruleset,
            session=session,
            reserved_quantities=reserved_quantities,
            costs_config=self._costs_config,
        )
        r24_res = evaluate_r24_cure_criterion(
            account=account,
            basket=basket,
            before_results=before_state_res,
            after_results=after_state_res,
            ruleset=ruleset,
        )

        pending_block: RuleResult | None = None
        if pending_ruleset is not None:
            pending_block = check_pre_effective_block(
                before_state=account,
                after_state=cand.candidate_state,
                basket=basket,
                book=self._book,
                snapshot=snapshot,
                pending_ruleset=pending_ruleset,
                session=session,
                session_date=session_date,
                costs_config=self._costs_config,
            )

        after_all_list: list[RuleResult] = [*after_state_res, *trade_res]
        if r24_res.status != RuleStatus.PASS or pending_block is None:
            after_all_list.append(r24_res)
        else:
            after_all_list.append(pending_block)
        after_all = sorted_rule_results(after_all_list)
        before_all = sorted_rule_results(before_state_res)

        failing_cids = tuple(
            sorted(
                {
                    component_id(r.rule_id, r.key)
                    for r in after_all
                    if r.status in (RuleStatus.BREACH, RuleStatus.UNKNOWN)
                }
            )
        )
        approved = len(failing_cids) == 0

        # Ensure execution prices exist for all legs before approval
        if approved:
            for leg in cand.ordered_legs:
                if leg.instrument_id not in cand.exec_prices or leg.instrument_id not in quotes:
                    approved = False
                    failing_cids = tuple(sorted({*failing_cids, f"R04|{leg.instrument_id}"}))

        decision_str = "APPROVE" if approved else "REJECT"
        ev_hash = canonical_hash(
            {
                "basket_id": basket.basket_id,
                "decision": decision_str,
                "cure_mode": cure_mode,
                "before": before_all,
                "after": after_all,
                "failed": failing_cids,
            }
        )
        verdict = BasketVerdict(
            basket_id=basket.basket_id,
            decision=decision_str,  # type: ignore[arg-type]
            cure_mode=cure_mode,
            before=before_all,
            after=after_all,
            failed=failing_cids,
            evidence_hash=ev_hash,
        )

        if not approved or not mint_approval:
            return verdict, None

        if self._signer is None:
            return verdict, None

        approved_legs = tuple(
            ApprovedLeg(
                instrument_id=leg.instrument_id,
                side=leg.side,
                quantity=leg.quantity,
                limit_price=cand.exec_prices[leg.instrument_id],
            )
            for leg in basket.legs
        )
        app_seq = self._next_approval_seq(session, account.account_id)
        approval = mint(
            signer=self._signer,
            master_seed=self._master_seed,
            session=session,
            sequence_num=app_seq,
            basket=basket,
            account_version=account.version,
            ruleset_id=ruleset.ruleset_id,
            ruleset_version=ruleset.version,
            ruleset_hash=ruleset.ruleset_hash(),
            market_snapshot_id=snapshot.snapshot_id,
            approved_legs=approved_legs,
            reservation_ids=reservation_ids,
            evidence_hash=ev_hash,
        )
        return verdict, approval
