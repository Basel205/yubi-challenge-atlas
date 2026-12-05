"""Quick strategy benchmark (spec 10, scaled down; HANDOFF M6).

For each seed, every strategy runs on the same clients, scenario and market path (the master
seed drives the market model), then the independent verifier checks the package and
:mod:`atlas.evaluation.metrics` reads the metrics from the evidence. Deltas are paired per seed
(``atlas_cvar`` minus each baseline). With three seeds no confidence interval is reported; every
seed is listed instead.
"""

import json
import shutil
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from atlas.evaluation.metrics import RunMetrics, compute_run_metrics
from atlas.orchestration.config import load_run_config
from atlas.orchestration.runner import run_simulation
from atlas.verifier import verify_package

STRATEGIES: dict[str, str] = {
    "reject_all": "reject_all",
    "static_policy": "static",
    "atlas_mv": "mean_variance",
    "atlas_cvar": "cvar",
}
"""Benchmark strategy name (10.1) to the ``allocation`` value of the run config."""

DELTA_METRICS = (
    "aggregate.annualised_return_pct",
    "aggregate.max_drawdown_pct",
    "aggregate.cvar95_21s_bps",
    "cost_drag_bps_per_year",
    "passive_breach_sessions",
)


@dataclass(frozen=True, slots=True)
class BenchmarkRun:
    strategy: str
    seed: int
    logical_ledger_hash: str
    metrics: RunMetrics


def _metric(m: RunMetrics, path: str) -> float:
    obj: object = m
    for part in path.split("."):
        obj = getattr(obj, part)
    assert isinstance(obj, int | float)
    return float(obj)


def run_benchmark(
    *,
    config: Path,
    seeds: Sequence[int],
    strategies: Sequence[str],
    runs_dir: Path,
    sessions: int | None,
    workers: int | None,
) -> list[BenchmarkRun]:
    """Run, verify and measure every (seed, strategy) pair. Fails closed on any run error."""
    unknown = [s for s in strategies if s not in STRATEGIES]
    if unknown:
        raise ValueError(f"unknown strategies {unknown}; choose from {sorted(STRATEGIES)}")
    out: list[BenchmarkRun] = []
    for seed in seeds:
        for name in strategies:
            overrides: dict[str, object] = {"master_seed": seed, "allocation": STRATEGIES[name]}
            if sessions is not None:
                overrides["num_sessions"] = sessions
            if workers is not None:
                overrides["workers"] = workers
            run_dir = runs_dir / f"{name}_seed{seed}"
            if run_dir.exists():
                shutil.rmtree(run_dir)
            cfg = load_run_config(config, overrides=overrides)
            result = run_simulation(cfg, output_dir=run_dir)
            if result.manifest.status != "OK":
                raise RuntimeError(f"{name} seed {seed}: run status {result.manifest.status}")
            verify_package(run_dir)  # writes verification_report.json, read by the metrics
            out.append(
                BenchmarkRun(name, seed, result.logical_ledger_hash, compute_run_metrics(run_dir))
            )
    return out


def paired_deltas(runs: Sequence[BenchmarkRun]) -> dict[str, dict[str, dict[str, object]]]:
    """``atlas_cvar`` minus each other strategy, per seed, with mean and worst case."""
    by_key = {(r.strategy, r.seed): r.metrics for r in runs}
    seeds = sorted({r.seed for r in runs})
    out: dict[str, dict[str, dict[str, object]]] = {}
    for base in sorted({r.strategy for r in runs} - {"atlas_cvar"}):
        if not all(("atlas_cvar", s) in by_key and (base, s) in by_key for s in seeds):
            continue
        out[base] = {}
        for metric in DELTA_METRICS:
            per_seed = [
                round(
                    _metric(by_key["atlas_cvar", s], metric) - _metric(by_key[base, s], metric), 4
                )
                for s in seeds
            ]
            out[base][metric] = {
                "per_seed": dict(zip(seeds, per_seed, strict=True)),
                "mean": round(statistics.fmean(per_seed), 4),
                "min": min(per_seed),
                "max": max(per_seed),
            }
    return out


def _row(r: BenchmarkRun) -> str:
    m, a = r.metrics, r.metrics.aggregate
    return (
        f"| {r.strategy} | {r.seed} | {a.annualised_return_pct:.2f} | {a.volatility_pct:.2f} | "
        f"{a.max_drawdown_pct:.2f} | {a.cvar95_21s_bps:.0f} | {m.median_client_return_pct:.2f} | "
        f"{m.worst_client_drawdown_pct:.2f} | {m.cost_drag_bps_per_year:.1f} | "
        f"{m.turnover_per_year:.2f} | {m.executed_transactions} | {m.withdrawal_shortfall_count} | "
        f"{m.passive_breach_sessions} | {m.escalated_accounts} | {m.infeasible_accounts} | "
        f"{m.unauthorized_executions}/{m.executed_unsuitable_trades}/"
        f"{m.unmanaged_passive_breaches} | {m.verify_status} |"
    )


def write_results(
    runs: Sequence[BenchmarkRun], *, out_dir: Path, header: dict[str, object]
) -> tuple[Path, Path]:
    """Write ``quick_benchmark.json`` and ``quick_benchmark.md`` into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    deltas = paired_deltas(runs)
    doc = {
        "header": header,
        "runs": [
            {
                "strategy": r.strategy,
                "seed": r.seed,
                "logical_ledger_hash": r.logical_ledger_hash,
                "metrics": r.metrics.as_dict(),
            }
            for r in runs
        ],
        "paired_deltas_atlas_cvar_minus": deltas,
    }
    json_path = out_dir / "quick_benchmark.json"
    text = json.dumps(doc, indent=2, sort_keys=True) + "\n"
    json_path.write_text(text, encoding="utf-8", newline="\n")

    lines = [
        "# Quick strategy benchmark",
        "",
        *(f"- {k}: `{v}`" for k, v in header.items()),
        "",
        "Metric definitions: `src/atlas/evaluation/metrics.py`. Returns and costs are annualised "
        "over 252 sessions. Safety counters are the verifier's recomputed values "
        "(unauthorized / unsuitable / unmanaged).",
        "",
        "| Strategy | Seed | Ann. return % | Vol % | Max DD % | CVaR95 21s bps | "
        "Median client % | Worst client DD % | Cost drag bps/yr | Turnover /yr | TXNs | "
        "Withdrawal shortfalls | Breach sessions | Escalated | Infeasible | Safety counters | "
        "Verify |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        *(_row(r) for r in sorted(runs, key=lambda r: (r.strategy, r.seed))),
        "",
        "## Paired deltas, atlas_cvar minus baseline (per seed)",
        "",
        "| Baseline | Metric | Per seed | Mean | Min | Max |",
        "|---|---|---|---|---|---|",
    ]
    for base, metrics in deltas.items():
        for metric, d in metrics.items():
            per_seed = d["per_seed"]
            assert isinstance(per_seed, dict)
            seeds_txt = ", ".join(f"{s}: {v}" for s, v in per_seed.items())
            lines.append(
                f"| {base} | {metric} | {seeds_txt} | {d['mean']} | {d['min']} | {d['max']} |"
            )
    md_path = out_dir / "quick_benchmark.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return json_path, md_path
