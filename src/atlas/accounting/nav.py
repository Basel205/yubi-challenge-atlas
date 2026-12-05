"""Account NAV and aggregate ledger trial-balance helpers (Sections 8.2, 8.8)."""

from collections.abc import Iterable

from atlas.accounting.journal import credit_total, debit_total
from atlas.domain.account import AccountState


def account_nav_paise(state: AccountState) -> int:
    """Compute exact integer NAV = cash + sum(carrying) + sum(receivables)."""
    holdings = sum(p.carrying_value_paise for p in state.positions.values())
    recv = sum(r.amount_paise for r in state.receivables)
    return state.cash_paise + holdings + recv


def aggregate_trial_balance(accounts: Iterable[AccountState]) -> tuple[int, int]:
    """Sum trial balance (debits, credits) across all accounts sorted deterministically."""
    ordered = sorted(accounts, key=lambda a: a.account_id)
    debits = sum(debit_total(a.journal) for a in ordered)
    credits = sum(credit_total(a.journal) for a in ordered)
    return debits, credits
