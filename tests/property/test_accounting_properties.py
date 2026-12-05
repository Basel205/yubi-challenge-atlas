"""Hypothesis property tests verifying double-entry identities I1-I7 (Section 9.7)."""

from datetime import date
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from atlas.accounting.postings import (
    post_buy,
    post_coupon,
    post_deposit,
    post_mark,
    post_maturity,
    post_recovery_payment,
    post_sell,
    post_settlement,
    post_withdrawal,
)
from atlas.accounting.reconciliation import verify_account_identities
from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import AssetClass, ComplianceState
from atlas.core.money import half_even_div, half_even_mul_div
from atlas.domain.account import AccountState, Position, Receivable
from atlas.domain.apply import apply_posting


def _base_state(initial_cash: int) -> AccountState:
    prof = ClientProfile(
        client_id="C001",
        profile_version=1,
        archetype="INCOME_GENERATION",
        effective_from_session=0,
        valid_until_session=None,
        risk_tier=3,
        horizon_months=60,
        initial_cash_paise=initial_cash,
        initial_holdings=(),
        permitted_asset_classes=(AssetClass.CORP_BOND,),
        excluded_issuers=(),
        excluded_sectors=(),
        min_rating_ord=6,
        max_tenor_months=84,
        max_issuer_bps=2500,
        max_sector_bps=4000,
        max_instrument_bps=2500,
        max_growth_bps=0,
        max_lowrated_bps=500,
        max_illiquid_bps=1000,
        min_liquid_bps=1000,
        max_duration_milli=5000,
        liquidity_coverage_sessions=21,
        scheduled_withdrawals=(),
        monthly_income_target_paise=0,
        cvar_limit_bps=400,
        cost_budget_bps_per_year=75,
        cure_window_sessions=10,
        exit_deadline_sessions=20,
        notes="",
    )
    _ = (ComplianceState.COMPLIANT, date(2025, 4, 1), Decimal("0.08"))
    return AccountState.from_profile(prof)


@given(
    ops=st.lists(
        st.one_of(
            st.tuples(st.just("deposit"), st.integers(min_value=1, max_value=10_000_000)),
            st.tuples(st.just("withdraw"), st.integers(min_value=1, max_value=5_000_000)),
            st.tuples(
                st.just("buy"),
                st.integers(min_value=1, max_value=100),
                st.integers(min_value=50_000, max_value=150_000),
                st.integers(min_value=0, max_value=500),
            ),
            st.tuples(
                st.just("sell"),
                st.integers(min_value=1, max_value=50),
                st.integers(min_value=50_000, max_value=150_000),
                st.integers(min_value=0, max_value=50),
                st.integers(min_value=0, max_value=200),
            ),
            st.tuples(st.just("settle")),
            st.tuples(st.just("coupon"), st.integers(min_value=1, max_value=5_000)),
            st.tuples(st.just("mark"), st.integers(min_value=-10_000, max_value=10_000)),
            st.tuples(
                st.just("mature_or_recover"),
                st.booleans(),
                st.integers(min_value=10_000, max_value=200_000),
            ),
        ),
        min_size=1,
        max_size=40,
    )
)
@settings(max_examples=200, derandomize=True, deadline=None)
def test_random_event_sequences_preserve_all_identities_i1_to_i7(
    ops: list[tuple[object, ...]],
) -> None:
    """Every sequence of valid accounting events keeps I1-I7 satisfied at all steps."""
    st = _base_state(50_000_000)
    verify_account_identities(st)
    rcv_idx = 1

    for op in ops:
        kind = str(op[0])
        if kind == "deposit":
            amt = int(str(op[1]))
            st.cash_paise += amt
            apply_posting(st.journal, post_deposit(st.account_id, amt))
        elif kind == "withdraw":
            req = int(str(op[1]))
            amt = min(st.cash_paise, req)
            if amt > 0:
                st.cash_paise -= amt
                apply_posting(st.journal, post_withdrawal(st.account_id, amt))
        elif kind == "buy":
            qty, unit_px, fee = int(str(op[1])), int(str(op[2])), int(str(op[3]))
            gross = qty * unit_px
            if gross + fee <= st.cash_paise:
                st.cash_paise -= gross + fee
                pos = st.positions.get("INS001")
                if pos is None:
                    st.positions["INS001"] = Position("INS001", qty, gross, 0)
                else:
                    pos.quantity += qty
                    pos.carrying_value_paise += gross
                apply_posting(st.journal, post_buy(st.account_id, gross_paise=gross, fee_paise=fee))
        elif kind == "sell":
            qty, unit_px, fee, pen_bps = (
                int(str(op[1])),
                int(str(op[2])),
                int(str(op[3])),
                int(str(op[4])),
            )
            pos = st.positions.get("INS001")
            if pos is not None and 0 < qty <= pos.quantity:
                gross = qty * unit_px
                after_pen = half_even_mul_div(gross, 10_000 - pen_bps, 10_000)
                pen = gross - after_pen
                fee_use = min(fee, after_pen)
                net = after_pen - fee_use
                if qty == pos.quantity:
                    carrying_sold = pos.carrying_value_paise
                    st.positions.pop("INS001")
                else:
                    carrying_sold = half_even_div(pos.carrying_value_paise * qty, pos.quantity)
                    pos.quantity -= qty
                    pos.carrying_value_paise -= carrying_sold
                st.receivables.append(Receivable(f"R-{rcv_idx}", "SALE_PROCEEDS", net, 1, "INS001"))
                rcv_idx += 1
                apply_posting(
                    st.journal,
                    post_sell(
                        st.account_id,
                        gross_paise=gross,
                        fee_paise=fee_use,
                        penalty_paise=pen,
                        net_paise=net,
                        carrying_sold_paise=carrying_sold,
                    ),
                )
        elif kind == "settle":
            if st.receivables:
                r = st.receivables.pop(0)
                st.cash_paise += r.amount_paise
                apply_posting(st.journal, post_settlement(st.account_id, r.amount_paise))
        elif kind == "coupon":
            amt_per = int(str(op[1]))
            pos = st.positions.get("INS001")
            if pos is not None:
                amt = min(amt_per * pos.quantity, pos.carrying_value_paise)
                if amt > 0:
                    st.cash_paise += amt
                    pos.carrying_value_paise -= amt
                    apply_posting(st.journal, post_coupon(st.account_id, amt))
        elif kind == "mark":
            delta = int(str(op[1]))
            pos = st.positions.get("INS001")
            if pos is not None and pos.carrying_value_paise + delta >= 0:
                pos.carrying_value_paise += delta
                posting = post_mark(st.account_id, delta)
                if posting is not None:
                    apply_posting(st.journal, posting)
        elif kind == "mature_or_recover":
            is_mat = bool(op[1])
            pay_unit = int(str(op[2]))
            pos = st.positions.get("INS001")
            if pos is not None:
                pay_total = pos.quantity * pay_unit
                carrying = pos.carrying_value_paise
                st.positions.pop("INS001")
                st.cash_paise += pay_total
                p = (
                    post_maturity(st.account_id, amount_paise=pay_total, carrying_paise=carrying)
                    if is_mat
                    else post_recovery_payment(
                        st.account_id, amount_paise=pay_total, carrying_paise=carrying
                    )
                )
                apply_posting(st.journal, p)

        verify_account_identities(st)
