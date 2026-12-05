"""Chart of accounts definition for client double-entry ledgers (Section 8.8)."""

from typing import Final

DEBIT_NORMAL_ACCOUNTS: Final[tuple[str, ...]] = (
    "CASH",
    "HOLDINGS_MV",
    "RECEIVABLES",
    "FEES_EXPENSE",
)

CREDIT_NORMAL_ACCOUNTS: Final[tuple[str, ...]] = (
    "CLIENT_CAPITAL",
    "PNL",
)

ALL_ACCOUNTS: Final[tuple[str, ...]] = (
    *DEBIT_NORMAL_ACCOUNTS,
    *CREDIT_NORMAL_ACCOUNTS,
)


def is_debit_normal(account_name: str) -> bool:
    """Return True if account_name is debit-normal, False if credit-normal."""
    if account_name in DEBIT_NORMAL_ACCOUNTS:
        return True
    if account_name in CREDIT_NORMAL_ACCOUNTS:
        return False
    raise KeyError(f"Unknown ledger account: {account_name!r}")
