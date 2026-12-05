"""Deterministic seeded client generator (Sections 7.7 and 7.10)."""

from collections.abc import Sequence
from pathlib import Path

from atlas.clients.archetypes import (
    ARCHETYPES,
    BARBELL_OOS_ARCHETYPE,
    CVAR_LIMIT_BY_TIER,
    ArchetypeSpec,
)
from atlas.clients.edge_cases import build_edge_clients
from atlas.contracts.clients import ClientProfile, ScheduledWithdrawal
from atlas.contracts.enums import AssetClass
from atlas.contracts.events import Event
from atlas.contracts.instruments import Instrument, InstrumentBook
from atlas.core.ids import account_id
from atlas.core.money import PAISE_PER_RUPEE
from atlas.core.rng import StreamFactory

PAISE_PER_LAKH = 100_000 * PAISE_PER_RUPEE  # 10^7 paise


def _eligible_legacy_holding(
    book: InstrumentBook,
    spec: ArchetypeSpec,
    initial_capital_paise: int,
    idx: int,
) -> tuple[tuple[tuple[str, int], ...], int]:
    """Select one compliant legacy position (~20% of capital) using attributes only."""
    eligible: list[Instrument] = []
    for inst_id in book.ids():
        inst = book[inst_id]
        if inst.asset_class not in spec.permitted_asset_classes:
            continue
        if inst.risk_level > spec.risk_tier_min:
            continue
        if inst.is_growth and spec.max_growth_bps == 0:
            continue
        if inst.liquidity_tier == 4 and spec.max_illiquid_bps == 0:
            continue
        if (
            inst.rating_applicable
            and inst.initial_rating_ord is not None
            and inst.initial_rating_ord > spec.min_rating_ord
        ):
            continue
        if inst.asset_class in (AssetClass.GSEC, AssetClass.LIQUID_FUND, AssetClass.DEBT_FUND):
            eligible.append(inst)
    if not eligible:
        return (), initial_capital_paise

    chosen = eligible[idx % len(eligible)]
    target_val = (initial_capital_paise * 15) // 100
    unit_val = chosen.face_value_paise if chosen.face_value_paise > 0 else 1_000_000
    qty = max(chosen.lot_size, ((target_val // unit_val) // chosen.lot_size) * chosen.lot_size)
    cost = qty * unit_val
    if cost >= initial_capital_paise or cost < chosen.min_ticket_paise:
        return (), initial_capital_paise
    return ((chosen.instrument_id, qty),), initial_capital_paise - cost


def generate_clients(
    stream_factory: StreamFactory,
    book: InstrumentBook,
    *,
    num_clients: int = 50,
    num_sessions: int = 500,
    edge_yaml_path: Path | None = None,
    include_edge_fixtures: bool = True,
    include_oos_barbell: bool = False,
) -> tuple[list[ClientProfile], dict[str, dict[int, ClientProfile]], list[Event]]:
    """Generate deterministic clients (40 archetype + 8 edge + 2 weighted = 50 by default)."""
    archetypes: Sequence[ArchetypeSpec] = (
        (*ARCHETYPES, BARBELL_OOS_ARCHETYPE) if include_oos_barbell else ARCHETYPES
    )
    edge_profiles: list[ClientProfile] = []
    versioned_profiles: dict[str, dict[int, ClientProfile]] = {}
    events: list[Event] = []

    if include_edge_fixtures and edge_yaml_path is not None and edge_yaml_path.exists():
        edge_profiles, edge_vers, edge_events = build_edge_clients(edge_yaml_path, book)
        versioned_profiles.update(edge_vers)
        events.extend(edge_events)

    non_edge_count = max(0, num_clients - len(edge_profiles))
    generated: list[ClientProfile] = []

    weights = [a.weight for a in archetypes]
    weight_sum = sum(weights)
    probs = [w / weight_sum for w in weights]

    for i in range(non_edge_count):
        rng = stream_factory.stream("clients", "gen", i)
        if non_edge_count >= 5 * len(ARCHETYPES) and i < 5 * len(archetypes):
            spec = archetypes[i // 5]
        else:
            choice_idx = int(rng.choice(len(archetypes), p=probs))
            spec = archetypes[choice_idx]

        cid = account_id(i + 1, total_accounts=max(50, num_clients))
        tier = int(rng.integers(spec.risk_tier_min, spec.risk_tier_max + 1))
        lakhs = int(rng.integers(spec.size_lakh_min, spec.size_lakh_max + 1))
        cap_paise = lakhs * PAISE_PER_LAKH
        horizon = int(rng.integers(spec.horizon_min_mo, spec.horizon_max_mo + 1))

        withdrawals: list[ScheduledWithdrawal] = []
        income_target = 0
        if spec.withdrawal_cadence == "monthly":
            pct_bps = int(rng.integers(30, 51))  # 0.3% - 0.5% per month
            amt = (cap_paise * pct_bps) // 10_000
            income_target = amt
            for s in range(21, num_sessions, 21):
                withdrawals.append(
                    ScheduledWithdrawal(session=s, amount_paise=amt, available_session=0)
                )
        elif spec.withdrawal_cadence == "semiannual":
            pct_bps = int(rng.integers(500, 1001))  # 5% - 10% every 6 months
            amt = (cap_paise * pct_bps) // 10_000
            for s in range(126, num_sessions, 126):
                withdrawals.append(
                    ScheduledWithdrawal(session=s, amount_paise=amt, available_session=0)
                )

        # ~20% start with legacy holdings
        holdings: tuple[tuple[str, int], ...] = ()
        cash_paise = cap_paise
        if float(rng.random()) < 0.20:
            holdings, cash_paise = _eligible_legacy_holding(book, spec, cap_paise, i)

        profile = ClientProfile(
            client_id=cid,
            profile_version=1,
            archetype=spec.name,
            effective_from_session=0,
            valid_until_session=None,
            risk_tier=tier,
            horizon_months=horizon,
            initial_cash_paise=cash_paise,
            initial_holdings=holdings,
            permitted_asset_classes=spec.permitted_asset_classes,
            excluded_issuers=(),
            excluded_sectors=(),
            min_rating_ord=spec.min_rating_ord,
            max_tenor_months=spec.max_tenor_months,
            max_issuer_bps=spec.max_issuer_bps,
            max_sector_bps=spec.max_sector_bps,
            max_instrument_bps=spec.max_instrument_bps,
            max_growth_bps=spec.max_growth_bps,
            max_lowrated_bps=spec.max_lowrated_bps,
            max_illiquid_bps=spec.max_illiquid_bps,
            min_liquid_bps=spec.min_liquid_bps,
            max_duration_milli=spec.max_duration_milli,
            liquidity_coverage_sessions=spec.liquidity_coverage_sessions,
            scheduled_withdrawals=tuple(withdrawals),
            monthly_income_target_paise=income_target,
            cvar_limit_bps=CVAR_LIMIT_BY_TIER[tier],
            cost_budget_bps_per_year=75,
            cure_window_sessions=10,
            exit_deadline_sessions=20,
            notes=f"{spec.name} portfolio tier {tier}",
        )
        generated.append(profile)
        versioned_profiles[cid] = {1: profile}

    all_profiles = sorted([*generated, *edge_profiles], key=lambda p: p.client_id)
    return all_profiles, versioned_profiles, events
