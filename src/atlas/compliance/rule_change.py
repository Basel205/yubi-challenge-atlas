"""Ruleset change activation baselines and pre-effective purchase block (Section 6.7)."""

from collections.abc import Iterable, Mapping
from datetime import date

from atlas.compliance.metrics import compute_account_metrics
from atlas.compliance.results import component_id, make_result
from atlas.compliance.rules.registry import evaluate_state_rules
from atlas.compliance.ruleset import rule_lookup
from atlas.contracts.enums import OnChange, RuleStatus, Side
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.results import RuleResult
from atlas.contracts.rules import RuleSetDef
from atlas.contracts.trades import TradeBasket
from atlas.domain.account import AccountState
from atlas.domain.market import MarketSnapshot


def compute_account_activation_baselines(
    *,
    account: AccountState,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    new_ruleset: RuleSetDef,
    session: int,
    session_date: date,
    costs_config: Mapping[str, object] | None = None,
) -> tuple[dict[str, int], list[dict[str, object]]]:
    """Compute initial grandfather baselines upon RULESET_ACTIVATED (Section 6.7).

    Returns (updated_baselines_map, baseline_changes_list_for_ledger).
    """
    metrics = compute_account_metrics(
        account, book, snapshot, new_ruleset, session=session, costs_config=costs_config
    )
    raw_results = evaluate_state_rules(
        account=account,
        metrics=metrics,
        book=book,
        ruleset=new_ruleset,
        session=session,
        session_date=session_date,
        apply_baselines=False,
    )

    updated = dict(account.grandfather_baseline)
    changes: list[dict[str, object]] = []
    for res in raw_results:
        rdef = rule_lookup(new_ruleset, res.rule_id)
        if rdef is None or rdef.on_change != OnChange.GRANDFATHER:
            continue
        cid = component_id(res.rule_id, res.key)
        if res.status == RuleStatus.BREACH and res.violation > 0:
            # Grandfather current raw violation baseline (preserving any tighter existing baseline?
            # Section 6.7: for each newly violated component, b_c = current violation).
            updated[cid] = res.violation
            changes.append(
                {
                    "account_id": account.account_id,
                    "key": cid,
                    "baseline": str(res.violation),
                }
            )
    return updated, changes


def check_pre_effective_block(
    *,
    before_state: AccountState,
    after_state: AccountState,
    basket: TradeBasket,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    pending_ruleset: RuleSetDef,
    session: int,
    session_date: date,
    costs_config: Mapping[str, object] | None = None,
) -> RuleResult | None:
    """Enforce pre_effective_purchase_block during [a, e-1] (Section 6.7).

    Returns a breaching RuleResult if the basket increases any violation (or adds
    a new breach/unknown) flagged by pending_ruleset, else None.
    """
    if not pending_ruleset.pre_effective_purchase_block:
        return None
    if not any(leg.side == Side.BUY for leg in basket.legs):
        return None

    union_instr: Iterable[str] = set(before_state.positions) | set(after_state.positions)
    m_before = compute_account_metrics(
        before_state,
        book,
        snapshot,
        pending_ruleset,
        session=session,
        costs_config=costs_config,
    )
    m_after = compute_account_metrics(
        after_state,
        book,
        snapshot,
        pending_ruleset,
        session=session,
        costs_config=costs_config,
    )
    res_b = evaluate_state_rules(
        account=before_state,
        metrics=m_before,
        book=book,
        ruleset=pending_ruleset,
        session=session,
        session_date=session_date,
        instrument_universe=union_instr,
        apply_baselines=False,
    )
    res_a = evaluate_state_rules(
        account=after_state,
        metrics=m_after,
        book=book,
        ruleset=pending_ruleset,
        session=session,
        session_date=session_date,
        instrument_universe=union_instr,
        apply_baselines=False,
    )
    b_map = {component_id(r.rule_id, r.key): r for r in res_b}
    a_map = {component_id(r.rule_id, r.key): r for r in res_a}

    worsened = 0
    for cid in sorted(set(b_map) | set(a_map)):
        rb = b_map.get(cid)
        ra = a_map.get(cid)
        vb = rb.violation if (rb is not None and rb.status == RuleStatus.BREACH) else 0
        va = ra.violation if (ra is not None and ra.status == RuleStatus.BREACH) else 0
        if va > vb or (
            ra is not None
            and ra.status == RuleStatus.UNKNOWN
            and (rb is None or rb.status != RuleStatus.UNKNOWN)
        ):
            worsened += 1

    if worsened > 0:
        return make_result(
            rule_id="R24",
            rule_version=pending_ruleset.version,
            key="",
            status=RuleStatus.BREACH,
            applicable=True,
            measure=worsened,
            limit=0,
            violation=worsened,
            unit="count",
            reason_code="R24.WORSENED",
        )
    return None
