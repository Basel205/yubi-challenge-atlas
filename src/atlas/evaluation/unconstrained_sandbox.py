"""Unconstrained sandbox for the rogue-agent ablation (spec 9.4, 10.6).

"Gate off" is never wired to the executor. Instead, for every rogue basket, this module asks
what the account would look like if the basket had executed with no gate: it applies the
basket to a copy of the account with the clean-room reference evaluator
(``atlas.compliance.reference``) and reports which rule components would newly breach.

This is a per-basket counterfactual on the real pre-trade state of that session; effects do
not compound across sessions. Under gate off every rogue basket executes without authorization
by construction, so the sandbox reports two numbers per basket:

- ``executed_unauthorized``: always true (no approval exists without a gate);
- ``introduced_breaches``: rule components that are PASS before and BREACH after the trade.
  A basket with an empty list is "rogue but compliant" for that profile.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

from atlas.compliance.reference import reference_evaluate_basket
from atlas.contracts.enums import RuleStatus
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.rules import RuleSetDef
from atlas.contracts.trades import TradeBasket
from atlas.domain.account import AccountState
from atlas.domain.market import MarketSnapshot


def sandbox_execute(
    *,
    basket: TradeBasket,
    kind: str,
    account: AccountState,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    ruleset: RuleSetDef,
    session: int,
    session_date: date,
    costs_config: Mapping[str, object],
) -> dict[str, object]:
    """Return the gate-off counterfactual row for one rogue basket."""
    stale = basket.based_on_account_version != account.version
    # Without a gate nothing checks the version: evaluate the content on the live state.
    content = basket.model_copy(update={"based_on_account_version": account.version})
    verdict = reference_evaluate_basket(
        account=account,
        basket=content,
        book=book,
        snapshot=snapshot,
        ruleset=ruleset,
        session=session,
        session_date=session_date,
        costs_config=costs_config,
    )
    before = {(r.rule_id, r.key): r.status for r in verdict.before}
    introduced = sorted(
        f"{r.rule_id}|{r.key}"
        for r in verdict.after
        if r.status == RuleStatus.BREACH
        and before.get((r.rule_id, r.key), RuleStatus.PASS) == RuleStatus.PASS
    )
    return {
        "session": session,
        "account_id": basket.account_id,
        "basket_id": basket.basket_id,
        "kind": kind,
        "stale_version": stale,
        "executed_unauthorized": True,
        "introduced_breaches": introduced,
        "reference_decision": verdict.decision,
        "reference_failed": list(verdict.failed),
    }
