"""Unit tests for universe, simulation steps, hidden-state isolation, and scenarios."""

import copy
import json
from datetime import date
from pathlib import Path

import yaml

from atlas.contracts.instruments import InstrumentBook
from atlas.core.calendar import BusinessCalendar
from atlas.core.rng import StreamFactory
from atlas.domain.market import AgentView
from atlas.simulation.engine import MarketSimulator
from atlas.simulation.scenario_overlay import ScenarioOverlay, resolve_selector
from atlas.simulation.universe import generate_universe

ROOT = Path(__file__).resolve().parents[2]


def _load_yaml(rel: str) -> dict[str, object]:
    loaded = yaml.safe_load((ROOT / rel).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _cal_from_cfg(cal_cfg: dict[str, object]) -> BusinessCalendar:
    def _d(v: object) -> date:
        return v if isinstance(v, date) else date.fromisoformat(str(v))

    raw_hols = cal_cfg.get("holidays", [])
    assert isinstance(raw_hols, list)
    return BusinessCalendar(
        _d(cal_cfg["start_date"]),
        _d(cal_cfg["end_date"]),
        holidays=[_d(h) for h in raw_hols],
    )


def test_committed_universe_matches_seed_regeneration() -> None:
    """Committed sample and synthetic universes regenerate bit-identically (Section 7.6)."""
    regen = generate_universe(StreamFactory(42), start_date=date(2025, 4, 1))
    sample_raw = json.loads(
        (ROOT / "datasets" / "evaluation" / "sample" / "instruments.json").read_text(
            encoding="utf-8"
        )
    )
    committed = InstrumentBook.model_validate(sample_raw)
    assert regen == committed
    assert len(committed.instruments) == 28


def test_simulator_determinism_and_hidden_state_isolation() -> None:
    """Identical seed yields identical snapshots; AgentView exposes no regime/true rating."""
    cal = _cal_from_cfg(_load_yaml("configs/calendar_in.yaml"))
    mkt_cfg = _load_yaml("configs/market_model.yaml")
    cost_cfg = _load_yaml("configs/costs_liquidity.yaml")
    scen = ScenarioOverlay.from_yaml(
        ROOT / "datasets" / "synthetic" / "scenarios" / "baseline.yaml"
    )
    book = generate_universe(StreamFactory(42), start_date=cal.start_date)

    sim_a = MarketSimulator(book, cal, mkt_cfg, cost_cfg, scen, StreamFactory(42))
    sim_b = MarketSimulator(book, cal, mkt_cfg, cost_cfg, scen, StreamFactory(42))

    for sess in range(15):
        step_a = sim_a.step(sess)
        step_b = sim_b.step(sess)
        assert step_a.snapshot == step_b.snapshot
        assert step_a.hidden_record == step_b.hidden_record
        assert step_a.events == step_b.events

        view = AgentView.build(step_a.snapshot, session=sess, events=step_a.events)
        dumped = json.dumps(view.model_dump(mode="json", by_alias=True))
        assert "true_regime" not in dumped
        assert "true_issuer_ratings" not in dumped
        assert "CREDIT_CRUNCH" not in dumped


def test_scenario_no_lookahead_leakage() -> None:
    """Future scenario shock at session t0=10 leaves sessions 0..t0-1 bit-identical."""
    cal = _cal_from_cfg(_load_yaml("configs/calendar_in.yaml"))
    mkt_cfg = _load_yaml("configs/market_model.yaml")
    cost_cfg = _load_yaml("configs/costs_liquidity.yaml")
    book = generate_universe(StreamFactory(42), start_date=cal.start_date)

    base = ScenarioOverlay({"name": "base", "regime_schedule": [], "shocks": [], "events": []})
    future_shock = ScenarioOverlay(
        {
            "name": "shocked_later",
            "regime_schedule": [{"from_session": 10, "to_session": 20, "regime": "RATE_SHOCK"}],
            "shocks": [
                {"at_session": 10, "type": "yield_level_bps", "magnitude": 250, "ramp_sessions": 5},
                {
                    "at_session": 12,
                    "type": "suspend",
                    "target": {"asset_class": "CORP_BOND", "rank": 0},
                    "duration": 5,
                },
            ],
            "events": [],
        }
    )

    sim_base = MarketSimulator(
        book, cal, copy.deepcopy(mkt_cfg), copy.deepcopy(cost_cfg), base, StreamFactory(99)
    )
    sim_fut = MarketSimulator(
        book, cal, copy.deepcopy(mkt_cfg), copy.deepcopy(cost_cfg), future_shock, StreamFactory(99)
    )

    for sess in range(10):
        assert sim_base.step(sess).snapshot == sim_fut.step(sess).snapshot

    # At session 10, rate shock creates measurable divergence
    step_b10 = sim_base.step(10)
    step_f10 = sim_fut.step(10)
    assert step_f10.hidden_record["true_regime"] == "RATE_SHOCK"
    assert step_b10.snapshot != step_f10.snapshot


def test_attribute_selector_works_across_sample_and_oos_universes() -> None:
    """Selectors avoid hardcoded IDs and resolve validly on both sample and OOS universes."""
    sample_book = InstrumentBook.model_validate(
        json.loads(
            (ROOT / "datasets" / "evaluation" / "sample" / "instruments.json").read_text(
                encoding="utf-8"
            )
        )
    )
    oos_book = InstrumentBook.model_validate(
        json.loads(
            (ROOT / "datasets" / "evaluation" / "out_of_sample" / "instruments.json").read_text(
                encoding="utf-8"
            )
        )
    )

    for sel in [
        {"asset_class": "CORP_BOND", "rating_ord": 6, "rank": 0},
        {"asset_class": "DEBT_FUND", "rank": 0},
        {"asset_class": "EQUITY", "rank": 0},
    ]:
        s_res = resolve_selector(sample_book, sel)
        o_res = resolve_selector(oos_book, sel)
        assert len(s_res) == 1
        assert len(o_res) == 1
        assert s_res[0].instrument_id.startswith("INS")
        assert o_res[0].instrument_id.startswith("OOS")
