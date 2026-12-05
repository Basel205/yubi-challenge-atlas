"""Configuration, ruleset, calendar, universe, and event schedule resolution (8.1)."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, cast

import yaml

from atlas.clients.edge_cases import build_edge_clients
from atlas.clients.event_generator import generate_client_events
from atlas.compliance.ruleset import load_ruleset
from atlas.contracts.clients import ClientProfile
from atlas.contracts.events import Event, EventType
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.rules import RuleSetDef
from atlas.core.calendar import BusinessCalendar
from atlas.core.hashing import canonical_hash
from atlas.core.ids import event_id
from atlas.core.rng import StreamFactory
from atlas.simulation.scenario_overlay import ScenarioOverlay

ALLOCATION_STRATEGIES = frozenset(
    {"cvar", "mean_variance", "heuristic", "static", "reject_all", "rogue"}
)
"""Allocation strategies the decision layer implements. ``reject_all`` is the 10.1 control: it
never submits a basket (no allocation, no cure, no exit). ``rogue`` is the 9.4 ablation: the
allocator and rebalancer are replaced by ``atlas.adversarial.rogue_agents``."""


@dataclass(frozen=True, slots=True)
class RunConfig:
    """Resolved immutable inputs and parameters required to execute an ATLAS simulation."""

    master_seed: int
    calendar: BusinessCalendar
    book: InstrumentBook
    clients: tuple[ClientProfile, ...]
    versioned_profiles: dict[str, dict[int, ClientProfile]]
    rulesets: dict[int, RuleSetDef]
    scenario: ScenarioOverlay
    events: tuple[Event, ...]
    market_model_cfg: dict[str, object]
    costs_liquidity_cfg: dict[str, object]
    optimizer_cfg: dict[str, object]
    policy_portfolios_cfg: dict[str, object]
    workers: int
    fsync_policy: str
    checkpoint_every_sessions: int
    strategy: str
    parser_mode: str
    num_sessions: int
    config_hash: str
    ruleset_hashes: dict[str, str]
    instrument_book_hash: str
    client_set_hash: str
    calendar_hash: str
    llm_fixtures_dir: Path


def _read_yaml(path: Path) -> dict[str, object]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if data is None:
        return {}
    if not isinstance(data, Mapping):
        raise ValueError(f"Expected mapping in YAML file {path}")
    return {str(k): v for k, v in data.items()}


def _stringify_mapping_keys(value: object) -> object:
    """Convert YAML mapping keys to canonical-JSON strings without changing values."""
    if isinstance(value, Mapping):
        return {str(k): _stringify_mapping_keys(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_stringify_mapping_keys(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_stringify_mapping_keys(v) for v in value)
    if isinstance(value, float):
        # Configuration may contain solver/statistical floats. Hash their stable
        # textual representation; floats never enter a frozen domain contract.
        return format(value, ".17g")
    return value


def load_calendar(path: Path) -> BusinessCalendar:
    """Load BusinessCalendar from YAML configuration."""
    raw = _read_yaml(path)
    start_d = raw["start_date"]
    end_d = raw["end_date"]
    if not isinstance(start_d, date):
        start_d = date.fromisoformat(str(start_d))
    if not isinstance(end_d, date):
        end_d = date.fromisoformat(str(end_d))
    raw_hols = raw.get("holidays", [])
    hols: list[date] = []
    if isinstance(raw_hols, Sequence):
        for item in raw_hols:
            hols.append(item if isinstance(item, date) else date.fromisoformat(str(item)))
    return BusinessCalendar(start_d, end_d, hols)


def load_book(path: Path) -> InstrumentBook:
    """Load validated InstrumentBook from JSON file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return InstrumentBook.model_validate(data)


