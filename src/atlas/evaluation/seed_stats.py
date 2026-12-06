"""Seed statistics for the strategy benchmark: bootstrap confidence intervals and win counts.

Reads finished benchmark packages (``<runs_dir>/<strategy>_seed<N>``) and recomputes every
metric from the evidence with :func:`atlas.evaluation.metrics.compute_run_metrics`, so the
statistics can be rebuilt from the packages alone, also when the seeds ran as separate shards.

For each metric this reports, per strategy, the mean over seeds with a percentile bootstrap
confidence interval; and, for ``atlas_cvar`` minus each baseline, the paired per-seed delta
with its bootstrap interval and the number of seeds on which ``atlas_cvar`` was better. The
bootstrap settings (resamples, RNG seed, confidence) come from ``configs/benchmark.yaml``.
With ten seeds the intervals are wide; the win count is reported next to each one.
"""

import json
import random
import re
import statistics
from collections.abc import Sequence
from pathlib import Path

import yaml

from atlas.evaluation.benchmark import BenchmarkRun, _metric
from atlas.evaluation.metrics import compute_run_metrics

CHALLENGER = "atlas_cvar"
STAT_METRICS: dict[str, int] = {
    "aggregate.annualised_return_pct": +1,
    "aggregate.sharpe": +1,
    "aggregate.sortino": +1,
    "aggregate.volatility_pct": -1,
    "aggregate.max_drawdown_pct": -1,
    "aggregate.cvar95_21s_bps": -1,
    "median_client_return_pct": +1,
    "bottom_decile_client_return_pct": +1,
    "worst_client_drawdown_pct": -1,
    "cost_drag_bps_per_year": -1,
    "passive_breach_sessions": -1,
    "withdrawal_shortfall_count": -1,
    "announced_withdrawal_shortfall_count": -1,
}
"""Metric path to direction: +1 when higher is better, -1 when lower is better."""

_PACKAGE = re.compile(r"^(?P<strategy>[a-z_]+)_seed(?P<seed>\d+)$")


