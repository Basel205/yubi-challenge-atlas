"""Funding of scheduled client withdrawals (ADR-0011).

A ``CLIENT_WITHDRAWAL`` is paid in the event step from settled cash only (``min(cash,
request)``); the rest is a shortfall. Settlement runs before the event step, so sale proceeds
due on or before the withdrawal session are in cash in time. The optimizer's liquidity floor
(R16 and the coverage obligation) counts liquid *securities*, which cannot pay a withdrawal on
the day.

For the ATLAS strategies, every session the rebalancing agent therefore

1. computes ``need``: the largest cumulative amount of announced withdrawals due within the
   next ``lead`` sessions that receivables already due by then do not cover;
2. never spends that amount on buys; and
3. when settled cash is below ``need``, sells holdings whose settlement lag delivers the
   proceeds before the first uncovered withdrawal, fastest-settling and most liquid first.

Only withdrawals announced in the profile (``available_session <= session``) are funded:
an unannounced redemption (the ``redemption_pressure`` scenario) cannot be anticipated.
The ``static_policy`` and ``reject_all`` baselines are unchanged.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from atlas.domain.account import AccountState

FUNDED_STRATEGIES = frozenset({"cvar", "mean_variance"})
"""Strategies whose rebalancing funds scheduled withdrawals (the ATLAS optimizers)."""

DEFAULT_LEAD_SESSIONS = 3
"""Look-ahead in sessions: one more than the longest settlement lag (2, corporate bonds)."""

DEFAULT_SETTLEMENT_LAG = 2


@dataclass(frozen=True, slots=True)
class FundingNeed:
    """Cash that buys must not spend, and the shortfall that sales must raise."""

    reserve_paise: int
    gap_paise: int
    deadline_session: int | None
    """First withdrawal session the current cash and receivables do not cover."""


def lead_sessions(optimizer_cfg: Mapping[str, object]) -> int:
    return int(str(optimizer_cfg.get("withdrawal_funding_lead_sessions", DEFAULT_LEAD_SESSIONS)))


def settlement_lags(costs_config: Mapping[str, object]) -> dict[str, int]:
    raw = costs_config.get("settlement_lag_sessions")
    if not isinstance(raw, Mapping):
        return {}
    return {str(k): int(str(v)) for k, v in raw.items()}


def funding_need(*, account: AccountState, session: int, lead: int) -> FundingNeed:
    """Cash needed for announced withdrawals due in ``(session, session + lead]``.

    For each due session ``d``, cash at ``d`` is today's cash minus today's buys plus the
    receivables due by ``d``. The binding ``d`` maximises ``due(<= d) - receivables(<= d)``.
    """
    due: dict[int, int] = {}
    for w in account.profile.scheduled_withdrawals:
        if w.available_session <= session < w.session <= session + lead:
            due[w.session] = due.get(w.session, 0) + w.amount_paise
    if not due:
        return FundingNeed(0, 0, None)
    need = 0
    deadline: int | None = None
    cum = 0
    for d in sorted(due):
        cum += due[d]
        incoming = sum(r.amount_paise for r in account.receivables if r.due_session <= d)
        uncovered = cum - incoming
        if uncovered > need:
            need = uncovered
        if deadline is None and uncovered > account.cash_paise:
            deadline = d
    gap = max(0, need - account.cash_paise)
    return FundingNeed(
        reserve_paise=need, gap_paise=gap, deadline_session=deadline if gap else None
    )


def net_sale_fraction(half_spread_bps: int, fee_bps: int) -> Decimal:
    """Share of a position's dirty value a sale delivers after the spread and the fee."""
    return (Decimal(10_000 - half_spread_bps - fee_bps) / Decimal(10_000)).max(Decimal("0.5"))