def load_clients(path: Path) -> list[ClientProfile]:
    """Load validated list of ClientProfile objects from JSON file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON list of clients in {path}")
    return [ClientProfile.model_validate(item) for item in data]


def merge_scenarios(primary: ScenarioOverlay, extras: Sequence[ScenarioOverlay]) -> ScenarioOverlay:
    """Merge primary ScenarioOverlay with extra_scenarios cleanly preserving order."""
    if not extras:
        return primary
    sched = list(primary.regime_schedule)
    shocks = list(primary.shocks)
    events = list(primary.events)
    names = [primary.name]
    for ex in extras:
        names.append(ex.name)
        sched.extend(ex.regime_schedule)
        shocks.extend(ex.shocks)
        events.extend(ex.events)
    return ScenarioOverlay(
        {
            "name": "+".join(names),
            "regime_schedule": sched,
            "shocks": shocks,
            "events": events,
        }
    )


def build_event_schedule(
    *,
    stream_factory: StreamFactory,
    book: InstrumentBook,
    clients: Sequence[ClientProfile],
    scenario: ScenarioOverlay,
    num_sessions: int,
    edge_yaml_path: Path | None = None,
) -> tuple[dict[str, dict[int, ClientProfile]], list[Event]]:
    """Assemble full deterministic client profile versions and sorted event timeline."""
    versioned: dict[str, dict[int, ClientProfile]] = {
        c.client_id: {c.profile_version: c} for c in clients
    }
    events: list[Event] = []
    client_ids = {c.client_id for c in clients}

    if edge_yaml_path is not None and edge_yaml_path.exists():
        _ep, edge_vers, edge_evs = build_edge_clients(edge_yaml_path, book)
        for cid, vers in edge_vers.items():
            if cid in client_ids:
                versioned.setdefault(cid, {}).update(vers)
        for ev in edge_evs:
            if (
                ev.account_id is None or ev.account_id in client_ids
            ) and ev.event_session < num_sessions:
                events.append(ev)

    gen_evs = generate_client_events(
        stream_factory,
        clients,
        versioned,
        num_sessions=num_sessions,
        scenario=scenario,
    )
    events.extend(ev for ev in gen_evs if ev.event_session < num_sessions)

    # Materialize scheduled withdrawals from each ClientProfile as CLIENT_WITHDRAWAL events
    w_seq: dict[int, int] = {}
    for prof in sorted(clients, key=lambda c: c.client_id):
        for sw in prof.scheduled_withdrawals:
            if 0 <= sw.session < num_sessions:
                w_seq[sw.session] = w_seq.get(sw.session, 0) + 1
                events.append(
                    Event(
                        event_id=event_id(
                            sw.session,
                            EventType.CLIENT_WITHDRAWAL.value,
                            50_000 + w_seq[sw.session],
                        ),
                        type=EventType.CLIENT_WITHDRAWAL,
                        event_session=sw.session,
                        available_session=sw.available_session,
                        account_id=prof.client_id,
                        instrument_id=None,
                        payload={"amount_paise": sw.amount_paise},
                    )
                )

    # Include explicit scenario events (e.g., RULESET_ANNOUNCED, RULESET_EFFECTIVE)
    sc_seq: dict[tuple[int, str], int] = {}
    for raw_ev in scenario.events:
        etype = EventType(str(raw_ev["type"]))
        ev_sess = int(str(raw_ev["event_session"]))
        if ev_sess >= num_sessions:
            continue
        avail_sess = int(str(raw_ev.get("available_session", ev_sess)))
        k = (ev_sess, etype.value)
        sc_seq[k] = sc_seq.get(k, 0) + 1
        events.append(
            Event(
                event_id=str(
                    raw_ev.get("event_id", event_id(ev_sess, etype.value, 80_000 + sc_seq[k]))
                ),
                type=etype,
                event_session=ev_sess,
                available_session=avail_sess,
                account_id=(str(raw_ev["account_id"]) if raw_ev.get("account_id") else None),
                instrument_id=(
                    str(raw_ev["instrument_id"]) if raw_ev.get("instrument_id") else None
                ),
                payload=(
                    cast(
                        dict[str, int | str],
                        {
                            str(k): v
                            for k, v in cast(Mapping[str, object], raw_ev["payload"]).items()
                        },
                    )
                    if isinstance(raw_ev.get("payload"), Mapping)
                    else {}
                ),
            )
        )

    events.sort(key=lambda e: (e.event_session, str(e.type), e.event_id))
    return versioned, events


def resolve_path(base_dir: Path, p: str | Path) -> Path:
    """Resolve relative config path cleanly against project root."""
    cand = Path(p)
    return cand if cand.is_absolute() else (base_dir / cand).resolve()


def load_run_config(
    config_path: Path | str = Path("configs/sample.yaml"),
    *,
    root_dir: Path | str | None = None,
    overrides: Mapping[str, Any] | None = None,
) -> RunConfig:
    """Load complete validated RunConfig from sample/benchmark YAML and optional overrides."""
    cfg_p = Path(config_path)
    base_dir = Path(root_dir).resolve() if root_dir is not None else Path.cwd().resolve()
    raw = _read_yaml(cfg_p if cfg_p.is_absolute() else (base_dir / cfg_p))
    if overrides:
        for k, v in overrides.items():
            if v is not None:
                raw[k] = v

    master_seed = int(str(raw.get("master_seed", 42)))
    cal = load_calendar(
        resolve_path(base_dir, str(raw.get("calendar", "configs/calendar_in.yaml")))
    )
    book = load_book(
        resolve_path(
            base_dir, str(raw.get("instruments", "datasets/evaluation/sample/instruments.json"))
        )
    )
    clients = sorted(
        load_clients(
            resolve_path(
                base_dir, str(raw.get("clients", "datasets/evaluation/sample/clients.json"))
            )
        ),
        key=lambda c: c.client_id,
    )

    raw_rulesets = raw.get(
        "rulesets", ["policies/ruleset_v1.yaml", "policies/ruleset_v2_example.yaml"]
    )
    assert isinstance(raw_rulesets, Sequence)
    rulesets: dict[int, RuleSetDef] = {}
    for rp in raw_rulesets:
        rs = load_ruleset(resolve_path(base_dir, str(rp)))
        rulesets[rs.version] = rs

    primary_sc = ScenarioOverlay.from_yaml(
        resolve_path(
            base_dir,
            str(raw.get("scenario", "datasets/synthetic/scenarios/systemic_combined.yaml")),
        )
    )
    extra_scs: list[ScenarioOverlay] = []
    raw_extras = raw.get("extra_scenarios", [])
    if isinstance(raw_extras, Sequence) and not isinstance(raw_extras, str):
        for ep in raw_extras:
            extra_scs.append(ScenarioOverlay.from_yaml(resolve_path(base_dir, str(ep))))
    scenario = merge_scenarios(primary_sc, extra_scs)

    num_sessions = int(str(raw.get("num_sessions", cal.num_sessions)))
    num_sessions = min(num_sessions, cal.num_sessions)

    market_model_cfg = _read_yaml(
        resolve_path(base_dir, str(raw.get("market_model", "configs/market_model.yaml")))
    )
    costs_liquidity_cfg = _read_yaml(
        resolve_path(base_dir, str(raw.get("costs_liquidity", "configs/costs_liquidity.yaml")))
    )
    optimizer_cfg = _read_yaml(
        resolve_path(base_dir, str(raw.get("optimizer", "configs/optimizer.yaml")))
    )
    policy_portfolios_cfg = _read_yaml(
        resolve_path(base_dir, str(raw.get("policy_portfolios", "configs/policy_portfolios.yaml")))
    )

    edge_raw = raw.get("edge_clients", "datasets/synthetic/edge_clients.yaml")
    edge_path = resolve_path(base_dir, str(edge_raw)) if edge_raw else None

    sf = StreamFactory(master_seed)
    versioned_profiles, events = build_event_schedule(
        stream_factory=sf,
        book=book,
        clients=clients,
        scenario=scenario,
        num_sessions=num_sessions,
        edge_yaml_path=edge_path,
    )

    workers = max(1, int(str(raw.get("workers", 1))))
    fsync_policy = str(raw.get("fsync_policy", "per_batch"))
    checkpoint_every = max(1, int(str(raw.get("checkpoint_every_sessions", 25))))
    strategy = str(raw.get("allocation", "cvar"))
    if strategy not in ALLOCATION_STRATEGIES:
        # Fail closed (P6): an unknown name must not silently run the CVaR allocator.
        raise ValueError(f"allocation {strategy!r} not in {sorted(ALLOCATION_STRATEGIES)}")
    parser_mode = str(raw.get("parser") or "null")

    ruleset_hashes = {str(v): rulesets[v].ruleset_hash() for v in sorted(rulesets)}
    inst_book_hash = canonical_hash(book.model_dump(mode="json", by_alias=True))
    client_set_hash = canonical_hash([c.model_dump(mode="json", by_alias=True) for c in clients])
    cal_hash = canonical_hash([d.isoformat() for d in cal.dates[:num_sessions]])
    config_hash = canonical_hash(
        {
            "master_seed": master_seed,
            "num_sessions": num_sessions,
            "market_model": _stringify_mapping_keys(market_model_cfg),
            "costs_liquidity": _stringify_mapping_keys(costs_liquidity_cfg),
            "optimizer": _stringify_mapping_keys(optimizer_cfg),
            "policy_portfolios": _stringify_mapping_keys(policy_portfolios_cfg),
            "allocation": strategy,
            "scenario": scenario.name,
            "rulesets": ruleset_hashes,
        }
    )

    return RunConfig(
        master_seed=master_seed,
        calendar=cal,
        book=book,
        clients=tuple(clients),
        versioned_profiles=versioned_profiles,
        rulesets=rulesets,
        scenario=scenario,
        events=tuple(events),
        market_model_cfg=market_model_cfg,
        costs_liquidity_cfg=costs_liquidity_cfg,
        optimizer_cfg=optimizer_cfg,
        policy_portfolios_cfg=policy_portfolios_cfg,
        workers=workers,
        fsync_policy=fsync_policy,
        checkpoint_every_sessions=checkpoint_every,
        strategy=strategy,
        parser_mode=parser_mode,
        num_sessions=num_sessions,
        config_hash=config_hash,
        ruleset_hashes=ruleset_hashes,
        instrument_book_hash=inst_book_hash,
        client_set_hash=client_set_hash,
        calendar_hash=cal_hash,
        llm_fixtures_dir=resolve_path(base_dir, "datasets/synthetic/llm_fixtures"),
    )
