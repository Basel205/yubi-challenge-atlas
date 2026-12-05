"""Step 5 per-account decision execution with spawn ProcessPoolExecutor (Section 8.9, D8)."""

import multiprocessing
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from atlas.agents.allocation import AllocationAgent
from atlas.agents.base import AgentContext
from atlas.agents.cure_planner import CurePlannerAgent
from atlas.agents.llm_adapter import NullParser, ProfileParser, RecordedParser
from atlas.agents.profiling import ProfilingAgent
from atlas.agents.rebalancing import RebalancingAgent
from atlas.agents.risk import RiskAgent
from atlas.compliance.cure_validation import is_cure_mode
from atlas.compliance.engine import ComplianceEngine
from atlas.compliance.headroom import max_buy_quantity, max_sell_quantity
from atlas.contracts.clients import ClientProfile
from atlas.contracts.events import ProfileUpdatedPayload
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.ledger_records import IncidentPayload, SoftAlertPayload
from atlas.contracts.messages import (
    MessageType,
    Role,
    TargetPortfolioProposedPayload,
    TradeBasketProposedPayload,
)
from atlas.contracts.results import BasketVerdict, RuleResult, StateEvaluation
from atlas.contracts.rules import RuleSetDef
from atlas.contracts.trades import TradeBasket
from atlas.core.errors import InvariantViolation
from atlas.core.rng import StreamFactory
from atlas.domain.account import AccountState
from atlas.domain.market import AgentView
from atlas.optimization.scenarios import ScenarioMatrix


@dataclass(frozen=True, slots=True)
class AccountDecisionTask:
    """Self-contained immutable inputs for one account's Step 5 agent pipeline (8.9)."""

    session: int
    session_date: date
    account_index: int
    account: AccountState
    book: InstrumentBook
    view: AgentView
    ruleset: RuleSetDef
    pending_ruleset: RuleSetDef | None
    optimizer_cfg: Mapping[str, object]
    costs_config: Mapping[str, object]
    policy_portfolios: Mapping[str, object]
    scenarios: ScenarioMatrix
    master_seed: int
    state_eval: StateEvaluation
    nav_paise: int
    previous_target_weights_bps: Mapping[str, int]
    strategy: str
    pending_cash_purpose: bool
    has_cash_inflow_or_settlement: bool
    parser_mode: str
    llm_fixtures_dir: Path


@dataclass(frozen=True, slots=True)
class AccountDecisionResult:
    """Deterministic outputs returned by a worker for one account (merged in sorted order)."""

    account_id: str
    proposals: tuple[tuple[TradeBasket, tuple[str, ...]], ...]
    updated_target_weights_bps: dict[str, int] | None
    soft_alerts: tuple[SoftAlertPayload, ...]
    objective_unattainable: bool
    unattainable_reason: str | None
    updated_profile: ClientProfile | None
    profile_update_payload: ProfileUpdatedPayload | None
    incidents: tuple[IncidentPayload, ...]
    attempted_cure_basket_ids: tuple[str, ...]
    bus_records: tuple[tuple[Role, MessageType, object, tuple[str, ...]], ...]


def _make_parser(mode: str, fixtures_dir: Path) -> ProfileParser:
    if mode == "recorded":
        return RecordedParser(fixtures_dir=fixtures_dir)
    return NullParser()


