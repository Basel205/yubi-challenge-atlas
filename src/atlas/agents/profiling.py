"""Profile limits, mandate conflicts, and optional tighten-only parsing (Section 8.6)."""

from collections.abc import Mapping
from dataclasses import dataclass

from atlas.agents.base import AgentContext, trace_step
from atlas.agents.llm_adapter import NullParser, ProfileParser, merge_tighten
from atlas.compliance.ruleset import effective_rule_limit, rule_enabled
from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import AssetClass, InstrumentStatus, PriceState
from atlas.contracts.events import ProfileUpdatedPayload
from atlas.contracts.ledger_records import IncidentPayload
from atlas.contracts.messages import ConstraintSetPublishedPayload
from atlas.core.money import position_value
from atlas.optimization.objective import risk_aversion_for_tier


@dataclass(frozen=True, slots=True)
class ProfilingOutput:
    """Outputs produced by ProfilingAgent for one account."""

    payload: ConstraintSetPublishedPayload
    objective_unattainable: bool
    unattainable_reason: str | None
    updated_profile: ClientProfile | None
    profile_update_payload: ProfileUpdatedPayload | None
    incident: IncidentPayload | None
    trace: tuple[str, ...]


class ProfilingAgent:
    """Resolve effective limits and detect contradictory mandates cleanly."""

    role = "PROFILING"
    name = "profiling_agent"

    def __init__(self, parser: ProfileParser | None = None) -> None:
        self._parser: ProfileParser = parser if parser is not None else NullParser()

    def run(self, ctx: AgentContext) -> ProfilingOutput:
        prof = ctx.account.profile
        traces = [trace_step("PROFILING", f"client={prof.client_id},ver={prof.profile_version}")]

        updated_prof: ClientProfile | None = None
        prof_upd: ProfileUpdatedPayload | None = None
        inc: IncidentPayload | None = None

        if prof.notes.strip():
            parsed = self._parser.parse(prof.notes)
            if parsed is not None:
                cand_prof, upd_payload, inc = merge_tighten(
                    prof,
                    parsed,
                    source="notes_parser",
                    parser_id=self._parser.parser_id,
                    raw_notes=prof.notes,
                )
                if inc is not None:
                    traces.append(trace_step("PARSER_REJECT", inc.details))
                elif upd_payload is not None and cand_prof is not None:
                    updated_prof = cand_prof
                    prof_upd = upd_payload
                    prof = cand_prof
                    traces.append(trace_step("PARSER_TIGHTEN", f"new_ver={prof.profile_version}"))

        def _eff(rid: str) -> int | None:
            rd = rule_enabled(ctx.ruleset, rid)
            return effective_rule_limit(rd, prof, ctx.ruleset) if rd is not None else None

        eff_limits: dict[str, object] = {
            "min_rating_ord": _eff("R08"),
            "max_tenor_months": _eff("R09"),
            "max_growth_bps": _eff("R11"),
            "max_issuer_bps": _eff("R12"),
            "max_sector_bps": _eff("R13"),
            "max_instrument_bps": _eff("R14"),
            "max_lowrated_bps": _eff("R15"),
            "min_liquid_bps": _eff("R16"),
            "max_illiquid_bps": _eff("R18"),
            "max_duration_milli": _eff("R20"),
            "cvar_limit_bps": _eff("R21"),
            "cost_budget_bps_per_year": _eff("R22"),
            "risk_tier": prof.risk_tier,
            "horizon_months": prof.horizon_months,
            "risk_aversion_scaled": round(
                risk_aversion_for_tier(prof.risk_tier, ctx.optimizer_cfg) * 1000
            ),
            "permitted_asset_classes": [ac.value for ac in prof.permitted_asset_classes],
            "excluded_issuers": list(prof.excluded_issuers),
            "excluded_sectors": list(prof.excluded_sectors),
        }

        unattainable, reason = _check_objective_attainability(
            ctx=ctx,
            profile=prof,
            eff_limits=eff_limits,
        )
        if unattainable:
            traces.append(trace_step("OBJECTIVE_UNATTAINABLE", str(reason)))

        return ProfilingOutput(
            payload=ConstraintSetPublishedPayload(constraint_set=eff_limits),
            objective_unattainable=unattainable,
            unattainable_reason=reason,
            updated_profile=updated_prof,
            profile_update_payload=prof_upd,
            incident=inc,
            trace=tuple(traces),
        )


