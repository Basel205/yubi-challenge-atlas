"""Edge-case fixture loader resolving attribute selectors without hardcoded IDs (7.8)."""

from collections.abc import Mapping
from pathlib import Path

import yaml

from atlas.contracts.clients import ClientProfile, ScheduledWithdrawal
from atlas.contracts.enums import AssetClass
from atlas.contracts.events import Event, EventType
from atlas.contracts.instruments import InstrumentBook
from atlas.core.ids import edge_account_id, event_id
from atlas.simulation.scenario_overlay import resolve_selector


def build_edge_clients(
    edge_yaml_path: Path,
    book: InstrumentBook,
) -> tuple[list[ClientProfile], dict[str, dict[int, ClientProfile]], list[Event]]:
    """Load edge_clients.yaml and resolve attribute selectors against book."""
    raw = yaml.safe_load(edge_yaml_path.read_text(encoding="utf-8"))
    if not isinstance(raw, Mapping) or "fixtures" not in raw:
        raise ValueError(f"Invalid edge_clients.yaml format in {edge_yaml_path}")

    fixtures = raw["fixtures"]
    assert isinstance(fixtures, list)

    profiles: list[ClientProfile] = []
    versioned_profiles: dict[str, dict[int, ClientProfile]] = {}
    events: list[Event] = []
    ev_seq: dict[int, int] = {}

    for idx, item in enumerate(fixtures, start=1):
        spec = dict(item)
        cid = str(spec.get("client_id", edge_account_id(idx)))
        initial_cash_paise = int(spec["initial_cash_paise"])

        holdings: list[tuple[str, int]] = []
        for h in spec.get("initial_holding_selectors", []):
            h_map = dict(h)
            matches = resolve_selector(book, h_map["selector"])
            if matches:
                inst = matches[0]
                holdings.append((inst.instrument_id, int(h_map["quantity"])))

        withdrawals = tuple(
            ScheduledWithdrawal(
                session=int(w["session"]),
                amount_paise=int(w["amount_paise"]),
                available_session=int(w.get("available_session", 0)),
            )
            for w in spec.get("scheduled_withdrawals", [])
        )

        permitted = tuple(AssetClass(str(ac)) for ac in spec["permitted_asset_classes"])
        base_profile = ClientProfile(
            client_id=cid,
            profile_version=1,
            archetype=str(spec["archetype"]),
            effective_from_session=0,
            valid_until_session=None,
            risk_tier=int(spec["risk_tier"]),
            horizon_months=int(spec["horizon_months"]),
            initial_cash_paise=initial_cash_paise,
            initial_holdings=tuple(holdings),
            permitted_asset_classes=permitted,
            excluded_issuers=tuple(str(x) for x in spec.get("excluded_issuers", [])),
            excluded_sectors=tuple(str(x) for x in spec.get("excluded_sectors", [])),
            min_rating_ord=spec.get("min_rating_ord"),
            max_tenor_months=spec.get("max_tenor_months"),
            max_issuer_bps=spec.get("max_issuer_bps"),
            max_sector_bps=spec.get("max_sector_bps"),
            max_instrument_bps=spec.get("max_instrument_bps"),
            max_growth_bps=spec.get("max_growth_bps"),
            max_lowrated_bps=spec.get("max_lowrated_bps"),
            max_illiquid_bps=spec.get("max_illiquid_bps"),
            min_liquid_bps=spec.get("min_liquid_bps"),
            max_duration_milli=spec.get("max_duration_milli"),
            liquidity_coverage_sessions=int(spec.get("liquidity_coverage_sessions", 21)),
            scheduled_withdrawals=withdrawals,
            monthly_income_target_paise=int(spec.get("monthly_income_target_paise", 0)),
            cvar_limit_bps=spec.get("cvar_limit_bps"),
            cost_budget_bps_per_year=spec.get("cost_budget_bps_per_year"),
            cure_window_sessions=int(spec.get("cure_window_sessions", 10)),
            exit_deadline_sessions=int(spec.get("exit_deadline_sessions", 20)),
            notes=str(spec.get("notes", "")),
        )
        profiles.append(base_profile)
        versioned_profiles[cid] = {1: base_profile}

        for upd in spec.get("profile_updates", []):
            u = dict(upd)
            at_sess = int(u["at_session"])
            new_ver = int(u["profile_version"])
            updates = dict(u["changes"])
            # Re-validate: model_copy(update=...) skips validation, so raw YAML values
            # (for example asset-class strings) would otherwise bypass the contract.
            updated_profile = ClientProfile.model_validate(
                {
                    **base_profile.model_dump(),
                    **updates,
                    "profile_version": new_ver,
                    "effective_from_session": at_sess,
                }
            )
            versioned_profiles[cid][new_ver] = updated_profile
            ev_seq[at_sess] = ev_seq.get(at_sess, 0) + 1
            events.append(
                Event(
                    event_id=event_id(at_sess, str(EventType.PROFILE_UPDATED), ev_seq[at_sess]),
                    type=EventType.PROFILE_UPDATED,
                    event_session=at_sess,
                    available_session=int(u.get("available_session", at_sess)),
                    account_id=cid,
                    instrument_id=None,
                    payload={"profile_version": new_ver},
                )
            )

    return profiles, versioned_profiles, events
