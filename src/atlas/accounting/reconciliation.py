"""Strict accounting identity verification I1-I7 (Section 8.8)."""

from atlas.accounting.journal import credit_total, debit_total
from atlas.core.errors import InvariantViolation
from atlas.domain.account import AccountState
from atlas.domain.valuation import ValuationSnapshot


def verify_account_identities(
    state: AccountState,
    *,
    valuation: ValuationSnapshot | None = None,
) -> None:
    """Verify accounting identities I1 through I7, raising InvariantViolation on failure."""
    j = state.journal
    cid = state.account_id

    # I1: Trial balance (debit-normal sum == credit-normal sum)
    dr = debit_total(j)
    cr = credit_total(j)
    if dr != cr:
        raise InvariantViolation(f"Identity I1 failed for {cid}: debits={dr} != credits={cr}")

    # I4: cash >= 0
    if state.cash_paise < 0:
        raise InvariantViolation(f"Identity I4 failed for {cid}: cash_paise={state.cash_paise} < 0")

    # I5: every holding quantity >= 0
    for iid, pos in state.positions.items():
        if pos.quantity < 0:
            raise InvariantViolation(
                f"Identity I5 failed for {cid} instrument {iid}: quantity={pos.quantity} < 0"
            )

    # I7: every receivable amount >= 0
    for rcv in state.receivables:
        if rcv.amount_paise < 0:
            raise InvariantViolation(
                f"Identity I7 failed for {cid} receivable {rcv.receivable_id}: "
                f"amount={rcv.amount_paise} < 0"
            )

    # I6: sum(position carrying) == HOLDINGS_MV
    sum_carrying = sum(p.carrying_value_paise for p in state.positions.values())
    j_holdings = j.get("HOLDINGS_MV", 0)
    if sum_carrying != j_holdings:
        raise InvariantViolation(
            f"Identity I6 failed for {cid}: sum_carrying={sum_carrying} != HOLDINGS_MV={j_holdings}"
        )

    # I2: CASH + HOLDINGS_MV + RECEIVABLES from journal == cash + sum(V_i) + RECV from state
    j_cash = j.get("CASH", 0)
    j_recv = j.get("RECEIVABLES", 0)
    sum_recv = sum(r.amount_paise for r in state.receivables)
    v_sum = valuation.holdings_value_paise if valuation is not None else sum_carrying
    if j_cash != state.cash_paise:
        raise InvariantViolation(
            f"Identity I2 failed for {cid}: journal CASH={j_cash} != state cash={state.cash_paise}"
        )
    if j_recv != sum_recv:
        raise InvariantViolation(
            f"Identity I2 failed for {cid}: journal RECEIVABLES={j_recv} != sum_recv={sum_recv}"
        )
    assets_j = j_cash + j_holdings + j_recv
    assets_s = state.cash_paise + v_sum + sum_recv
    if assets_j != assets_s:
        raise InvariantViolation(
            f"Identity I2 failed for {cid}: journal assets={assets_j} != state NAV={assets_s}"
        )

    # I3: NAV == CLIENT_CAPITAL + PNL - FEES_EXPENSE
    rhs_i3 = j.get("CLIENT_CAPITAL", 0) + j.get("PNL", 0) - j.get("FEES_EXPENSE", 0)
    if assets_s != rhs_i3:
        raise InvariantViolation(
            f"Identity I3 failed for {cid}: NAV={assets_s} != equity-fees={rhs_i3}"
        )
