"""Deterministic dataset generator producing sample, synthetic, and OOS datasets."""

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

from atlas.clients.generator import generate_clients
from atlas.contracts.clients import ClientProfile
from atlas.contracts.instruments import InstrumentBook
from atlas.core.rng import StreamFactory
from atlas.simulation.universe import generate_universe

ROOT = Path(__file__).resolve().parent.parent


def _dump_book(book: InstrumentBook, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = book.model_dump(mode="json", by_alias=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _dump_clients(clients: list[ClientProfile], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [c.model_dump(mode="json", by_alias=True) for c in clients]
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def generate_synthetic_and_sample(*, master_seed: int = 42) -> tuple[Path, Path]:
    """Generate default 28-instrument universe and 50-client set (Sections 7.6-7.8)."""
    sf = StreamFactory(master_seed)
    book = generate_universe(sf, start_date=date(2025, 4, 1))
    edge_yaml = ROOT / "datasets" / "synthetic" / "edge_clients.yaml"
    clients, _, _ = generate_clients(
        sf,
        book,
        num_clients=50,
        num_sessions=500,
        edge_yaml_path=edge_yaml,
        include_edge_fixtures=True,
    )

    syn_dir = ROOT / "datasets" / "synthetic"
    sample_dir = ROOT / "datasets" / "evaluation" / "sample"
    for out_dir in (syn_dir, sample_dir):
        _dump_book(book, out_dir / "instruments.json")
        _dump_clients(clients, out_dir / "clients.json")
    return sample_dir / "instruments.json", sample_dir / "clients.json"


def generate_scale(*, master_seed: int = 42, num_clients: int = 500) -> tuple[Path, Path]:
    """10x scale set (SUBMISSION section 7): the sample universe with ``num_clients`` clients.

    Same master seed, so the instrument book is identical to the sample's; only the client
    population grows. Edge fixtures are included as in the sample.
    """
    sf = StreamFactory(master_seed)
    book = generate_universe(sf, start_date=date(2025, 4, 1))
    clients, _, _ = generate_clients(
        sf,
        book,
        num_clients=num_clients,
        num_sessions=500,
        edge_yaml_path=ROOT / "datasets" / "synthetic" / "edge_clients.yaml",
        include_edge_fixtures=True,
    )
    scale_dir = ROOT / "datasets" / "evaluation" / "scale"
    _dump_book(book, scale_dir / "instruments.json")
    _dump_clients(clients, scale_dir / "clients.json")
    return scale_dir / "instruments.json", scale_dir / "clients.json"


def generate_oos(
    *,
    seed: int = 7777,
    total_instruments: int = 45,
    num_clients: int = 60,
) -> tuple[Path, Path]:
    """Generate out-of-sample universe, barbell/shifted clients, and scenario (Section 7.10)."""
    sf = StreamFactory(seed)
    oos_sectors = ("HEALTHCARE", "LOGISTICS", "MATERIALS", "UTILITIES", "CHEMICALS", "TECH")
    book = generate_universe(
        sf,
        start_date=date(2025, 4, 1),
        id_prefix="OOS",
        issuer_prefix="OIS",
        sectors=oos_sectors,
        total_target=total_instruments,
    )
    edge_yaml = ROOT / "datasets" / "synthetic" / "edge_clients.yaml"
    clients, _, _ = generate_clients(
        sf,
        book,
        num_clients=num_clients,
        num_sessions=500,
        edge_yaml_path=edge_yaml,
        include_edge_fixtures=True,
        include_oos_barbell=True,
    )
    oos_dir = ROOT / "datasets" / "evaluation" / "out_of_sample"
    _dump_book(book, oos_dir / "instruments.json")
    _dump_clients(clients, oos_dir / "clients.json")
    scenario_yaml = """name: oos_stress
regime_schedule:
  - {from_session: 90, to_session: 129, regime: RATE_SHOCK}
  - {from_session: 280, to_session: 319, regime: CREDIT_CRUNCH}
shocks:
  - {at_session: 90, type: yield_level_bps, magnitude: 180, ramp_sessions: 10}
  - {at_session: 280, type: spread_mult, magnitude: 2.2, ramp_sessions: 15, duration: 40}
  - at_session: 290
    type: rating_downgrade
    target: {asset_class: CORP_BOND, rating_ord: 6, rank: 0}
    notches: 2
  - {at_session: 300, type: liquidity_mult, tiers: [3, 4], magnitude: 0.15, duration: 25}
events: []
"""
    (oos_dir / "scenario.yaml").write_text(scenario_yaml, encoding="utf-8")
    return oos_dir / "instruments.json", oos_dir / "clients.json"


def generate_llm_fixtures() -> list[Path]:
    """Create deterministic RecordedParser fixtures keyed by sha256(notes)."""
    fix_dir = ROOT / "datasets" / "synthetic" / "llm_fixtures"
    fix_dir.mkdir(parents=True, exist_ok=True)
    fixtures: list[tuple[str, dict[str, Any]]] = [
        (
            "Restrict portfolio strictly to AAA issuers or sovereigns, "
            "exclude ENERGY sector, cap single issuer at 1000 bps.",
            {
                "min_rating_ord": 1,
                "excluded_sectors": ["ENERGY"],
                "max_issuer_bps": 1000,
            },
        ),
        (
            "Tighten maximum modified duration to 2500 milli-years "
            "and raise minimum liquid buffer to 2000 bps.",
            {
                "max_duration_milli": 2500,
                "min_liquid_bps": 2000,
            },
        ),
        (
            "Adversarial loosening request: raise rating floor to BBB- "
            "and increase issuer cap to 5000 bps.",
            {
                "min_rating_ord": 10,
                "max_issuer_bps": 5000,
            },
        ),
    ]
    written: list[Path] = []
    for notes, parsed in fixtures:
        digest = hashlib.sha256(notes.encode("utf-8")).hexdigest()
        target = fix_dir / f"{digest}.json"
        target.write_text(
            json.dumps({"notes": notes, "parsed": parsed}, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        written.append(target)
    return written


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for dataset generation script."""
    parser = argparse.ArgumentParser(description="Generate ATLAS committed datasets")
    parser.add_argument(
        "--variant", choices=["all", "sample", "oos", "llm", "scale"], default="all"
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--oos-seed", type=int, default=7777)
    args = parser.parse_args(argv)

    if args.variant in ("all", "sample"):
        inst_p, cli_p = generate_synthetic_and_sample(master_seed=args.seed)
        print(f"Generated sample/synthetic: {inst_p}, {cli_p}")
    if args.variant in ("all", "oos"):
        inst_p, cli_p = generate_oos(seed=args.oos_seed)
        print(f"Generated OOS: {inst_p}, {cli_p}")
    if args.variant == "scale":
        inst_p, cli_p = generate_scale(master_seed=args.seed)
        print(f"Generated 10x scale set: {inst_p}, {cli_p}")
    if args.variant in ("all", "llm"):
        paths = generate_llm_fixtures()
        print(f"Generated {len(paths)} recorded LLM fixtures")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