def _check_objective_attainability(
    *,
    ctx: AgentContext,
    profile: ClientProfile,
    eff_limits: Mapping[str, object],
) -> tuple[bool, str | None]:
    """Check structurally whether constraints admit any positive investment meeting client goals."""
    if not profile.permitted_asset_classes:
        return True, "No permitted_asset_classes configured"

    quotes = {q.instrument_id: q for q in ctx.view.snapshot.quotes}
    permitted = set(profile.permitted_asset_classes)
    excl_iss = set(profile.excluded_issuers)
    excl_sec = set(profile.excluded_sectors)

    raw_min_rat = eff_limits.get("min_rating_ord")
    min_rat = int(str(raw_min_rat)) if raw_min_rat is not None else None
    raw_max_ten = eff_limits.get("max_tenor_months")
    max_ten = int(str(raw_max_ten)) if raw_max_ten is not None else None
    raw_max_inst = eff_limits.get("max_instrument_bps")
    max_inst_bps = int(str(raw_max_inst)) if raw_max_inst is not None else 10_000
    raw_min_liq = eff_limits.get("min_liquid_bps")
    min_liq_bps = int(str(raw_min_liq)) if raw_min_liq is not None else 0

    best_yield = 0.0
    eligible_investable = 0
    for iid in ctx.book.ids():
        if ctx.book.is_quarantined(iid):
            continue
        inst = ctx.book[iid]
        q = quotes.get(iid)
        if (
            q is None
            or q.status != InstrumentStatus.ACTIVE
            or q.price_state != PriceState.FRESH
            or q.dirty_price is None
            or q.dirty_price <= 0
        ):
            continue
        if (
            inst.asset_class not in permitted
            or inst.issuer_id in excl_iss
            or inst.sector in excl_sec
        ):
            continue
        if inst.risk_level > profile.risk_tier:
            continue
        if inst.rating_applicable and min_rat is not None:
            r_ord = q.rating_ord if q.rating_available_session <= ctx.session else None
            if r_ord is None or r_ord > min_rat:
                continue
        if max_ten is not None and inst.maturity_date is not None:
            rem_days = (inst.maturity_date - ctx.session_date).days
            if rem_days > 0 and rem_days * 12 > max_ten * 365:
                continue
        if min_liq_bps >= 10_000 and inst.liquidity_tier > 1:
            continue
        lot_val = position_value(inst, max(1, inst.lot_size), q.dirty_price)
        min_req = max(lot_val, inst.min_ticket_paise)
        cap_budget = (ctx.nav_paise * max_inst_bps) // 10_000 if ctx.nav_paise > 0 else 0
        if min_req > cap_budget:
            continue
        eligible_investable += 1
        y = (
            float(q.yield_)
            if q.yield_ is not None
            else (float(inst.fd_rate) if inst.fd_rate is not None else 0.065)
        )
        if y > best_yield:
            best_yield = y

    target_annual = profile.monthly_income_target_paise * 12
    if target_annual > 0:
        if ctx.nav_paise <= 0:
            return True, "Positive income target with zero or negative NAV"
        if eligible_investable == 0:
            return True, "Positive income target with zero affordable eligible instruments"
        max_possible_income = float(ctx.nav_paise) * max(best_yield, 0.08)
        if float(target_annual) > max_possible_income * 1.1:
            return True, (
                f"Annual income target {target_annual} paise exceeds achievable yield income "
                f"{int(max_possible_income)} paise under current mandate"
            )

    if (
        min_liq_bps >= 10_000
        and eligible_investable == 0
        and any(ac not in (AssetClass.TBILL, AssetClass.LIQUID_FUND) for ac in permitted)
        and target_annual > 0
    ):
        return True, "Full liquidity floor prevents meeting income requirement"

    return False, None