def _evaluate_account_task(task: AccountDecisionTask) -> AccountDecisionResult:
    """Execute full Step 5 agent pipeline for a single isolated account."""
    engine = ComplianceEngine(
        book=task.book,
        costs_config=task.costs_config,
        signer=None,
        master_seed=task.master_seed,
    )

    def _dry_run(acct: AccountState, basket: TradeBasket) -> BasketVerdict:
        verdict, _ = engine.evaluate_basket(
            account=acct,
            basket=basket,
            snapshot=task.view.snapshot,
            ruleset=task.ruleset,
            session=task.session,
            session_date=task.session_date,
            pending_ruleset=task.pending_ruleset,
            mint_approval=False,
        )
        return verdict

    def _max_buy(acct: AccountState, instrument_id: str) -> int:
        return max_buy_quantity(
            engine=engine,
            account=acct,
            instrument_id=instrument_id,
            book=task.book,
            snapshot=task.view.snapshot,
            ruleset=task.ruleset,
            session=task.session,
            session_date=task.session_date,
            pending_ruleset=task.pending_ruleset,
        )

    def _max_sell(acct: AccountState, instrument_id: str) -> int:
        return max_sell_quantity(
            account=acct,
            instrument_id=instrument_id,
            book=task.book,
            snapshot=task.view.snapshot,
        )

    sf = StreamFactory(task.master_seed)
    ctx = AgentContext(
        session=task.session,
        session_date=task.session_date,
        account_index=task.account_index,
        account=task.account,
        book=task.book,
        view=task.view,
        ruleset=task.ruleset,
        pending_ruleset=task.pending_ruleset,
        optimizer_cfg=task.optimizer_cfg,
        costs_config=task.costs_config,
        policy_portfolios=task.policy_portfolios,
        scenarios=task.scenarios,
        stream_factory=sf,
        state_eval=task.state_eval,
        nav_paise=task.nav_paise,
        previous_target_weights_bps=task.previous_target_weights_bps,
        strategy=task.strategy,
        dry_run_fn=_dry_run,
        max_buy_qty_fn=_max_buy,
        max_sell_qty_fn=_max_sell,
        pending_cash_purpose=task.pending_cash_purpose,
        has_cash_inflow_or_settlement=task.has_cash_inflow_or_settlement,
    )

    parser = _make_parser(task.parser_mode, task.llm_fixtures_dir)
    prof_out = ProfilingAgent(parser=parser).run(ctx)
    risk_out = RiskAgent().run(ctx)

    bus_records: list[tuple[Role, MessageType, object, tuple[str, ...]]] = [
        (Role.PROFILING, MessageType.CONSTRAINT_SET_PUBLISHED, prof_out.payload, prof_out.trace),
        (Role.RISK, MessageType.RISK_ASSESSMENT_PUBLISHED, risk_out.payload, risk_out.trace),
    ]

    soft_alerts: list[SoftAlertPayload] = []
    for sr in risk_out.payload.soft_results:
        assert isinstance(sr, RuleResult)
        if sr.status.value == "BREACH" and sr.measure is not None and sr.limit is not None:
            soft_alerts.append(
                SoftAlertPayload(
                    account_id=task.account.account_id,
                    rule_id=sr.rule_id,
                    measure=sr.measure,
                    limit=sr.limit,
                    unit=sr.unit,
                )
            )

    incidents: list[IncidentPayload] = []
    if prof_out.incident is not None:
        incidents.append(prof_out.incident)

    proposals: list[tuple[TradeBasket, tuple[str, ...]]] = []
    updated_targets: dict[str, int] | None = None
    attempted_cure_ids: tuple[str, ...] = ()

    if is_cure_mode(task.account):
        cure_out = CurePlannerAgent().run(ctx)
        attempted_cure_ids = cure_out.attempted_basket_ids
        if cure_out.payload is not None:
            assert isinstance(cure_out.payload, TradeBasketProposedPayload)
            proposals.append((cure_out.payload.basket, cure_out.trace))
            bus_records.append(
                (
                    Role.CURE_PLANNER,
                    MessageType.TRADE_BASKET_PROPOSED,
                    cure_out.payload,
                    cure_out.trace,
                )
            )
    else:
        alloc_out = AllocationAgent().run(
            ctx,
            r21_breached=risk_out.r21_breached,
            max_utilization_bps=risk_out.max_utilization_bps,
            objective_unattainable=prof_out.objective_unattainable,
        )
        if alloc_out.payload is not None:
            assert isinstance(alloc_out.payload, TargetPortfolioProposedPayload)
            updated_targets = dict(alloc_out.payload.weights_bps)
            bus_records.append(
                (
                    Role.ALLOCATION,
                    MessageType.TARGET_PORTFOLIO_PROPOSED,
                    alloc_out.payload,
                    alloc_out.trace,
                )
            )
            eff_targets: dict[str, int] | None = updated_targets
        else:
            eff_targets = (
                dict(task.previous_target_weights_bps) if task.previous_target_weights_bps else None
            )

        rebal_out = RebalancingAgent().run(
            ctx,
            target_weights_bps=eff_targets,
            trigger_codes=alloc_out.trigger_codes,
            objective_unattainable=prof_out.objective_unattainable,
        )
        if rebal_out.payload is not None:
            assert isinstance(rebal_out.payload, TradeBasketProposedPayload)
            proposals.append((rebal_out.payload.basket, rebal_out.trace))
            bus_records.append(
                (
                    Role.REBALANCING,
                    MessageType.TRADE_BASKET_PROPOSED,
                    rebal_out.payload,
                    rebal_out.trace,
                )
            )

    return AccountDecisionResult(
        account_id=task.account.account_id,
        proposals=tuple(proposals),
        updated_target_weights_bps=updated_targets,
        soft_alerts=tuple(soft_alerts),
        objective_unattainable=prof_out.objective_unattainable,
        unattainable_reason=prof_out.unattainable_reason,
        updated_profile=prof_out.updated_profile,
        profile_update_payload=prof_out.profile_update_payload,
        incidents=tuple(incidents),
        attempted_cure_basket_ids=attempted_cure_ids,
        bus_records=tuple(bus_records),
    )


