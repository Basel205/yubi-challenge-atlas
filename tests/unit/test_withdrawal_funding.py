"""Funding of scheduled withdrawals (ADR-0011): the cash need and the sale fraction."""

import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from atlas.agents.withdrawal_funding import (
    FUNDED_STRATEGIES,
    FundingNeed,
    funding_need,
    lead_sessions,
    net_sale_fraction,
    settlement_lags,
)
from atlas.contracts.clients import ScheduledWithdrawal
from atlas.domain.account import AccountState, Receivable
from atlas.orchestration.config import load_run_config
from atlas.orchestration.runner import run_simulation


def _account(
    cash: int,
    withdrawals: list[tuple[int, int, int]],
    receivables: tuple[tuple[int, int], ...] = (),
) -> AccountState:
    """Stub with the three fields ``funding_need`` reads: (session, amount, available)."""
    sched = tuple(
        ScheduledWithdrawal(session=s, amount_paise=a, available_session=av)
        for s, a, av in withdrawals
    )
    recs = [
        Receivable(
            receivable_id=f"R{i}", kind="SALE", amount_paise=a, due_session=d, instrument_id=None
        )
        for i, (a, d) in enumerate(receivables)
    ]
    stub = SimpleNamespace(
        cash_paise=cash,
        receivables=recs,
        profile=SimpleNamespace(scheduled_withdrawals=sched),
    )
    return cast(AccountState, stub)


def test_no_withdrawal_in_the_window_needs_nothing() -> None:
    acct = _account(0, [(30, 1_000, 0)])
    assert funding_need(account=acct, session=10, lead=3) == FundingNeed(0, 0, None)


def test_withdrawal_due_today_is_not_funded_again() -> None:
    # The event step of today's session has already paid it before the agents run.
    acct = _account(0, [(10, 1_000, 0)])
    assert funding_need(account=acct, session=10, lead=3) == FundingNeed(0, 0, None)


def test_unannounced_withdrawal_is_not_funded() -> None:
    acct = _account(0, [(12, 1_000, 11)])
    assert funding_need(account=acct, session=10, lead=3).reserve_paise == 0


def test_cash_covers_the_need_so_there_is_no_gap_but_a_reserve() -> None:
    acct = _account(5_000, [(12, 3_000, 0)])
    assert funding_need(account=acct, session=10, lead=3) == FundingNeed(3_000, 0, None)


def test_gap_and_deadline_when_cash_is_short() -> None:
    acct = _account(1_000, [(12, 3_000, 0), (13, 2_000, 0)])
    assert funding_need(account=acct, session=10, lead=3) == FundingNeed(5_000, 4_000, 12)


def test_receivables_due_in_time_reduce_the_need() -> None:
    acct = _account(0, [(12, 3_000, 0)], receivables=((2_500, 11), (9_999, 13)))
    assert funding_need(account=acct, session=10, lead=3) == FundingNeed(500, 500, 12)


def test_deadline_is_the_first_uncovered_withdrawal() -> None:
    # Cash pays session 11; session 13 is the first that cash and receivables do not cover.
    acct = _account(1_000, [(11, 1_000, 0), (13, 2_000, 0)], receivables=((500, 12),))
    need = funding_need(account=acct, session=10, lead=3)
    assert need == FundingNeed(2_500, 1_500, 13)


def test_net_sale_fraction_and_floor() -> None:
    assert net_sale_fraction(15, 10) == Decimal("0.9975")
    assert net_sale_fraction(9_000, 1_000) == Decimal("0.5")


def test_config_helpers_and_scope() -> None:
    assert lead_sessions({}) == 3
    assert lead_sessions({"withdrawal_funding_lead_sessions": 5}) == 5
    assert settlement_lags({"settlement_lag_sessions": {"GSEC": 1}}) == {"GSEC": 1}
    assert settlement_lags({}) == {}
    assert frozenset({"cvar", "mean_variance"}) == FUNDED_STRATEGIES


@pytest.mark.slow
def test_scheduled_withdrawals_are_paid_in_full(tmp_path: Path) -> None:
    """Before ADR-0011 the sample run left 7 withdrawals unpaid at session 84."""
    cfg = load_run_config(overrides={"num_sessions": 90, "workers": 1})
    run_simulation(cfg, output_dir=tmp_path)
    paid = 0
    for line in (tmp_path / "ledger.jsonl").read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        payload = rec["payload"]
        if rec["type"] == "EVENT_APPLIED" and payload["event"]["type"] == "CLIENT_WITHDRAWAL":
            assert not payload.get("shortfall_paise"), (rec["session"], payload["account_id"])
            paid += 1
    assert paid >= 30
