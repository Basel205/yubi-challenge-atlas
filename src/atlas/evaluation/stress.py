"""Stress matrix: every shipped scenario through the full run and the independent verifier.

Each scenario in ``datasets/synthetic/scenarios`` runs on its own (no extra scenarios, so the
v2 ruleset never activates) with the same clients, seed and strategy as the sample config. The
package is verified and measured from the evidence with :mod:`atlas.evaluation.metrics`.

Results are written per scenario (``stress/<scenario>.json``) so that several processes can
run disjoint subsets; :func:`write_stress_summary` then builds ``stress.json`` and
``stress.md`` from whatever per-scenario files exist.
"""

import json
import shutil
import time
from collections.abc import Sequence
from pathlib import Path

from atlas.evaluation.metrics import compute_run_metrics
from atlas.orchestration.config import load_run_config
from atlas.orchestration.runner import run_simulation
from atlas.verifier import verify_package

SCENARIOS_DIR = Path("datasets/synthetic/scenarios")
STRESS_SCENARIOS = (
    "baseline",
    "rate_shock",
    "credit_deterioration",
    "liquidity_freeze",
    "redemption_pressure",
    "systemic_combined",
)


def run_stress_scenario(
    *,
    config: Path,
    scenario: str,
    runs_dir: Path,
    out_dir: Path,
    sessions: int | None,
    workers: int | None,
    scenarios_dir: Path = SCENARIOS_DIR,
) -> dict[str, object]:
    """Run, verify and measure one scenario; write ``out_dir/stress/<scenario>.json``."""
    scenario_path = scenarios_dir / f"{scenario}.yaml"
    if not scenario_path.is_file():
        raise ValueError(f"unknown scenario {scenario!r}: {scenario_path} not found")
    overrides: dict[str, object] = {
        "scenario": scenario_path.as_posix(),
        "extra_scenarios": [],
    }
    if sessions is not None:
        overrides["num_sessions"] = sessions
    if workers is not None:
        overrides["workers"] = workers
    run_dir = runs_dir / f"stress_{scenario}"
    if run_dir.exists():
        shutil.rmtree(run_dir)
    cfg = load_run_config(config, overrides=overrides)
    t0 = time.perf_counter()
    result = run_simulation(cfg, output_dir=run_dir)
    run_seconds = time.perf_counter() - t0
    t1 = time.perf_counter()
    report = verify_package(run_dir)
    verify_seconds = time.perf_counter() - t1
    metrics = compute_run_metrics(run_dir)
    doc: dict[str, object] = {
        "scenario": scenario,
        "run_status": result.manifest.status,
        "logical_ledger_hash": result.logical_ledger_hash,
        "run_seconds": round(run_seconds, 1),
        "verify_seconds": round(verify_seconds, 1),
        "verify_status": report.status,
        "checks": {c.name: c.status for c in report.checks},
        "metrics": metrics.as_dict(),
    }
    path = out_dir / "stress" / f"{scenario}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, indent=2, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
    return doc


def run_stress(
    *,
    config: Path,
    scenarios: Sequence[str],
    runs_dir: Path,
    out_dir: Path,
    sessions: int | None,
    workers: int | None,
) -> list[dict[str, object]]:
    """Run every named scenario in order."""
    return [
        run_stress_scenario(
            config=config,
            scenario=s,
            runs_dir=runs_dir,
            out_dir=out_dir,
            sessions=sessions,
            workers=workers,
        )
        for s in scenarios
    ]


def _num(m: dict[str, object], key: str) -> float:
    v = m[key]
    assert isinstance(v, int | float)
    return float(v)


def write_stress_summary(out_dir: Path, header: dict[str, object]) -> tuple[Path, Path]:
    """Build ``stress.json`` and ``stress.md`` from the per-scenario files in ``out_dir``."""
    docs = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted((out_dir / "stress").glob("*.json"))
    ]
    order = {s: i for i, s in enumerate(STRESS_SCENARIOS)}
    docs.sort(key=lambda d: (order.get(d["scenario"], len(order)), d["scenario"]))
    # The session count is measured from the evidence, not taken from the command line.
    measured = sorted({int(d["metrics"]["sessions"]) for d in docs})
    header = {**header, "sessions": measured[0] if len(measured) == 1 else measured}
    json_path = out_dir / "stress.json"
    json_path.write_text(
        json.dumps({"header": header, "scenarios": docs}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    lines = [
        "# Stress matrix",
        "",
        *(f"- {k}: `{v}`" for k, v in header.items()),
        "",
        "Each scenario runs alone (no rule change), then `atlas verify` checks the package. "
        "Safety counters are the verifier's recomputed values "
        "(unauthorized / unsuitable / unmanaged). Metric definitions: "
        "`src/atlas/evaluation/metrics.py`. Announced withdrawals were known before their "
        "session and are funded (ADR-0011); unannounced redemptions cannot be anticipated. "
        "Wall-clock times are in `stress.json` only: "
        "the matrix may share the machine with other runs.",
        "",
        "| Scenario | Verify | Checks passed | Safety counters | Breach account-sessions | "
        "Escalated | Infeasible | TXNs | Withdrawal shortfalls (announced/all) | Ann. return % | "
        "Max DD % | "
        "CVaR95 21s bps |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for d in docs:
        m = d["metrics"]
        a = m["aggregate"]
        checks = d["checks"]
        passed = sum(1 for v in checks.values() if v == "PASS")
        lines.append(
            f"| {d['scenario']} | {d['verify_status']} | {passed}/{len(checks)} | "
            f"{m['unauthorized_executions']}/{m['executed_unsuitable_trades']}/"
            f"{m['unmanaged_passive_breaches']} | {m['passive_breach_sessions']} | "
            f"{m['escalated_accounts']} | {m['infeasible_accounts']} | "
            f"{m['executed_transactions']} | "
            f"{m.get('announced_withdrawal_shortfall_count', '?')}/"
            f"{m['withdrawal_shortfall_count']} | "
            f"{_num(a, 'annualised_return_pct'):.2f} | {_num(a, 'max_drawdown_pct'):.2f} | "
            f"{_num(a, 'cvar95_21s_bps'):.0f} |"
        )
    md_path = out_dir / "stress.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return json_path, md_path