def _failed_account_result(task: AccountDecisionTask, exc: Exception) -> AccountDecisionResult:
    """Fail-closed result for one account whose Step 5 pipeline raised (P6, Section 8.1).

    The account proposes nothing this session; an INCIDENT records the error and the
    run continues with the other accounts.
    """
    details = f"Step 5 decision pipeline failed: {type(exc).__name__}: {exc}"[:500]
    return AccountDecisionResult(
        account_id=task.account.account_id,
        proposals=(),
        updated_target_weights_bps=None,
        soft_alerts=(),
        objective_unattainable=False,
        unattainable_reason=None,
        updated_profile=None,
        profile_update_payload=None,
        incidents=(
            IncidentPayload(
                kind="DECISION_PIPELINE_ERROR",
                account_id=task.account.account_id,
                details=details,
            ),
        ),
        attempted_cure_basket_ids=(),
        bus_records=(),
    )


def _evaluate_account_task_fail_closed(task: AccountDecisionTask) -> AccountDecisionResult:
    try:
        return _evaluate_account_task(task)
    except InvariantViolation:
        raise
    except Exception as exc:  # P6: reject the account, record INCIDENT, continue
        return _failed_account_result(task, exc)


def _evaluate_chunk(tasks: list[AccountDecisionTask]) -> list[AccountDecisionResult]:
    return [_evaluate_account_task_fail_closed(t) for t in tasks]


class DecisionPool:
    """Run-scoped spawn process pool reused by every session's Step 5 (Section 8.9, D8).

    Spawning workers re-imports numpy, scipy and pydantic, which costs seconds per
    worker; creating the pool once per run instead of once per session removes that cost.
    Determinism is unaffected: results are merged and sorted by account id before use.
    """

    def __init__(self, workers: int) -> None:
        self.workers = workers
        self._pool: ProcessPoolExecutor | None = None

    def executor(self) -> ProcessPoolExecutor:
        """Return the shared executor, creating it on first use."""
        if self._pool is None:
            mp_ctx = multiprocessing.get_context("spawn")
            self._pool = ProcessPoolExecutor(max_workers=self.workers, mp_context=mp_ctx)
        return self._pool

    def close(self) -> None:
        """Shut the worker processes down (idempotent)."""
        if self._pool is not None:
            self._pool.shutdown(wait=True)
            self._pool = None

    def __enter__(self) -> "DecisionPool":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def run_step5_decisions(
    *,
    tasks: Sequence[AccountDecisionTask],
    workers: int,
    pool: DecisionPool | None = None,
) -> list[AccountDecisionResult]:
    """Execute Step 5 per-account decisions in contiguous sorted chunks using spawn pool."""
    sorted_tasks = sorted(tasks, key=lambda t: t.account.account_id)
    if not sorted_tasks:
        return []
    if workers <= 1 or len(sorted_tasks) == 1:
        return _evaluate_chunk(sorted_tasks)

    n_workers = min(workers, len(sorted_tasks))
    chunks: list[list[AccountDecisionTask]] = [[] for _ in range(n_workers)]
    chunk_size = (len(sorted_tasks) + n_workers - 1) // n_workers
    for idx, t in enumerate(sorted_tasks):
        chunks[min(n_workers - 1, idx // chunk_size)].append(t)
    non_empty = [c for c in chunks if c]

    results: list[AccountDecisionResult] = []
    if pool is not None:
        for chunk_res in pool.executor().map(_evaluate_chunk, non_empty):
            results.extend(chunk_res)
    else:
        with DecisionPool(n_workers) as own_pool:
            for chunk_res in own_pool.executor().map(_evaluate_chunk, non_empty):
                results.extend(chunk_res)

    results.sort(key=lambda r: r.account_id)
    return results
