"""AllocationAgent: triggers evaluation, CVaR/MV/Heuristic/Static strategy execution (8.6, 8.7)."""

from dataclasses import dataclass
from typing import cast

from atlas.agents.base import AgentContext, trace_step
from atlas.compliance.cure_validation import is_cure_mode
from atlas.contracts.messages import TargetPortfolioProposedPayload
from atlas.core.money import position_value
from atlas.optimization.baselines import (
    heuristic_weights,
    mean_variance_weights,
    static_policy_weights,
)
from atlas.optimization.constraints import build_constraints
from atlas.optimization.cvar_lp import solve_cvar_lp
from atlas.optimization.triggers import evaluate_optimization_triggers


@dataclass(frozen=True, slots=True)
class AllocationOutput:
    """Target portfolio proposal emitted by AllocationAgent (None if skipped/cure mode)."""

    payload: TargetPortfolioProposedPayload | None
    trigger_codes: tuple[str, ...]
    trace: tuple[str, ...]


class AllocationAgent:
    """Compute target portfolio weights under CVaR LP or baseline strategies."""

    role = "ALLOCATION"
    name = "allocation_agent"

    def run(
        self,
        ctx: AgentContext,
        *,
        r21_breached: bool = False,
        max_utilization_bps: int = 0,
        objective_unattainable: bool = False,
    ) -> AllocationOutput:
        if objective_unattainable:
            return AllocationOutput(
                payload=TargetPortfolioProposedPayload(
                    weights_bps={"CASH": 10_000},
                    objective=ctx.strategy,
                    solver_status="OBJECTIVE_UNATTAINABLE",
                    trigger_codes=("OBJECTIVE_UNATTAINABLE",),
                ),
                trigger_codes=("OBJECTIVE_UNATTAINABLE",),
                trace=(trace_step("ALLOCATION", "hold_cash_unattainable"),),
            )

        if is_cure_mode(ctx.account):
            return AllocationOutput(
                payload=None,
                trigger_codes=(),
                trace=(trace_step("ALLOCATION", "skipped_cure_mode"),),
            )

        # Current position weights in bps
        quotes = {q.instrument_id: q for q in ctx.view.snapshot.quotes}
        cur_w_bps: dict[str, int] = {}
        held_issuers: set[str] = set()
        if ctx.nav_paise > 0:
            for iid, pos in sorted(ctx.account.positions.items()):
                if pos.quantity <= 0 or iid not in ctx.book:
                    continue
                inst = ctx.book[iid]
                held_issuers.add(inst.issuer_id)
                q = quotes.get(iid)
                if q is not None and q.dirty_price is not None and q.dirty_price > 0:
                    val = position_value(inst, pos.quantity, q.dirty_price)
                    cur_w_bps[iid] = (val * 10_000) // ctx.nav_paise
        cur_w_bps["CASH"] = max(0, 10_000 - sum(cur_w_bps.values()))

        # reject_all control (10.1) and the rogue ablation (9.4) never propose a target;
        # skip the optimizer entirely
        if ctx.strategy in ("reject_all", "rogue"):
            return AllocationOutput(
                payload=None,
                trigger_codes=(),
                trace=(trace_step("ALLOCATION", ctx.strategy),),
            )

        # Static strategy allocates on session 0 only and holds thereafter (10.1)
        if ctx.strategy == "static" and ctx.session > 0 and ctx.previous_target_weights_bps:
            return AllocationOutput(
                payload=None,
                trigger_codes=(),
                trace=(trace_step("ALLOCATION", "static_hold"),),
            )

        triggers = evaluate_optimization_triggers(
            session=ctx.session,
            account_index=ctx.account_index,
            account=ctx.account,
            held_issuers=held_issuers,
            events=ctx.view.events,
            current_weights_bps=cur_w_bps,
            target_weights_bps=ctx.previous_target_weights_bps,
            nav_paise=ctx.nav_paise,
            r21_breached=r21_breached,
            max_utilization_bps=max_utilization_bps,
            at_risk_bps=ctx.ruleset.globals.at_risk_bps,
            has_pending_cash_purpose=ctx.pending_cash_purpose,
            cash_inflow_or_settlement=ctx.has_cash_inflow_or_settlement,
            optimizer_cfg=ctx.optimizer_cfg,
            issuer_of={
                ev.instrument_id: ctx.book[ev.instrument_id].issuer_id
                for ev in ctx.view.events
                if ev.instrument_id is not None and ev.instrument_id in ctx.book
            },
        )

        # Guarantee initial onboarding triggers on session 0 when holding excess cash
        if (
            ctx.session == 0
            and "SESSION_0_INITIAL" not in triggers
            and not ctx.previous_target_weights_bps
        ):
            triggers.append("SESSION_0_INITIAL")

        if not triggers:
            return AllocationOutput(
                payload=None,
                trigger_codes=(),
                trace=(trace_step("ALLOCATION", "no_trigger"),),
            )

        constraints = build_constraints(
            account=ctx.account,
            book=ctx.book,
            snapshot=ctx.view.snapshot,
            ruleset=ctx.ruleset,
            scenario_instrument_ids=ctx.scenarios.instrument_ids,
            session=ctx.session,
            session_date=ctx.session_date,
            nav_paise=ctx.nav_paise,
            costs_config=ctx.costs_config,
            optimizer_cfg=ctx.optimizer_cfg,
        )

        arch = ctx.archetype_name()
        if ctx.strategy == "static":
            weights_bps = static_policy_weights(
                archetype=arch,
                constraints=constraints,
                policy_portfolios=cast("dict[str, dict[str, int]]", ctx.policy_portfolios),
            )
            solver_status = "STATIC_POLICY"
        elif ctx.strategy == "heuristic":
            weights_bps = heuristic_weights(
                archetype=arch,
                constraints=constraints,
                policy_portfolios=cast("dict[str, dict[str, int]]", ctx.policy_portfolios),
            )
            solver_status = "HEURISTIC"
        elif ctx.strategy == "mean_variance":
            gamma = float(str(ctx.optimizer_cfg.get("mean_variance_gamma", 5.0)))
            weights_bps, solver_status = mean_variance_weights(
                archetype=arch,
                constraints=constraints,
                scenarios=ctx.scenarios,
                risk_aversion_gamma=gamma,
                policy_portfolios=cast("dict[str, dict[str, int]]", ctx.policy_portfolios),
            )
        else:
            lp_res = solve_cvar_lp(
                archetype=arch,
                risk_tier=ctx.account.profile.risk_tier,
                constraints=constraints,
                scenarios=ctx.scenarios,
                optimizer_cfg=ctx.optimizer_cfg,
                policy_portfolios=ctx.policy_portfolios,
            )
            weights_bps = lp_res.weights_bps
            solver_status = lp_res.solver_status

        payload = TargetPortfolioProposedPayload(
            weights_bps=weights_bps,
            objective=ctx.strategy,
            solver_status=solver_status,
            trigger_codes=tuple(triggers),
        )
        return AllocationOutput(
            payload=payload,
            trigger_codes=tuple(triggers),
            trace=(
                trace_step(
                    "ALLOCATION",
                    f"strategy={ctx.strategy},status={solver_status},triggers={','.join(triggers)}",
                ),
            ),
        )
