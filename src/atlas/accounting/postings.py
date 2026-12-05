"""Balanced double-entry Posting builders for all ATLAS accounting events (Section 8.8)."""

from atlas.contracts.ledger_records import Posting, PostingEntry


def post_deposit(account_id: str, amount_paise: int) -> Posting:
    """Deposit: DR CASH, CR CLIENT_CAPITAL."""
    return Posting(
        account_id=account_id,
        entries=(
            PostingEntry(name="CASH", side="DR", amount_paise=amount_paise),
            PostingEntry(name="CLIENT_CAPITAL", side="CR", amount_paise=amount_paise),
        ),
    )


def post_withdrawal(account_id: str, amount_paise: int) -> Posting:
    """Withdrawal: DR CLIENT_CAPITAL, CR CASH."""
    return Posting(
        account_id=account_id,
        entries=(
            PostingEntry(name="CLIENT_CAPITAL", side="DR", amount_paise=amount_paise),
            PostingEntry(name="CASH", side="CR", amount_paise=amount_paise),
        ),
    )


def post_buy(account_id: str, *, gross_paise: int, fee_paise: int) -> Posting:
    """Buy: DR HOLDINGS_MV (gross), DR FEES_EXPENSE (fee), CR CASH (gross + fee)."""
    entries: list[PostingEntry] = [
        PostingEntry(name="HOLDINGS_MV", side="DR", amount_paise=gross_paise),
    ]
    if fee_paise > 0:
        entries.append(PostingEntry(name="FEES_EXPENSE", side="DR", amount_paise=fee_paise))
    entries.append(PostingEntry(name="CASH", side="CR", amount_paise=gross_paise + fee_paise))
    return Posting(account_id=account_id, entries=tuple(entries))


def post_sell(
    account_id: str,
    *,
    gross_paise: int,
    fee_paise: int,
    penalty_paise: int,
    net_paise: int,
    carrying_sold_paise: int,
) -> Posting:
    """Sell: DR RECEIVABLES/FEES, CR HOLDINGS_MV (carrying), CR/DR PNL."""
    entries: list[PostingEntry] = []
    if net_paise > 0:
        entries.append(PostingEntry(name="RECEIVABLES", side="DR", amount_paise=net_paise))
    cost = fee_paise + penalty_paise
    if cost > 0:
        entries.append(PostingEntry(name="FEES_EXPENSE", side="DR", amount_paise=cost))
    if carrying_sold_paise > 0:
        entries.append(
            PostingEntry(name="HOLDINGS_MV", side="CR", amount_paise=carrying_sold_paise)
        )
    pnl = gross_paise - carrying_sold_paise
    if pnl > 0:
        entries.append(PostingEntry(name="PNL", side="CR", amount_paise=pnl))
    elif pnl < 0:
        entries.append(PostingEntry(name="PNL", side="DR", amount_paise=-pnl))
    if not entries:
        entries.append(PostingEntry(name="CASH", side="DR", amount_paise=0))
    return Posting(account_id=account_id, entries=tuple(entries))


def post_settlement(account_id: str, amount_paise: int) -> Posting:
    """Settlement: DR CASH, CR RECEIVABLES."""
    return Posting(
        account_id=account_id,
        entries=(
            PostingEntry(name="CASH", side="DR", amount_paise=amount_paise),
            PostingEntry(name="RECEIVABLES", side="CR", amount_paise=amount_paise),
        ),
    )


def post_coupon(account_id: str, amount_paise: int) -> Posting:
    """Coupon: DR CASH, CR HOLDINGS_MV (coupon shifts value out of dirty price into cash)."""
    return Posting(
        account_id=account_id,
        entries=(
            PostingEntry(name="CASH", side="DR", amount_paise=amount_paise),
            PostingEntry(name="HOLDINGS_MV", side="CR", amount_paise=amount_paise),
        ),
    )


def post_maturity(account_id: str, *, amount_paise: int, carrying_paise: int) -> Posting:
    """Maturity: DR CASH (principal + final cpn), CR HOLDINGS_MV (carrying), CR/DR PNL."""
    entries: list[PostingEntry] = [
        PostingEntry(name="CASH", side="DR", amount_paise=amount_paise),
    ]
    if carrying_paise > 0:
        entries.append(PostingEntry(name="HOLDINGS_MV", side="CR", amount_paise=carrying_paise))
    pnl = amount_paise - carrying_paise
    if pnl > 0:
        entries.append(PostingEntry(name="PNL", side="CR", amount_paise=pnl))
    elif pnl < 0:
        entries.append(PostingEntry(name="PNL", side="DR", amount_paise=-pnl))
    return Posting(account_id=account_id, entries=tuple(entries))


def post_default_write_down(account_id: str, loss_paise: int) -> Posting | None:
    """Default write-down: DR PNL (loss), CR HOLDINGS_MV (to recovery mark)."""
    if loss_paise <= 0:
        return None
    return Posting(
        account_id=account_id,
        entries=(
            PostingEntry(name="PNL", side="DR", amount_paise=loss_paise),
            PostingEntry(name="HOLDINGS_MV", side="CR", amount_paise=loss_paise),
        ),
    )


def post_recovery_payment(account_id: str, *, amount_paise: int, carrying_paise: int) -> Posting:
    """Recovery payment: DR CASH, CR HOLDINGS_MV (carrying), CR/DR PNL if residual differs."""
    entries: list[PostingEntry] = [
        PostingEntry(name="CASH", side="DR", amount_paise=amount_paise),
    ]
    if carrying_paise > 0:
        entries.append(PostingEntry(name="HOLDINGS_MV", side="CR", amount_paise=carrying_paise))
    pnl = amount_paise - carrying_paise
    if pnl > 0:
        entries.append(PostingEntry(name="PNL", side="CR", amount_paise=pnl))
    elif pnl < 0:
        entries.append(PostingEntry(name="PNL", side="DR", amount_paise=-pnl))
    return Posting(account_id=account_id, entries=tuple(entries))


def post_mark(account_id: str, delta_paise: int) -> Posting | None:
    """Mark-to-market: DR HOLDINGS_MV / CR PNL for gain, reverse for loss."""
    if delta_paise == 0:
        return None
    if delta_paise > 0:
        return Posting(
            account_id=account_id,
            entries=(
                PostingEntry(name="HOLDINGS_MV", side="DR", amount_paise=delta_paise),
                PostingEntry(name="PNL", side="CR", amount_paise=delta_paise),
            ),
        )
    loss = -delta_paise
    return Posting(
        account_id=account_id,
        entries=(
            PostingEntry(name="PNL", side="DR", amount_paise=loss),
            PostingEntry(name="HOLDINGS_MV", side="CR", amount_paise=loss),
        ),
    )
