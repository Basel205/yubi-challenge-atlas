"""Unit tests for seeded client generator, edge fixtures EDGE01-EDGE08, and events."""

import json
from datetime import date
from pathlib import Path

from atlas.clients.event_generator import generate_client_events
from atlas.clients.generator import generate_clients
from atlas.clients.profile_validation import validate_client_profile
from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import AssetClass
from atlas.contracts.events import EventType
from atlas.contracts.instruments import InstrumentBook
from atlas.core.rng import StreamFactory
from atlas.simulation.scenario_overlay import ScenarioOverlay
from atlas.simulation.universe import generate_universe

ROOT = Path(__file__).resolve().parents[2]


def test_committed_clients_match_seed_regeneration() -> None:
    """Committed sample clients.json equals seeded generator output (50 clients, 8 edge)."""
    sf = StreamFactory(42)
    book = generate_universe(sf, start_date=date(2025, 4, 1))
    edge_yaml = ROOT / "datasets" / "synthetic" / "edge_clients.yaml"
    clients, versioned, events = generate_clients(
        sf, book, num_clients=50, num_sessions=500, edge_yaml_path=edge_yaml
    )

    committed_raw = json.loads(
        (ROOT / "datasets" / "evaluation" / "sample" / "clients.json").read_text(encoding="utf-8")
    )
    committed = [ClientProfile.model_validate(item) for item in committed_raw]
    assert clients == committed
    assert len(clients) == 50
    edge_ids = sorted(c.client_id for c in clients if c.client_id.startswith("EDGE"))
    assert edge_ids == [f"EDGE0{i}" for i in range(1, 9)]
    assert any(c.client_id == "EDGE04" and 2 in versioned["EDGE04"] for c in clients)
    assert any(ev.account_id == "EDGE04" and ev.type == EventType.PROFILE_UPDATED for ev in events)


def test_edge01_contradiction_and_edge02_tiny_portfolio() -> None:
    """EDGE01 triggers OBJECTIVE_UNATTAINABLE; EDGE02 cap keeps bonds out of ticket size."""
    sample_book = InstrumentBook.model_validate(
        json.loads(
            (ROOT / "datasets" / "evaluation" / "sample" / "instruments.json").read_text(
                encoding="utf-8"
            )
        )
    )
    clients = [
        ClientProfile.model_validate(item)
        for item in json.loads(
            (ROOT / "datasets" / "evaluation" / "sample" / "clients.json").read_text(
                encoding="utf-8"
            )
        )
    ]
    by_id = {c.client_id: c for c in clients}

    issues_e1 = validate_client_profile(by_id["EDGE01"], sample_book)
    assert any(i.code == "OBJECTIVE_UNATTAINABLE" for i in issues_e1)

    e2 = by_id["EDGE02"]
    max_single_paise = (e2.initial_cash_paise * (e2.max_instrument_bps or 10_000)) // 10_000
    min_bond_ticket = min(
        sample_book[i].min_ticket_paise
        for i in sample_book.ids()
        if sample_book[i].asset_class in (AssetClass.GSEC, AssetClass.CORP_BOND, AssetClass.NCD)
    )
    assert max_single_paise < min_bond_ticket


def test_redemption_pressure_event_generation_is_deterministic() -> None:
    """Client events regenerate deterministically and emit extra withdrawals under pressure."""
    sf = StreamFactory(42)
    book = generate_universe(sf, start_date=date(2025, 4, 1))
    edge_yaml = ROOT / "datasets" / "synthetic" / "edge_clients.yaml"
    clients, vers, _ = generate_clients(sf, book, num_clients=50, edge_yaml_path=edge_yaml)

    base = ScenarioOverlay.from_yaml(
        ROOT / "datasets" / "synthetic" / "scenarios" / "baseline.yaml"
    )
    redemp = ScenarioOverlay.from_yaml(
        ROOT / "datasets" / "synthetic" / "scenarios" / "redemption_pressure.yaml"
    )

    ev_base_1 = generate_client_events(StreamFactory(42), clients, dict(vers), scenario=base)
    ev_base_2 = generate_client_events(StreamFactory(42), clients, dict(vers), scenario=base)
    assert ev_base_1 == ev_base_2

    ev_press = generate_client_events(StreamFactory(42), clients, dict(vers), scenario=redemp)
    w_press = [
        e
        for e in ev_press
        if e.type == EventType.CLIENT_WITHDRAWAL and 120 <= e.event_session < 160
    ]
    assert len(w_press) > 0
