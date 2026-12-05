"""Account journal trial-balance helpers (Section 8.8)."""

from collections.abc import Mapping

from atlas.accounting.chart_of_accounts import CREDIT_NORMAL_ACCOUNTS, DEBIT_NORMAL_ACCOUNTS


def debit_total(journal: Mapping[str, int]) -> int:
    """Sum all debit-normal balances (CASH, HOLDINGS_MV, RECEIVABLES, FEES_EXPENSE)."""
    return sum(journal.get(name, 0) for name in DEBIT_NORMAL_ACCOUNTS)


def credit_total(journal: Mapping[str, int]) -> int:
    """Sum all credit-normal balances (CLIENT_CAPITAL, PNL)."""
    return sum(journal.get(name, 0) for name in CREDIT_NORMAL_ACCOUNTS)


def trial_balance_pair(journal: Mapping[str, int]) -> tuple[int, int]:
    """Return (debits, credits) in normal-balance convention."""
    return debit_total(journal), credit_total(journal)