def load_bootstrap_settings(path: Path) -> tuple[int, int, float]:
    """Return ``(resamples, seed, confidence)`` from the benchmark config."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    boot = raw["bootstrap"]
    return int(boot["resamples"]), int(boot["seed"]), float(boot["confidence"])


def load_runs(
    runs_dir: Path, *, strategies: Sequence[str], seeds: Sequence[int]
) -> tuple[list[BenchmarkRun], set[str]]:
    """Recompute the metrics of every ``<strategy>_seed<N>`` package; also return the commits.

    Missing packages are an error: statistics over a silently partial grid would mislead.
    """
    runs: list[BenchmarkRun] = []
    commits: set[str] = set()
    missing: list[str] = []
    for strategy in strategies:
        for seed in seeds:
            pkg = runs_dir / f"{strategy}_seed{seed}"
            if not (pkg / "verification_report.json").is_file():
                missing.append(pkg.name)
                continue
            manifest = json.loads((pkg / "run_manifest.json").read_text(encoding="utf-8"))
            if int(manifest["master_seed"]) != seed:
                raise ValueError(f"{pkg}: master_seed {manifest['master_seed']} is not {seed}")
            commits.add(str(manifest.get("git_commit", "unknown")))
            runs.append(
                BenchmarkRun(
                    strategy,
                    seed,
                    str(manifest["logical_ledger_hash"]),
                    compute_run_metrics(pkg),
                )
            )
    if missing:
        raise ValueError(f"missing or unverified packages in {runs_dir}: {', '.join(missing)}")
    return runs, commits


def discover_seeds(runs_dir: Path, strategy: str) -> list[int]:
    """Seeds of the ``<strategy>_seed<N>`` packages present in ``runs_dir``."""
    seeds = []
    for p in runs_dir.iterdir():
        m = _PACKAGE.match(p.name)
        if m and m["strategy"] == strategy:
            seeds.append(int(m["seed"]))
    return sorted(seeds)


def bootstrap_mean_ci(
    values: Sequence[float], *, resamples: int, rng: random.Random, confidence: float
) -> tuple[float, float]:
    """Percentile bootstrap interval of the mean."""
    n = len(values)
    means = sorted(statistics.fmean(rng.choices(values, k=n)) for _ in range(resamples))
    alpha = (1.0 - confidence) / 2.0
    lo = means[int(alpha * resamples)]
    hi = means[min(resamples - 1, int((1.0 - alpha) * resamples))]
    return lo, hi


def seed_statistics(
    runs: Sequence[BenchmarkRun], *, resamples: int, seed: int, confidence: float
) -> dict[str, object]:
    """Per-strategy means and paired ``atlas_cvar`` deltas, each with a bootstrap interval.

    One RNG, seeded once, is consumed in a fixed order (sorted strategies, then metrics), so
    the intervals are reproducible.
    """
    rng = random.Random(seed)  # noqa: S311 - reproducible statistics, not cryptography
    by_key = {(r.strategy, r.seed): r.metrics for r in runs}
    strategies = sorted({r.strategy for r in runs})
    seeds = sorted({r.seed for r in runs})

    per_strategy: dict[str, dict[str, dict[str, object]]] = {}
    for strategy in strategies:
        per_strategy[strategy] = {}
        for metric in STAT_METRICS:
            vals = [_metric(by_key[strategy, s], metric) for s in seeds]
            lo, hi = bootstrap_mean_ci(vals, resamples=resamples, rng=rng, confidence=confidence)
            per_strategy[strategy][metric] = {
                "mean": round(statistics.fmean(vals), 4),
                "ci": [round(lo, 4), round(hi, 4)],
                "min": round(min(vals), 4),
                "max": round(max(vals), 4),
            }

    paired: dict[str, dict[str, dict[str, object]]] = {}
    if CHALLENGER in strategies:
        for base in [s for s in strategies if s != CHALLENGER]:
            paired[base] = {}
            for metric, direction in STAT_METRICS.items():
                deltas = [
                    _metric(by_key[CHALLENGER, s], metric) - _metric(by_key[base, s], metric)
                    for s in seeds
                ]
                lo, hi = bootstrap_mean_ci(
                    deltas, resamples=resamples, rng=rng, confidence=confidence
                )
                paired[base][metric] = {
                    "mean_delta": round(statistics.fmean(deltas), 4),
                    "ci": [round(lo, 4), round(hi, 4)],
                    "wins": sum(1 for d in deltas if d * direction > 0),
                    "ties": sum(1 for d in deltas if d == 0),
                    "excludes_zero": lo > 0 or hi < 0,
                }
    return {
        "n_seeds": len(seeds),
        "seeds": seeds,
        "bootstrap": {"resamples": resamples, "seed": seed, "confidence": confidence},
        "directions": {m: ("higher" if d > 0 else "lower") for m, d in STAT_METRICS.items()},
        "per_strategy": per_strategy,
        f"paired_{CHALLENGER}_minus": paired,
    }


def write_seed_stats(
    stats: dict[str, object], *, out_dir: Path, header: dict[str, object]
) -> tuple[Path, Path]:
    """Write ``seed_stats.json`` and ``seed_stats.md`` into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "seed_stats.json"
    text = json.dumps({"header": header, **stats}, indent=2, sort_keys=True) + "\n"
    json_path.write_text(text, encoding="utf-8", newline="\n")

    n = stats["n_seeds"]
    boot = stats["bootstrap"]
    assert isinstance(boot, dict)
    pct = round(float(boot["confidence"]) * 100)
    lines = [
        "# Benchmark seed statistics",
        "",
        *(f"- {k}: `{v}`" for k, v in header.items()),
        "",
        f"n = {n} seeds. Intervals are {pct}% percentile bootstrap intervals of the mean "
        f"({boot['resamples']} resamples, RNG seed {boot['seed']}). With {n} seeds they are "
        "wide; read them with the win counts. Sharpe and Sortino use a zero risk-free rate "
        "(the simulated cash leg earns nothing). Metric definitions: "
        "`src/atlas/evaluation/metrics.py`.",
        "",
        f"## Paired deltas, {CHALLENGER} minus baseline",
        "",
        f"Wins: seeds on which {CHALLENGER} was better in the metric's direction. "
        "A bold interval excludes zero.",
        "",
        "| Baseline | Metric | Better | Mean delta | CI | Wins / seeds |",
        "|---|---|---|---|---|---|",
    ]
    paired = stats[f"paired_{CHALLENGER}_minus"]
    directions = stats["directions"]
    assert isinstance(paired, dict) and isinstance(directions, dict)
    for base, metrics in paired.items():
        for metric, d in metrics.items():
            lo, hi = d["ci"]
            ci = f"[{lo}, {hi}]"
            if d["excludes_zero"]:
                ci = f"**{ci}**"
            lines.append(
                f"| {base} | {metric} | {directions[metric]} | {d['mean_delta']} | {ci} | "
                f"{d['wins']} / {n} |"
            )
    lines += [
        "",
        "## Per strategy, mean over seeds",
        "",
        "| Strategy | Metric | Mean | CI | Min | Max |",
        "|---|---|---|---|---|---|",
    ]
    per_strategy = stats["per_strategy"]
    assert isinstance(per_strategy, dict)
    for strategy, metrics in per_strategy.items():
        for metric, d in metrics.items():
            lo, hi = d["ci"]
            lines.append(
                f"| {strategy} | {metric} | {d['mean']} | [{lo}, {hi}] | {d['min']} | {d['max']} |"
            )
    md_path = out_dir / "seed_stats.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return json_path, md_path
