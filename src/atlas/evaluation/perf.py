"""Performance benchmark: per-stage latency percentiles, throughput and worker scaling.

The run is timed from outside: for the duration of one run, the main-process entry points of
each stage are wrapped with a timer, then restored. Nothing the run writes changes, so the
logical ledger hash of a timed run equals that of an untimed one; :func:`run_perf` checks
that every worker count produced the same hash.

Stages (main process; the per-account decisions run in the worker pool, so ``decisions`` is the
wall time the main process waits for all accounts of one session):

- ``session``: one whole session (``run_single_session``).
- ``scenario_matrix``: the shared Monte Carlo scenario matrix of the session.
- ``decisions``: optimiser and proposal for every account (worker pool).
- ``gate``: one compliance verdict on one basket (``ComplianceEngine.evaluate_basket``).
- ``execute``: execution of one approved basket (``Executor.execute_batch``).
- ``ledger_append``: one hash-chained ledger append (``append_record`` / ``append_batch``).
"""

import json
import math
import os
import platform
import shutil
import time
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from atlas.compliance.engine import ComplianceEngine
from atlas.execution.executor import Executor
from atlas.ledger.writer import LedgerWriter
from atlas.optimization.scenarios import build_scenario_matrix
from atlas.orchestration import runner as runner_mod
from atlas.orchestration import session as session_mod
from atlas.orchestration.config import load_run_config
from atlas.orchestration.parallel import run_step5_decisions

STAGES = ("session", "scenario_matrix", "decisions", "gate", "execute", "ledger_append")


@contextmanager
def stage_timers() -> Iterator[dict[str, list[float]]]:
    """Wrap each stage's entry point with a timer for the duration of the block."""
    samples: dict[str, list[float]] = defaultdict(list)
    patches: list[tuple[object, str, Callable[..., Any]]] = [
        (runner_mod, "run_single_session", session_mod.run_single_session),
        (session_mod, "build_scenario_matrix", build_scenario_matrix),
        (session_mod, "run_step5_decisions", run_step5_decisions),
        (ComplianceEngine, "evaluate_basket", ComplianceEngine.evaluate_basket),
        (Executor, "execute_batch", Executor.execute_batch),
        (LedgerWriter, "append_record", LedgerWriter.append_record),
        (LedgerWriter, "append_batch", LedgerWriter.append_batch),
    ]
    names = {
        "run_single_session": "session",
        "build_scenario_matrix": "scenario_matrix",
        "run_step5_decisions": "decisions",
        "evaluate_basket": "gate",
        "execute_batch": "execute",
        "append_record": "ledger_append",
        "append_batch": "ledger_append",
    }

    def timed(stage: str, fn: Callable[..., Any]) -> Callable[..., Any]:
        def wrapper(*args: object, **kwargs: object) -> object:
            t0 = time.perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                samples[stage].append(time.perf_counter() - t0)

        return wrapper

    try:
        for owner, attr, original in patches:
            setattr(owner, attr, timed(names[attr], original))
        yield samples
    finally:
        for owner, attr, original in patches:
            setattr(owner, attr, original)


def percentile(values: Sequence[float], q: float) -> float:
    """Nearest-rank percentile (``q`` in 0..100)."""
    s = sorted(values)
    return s[max(0, math.ceil(len(s) * q / 100.0) - 1)]


def summarise(samples: dict[str, list[float]]) -> dict[str, dict[str, float | int]]:
    out: dict[str, dict[str, float | int]] = {}
    for stage in STAGES:
        vals = samples.get(stage, [])
        if not vals:
            continue
        out[stage] = {
            "calls": len(vals),
            "p50_ms": round(percentile(vals, 50) * 1000, 3),
            "p95_ms": round(percentile(vals, 95) * 1000, 3),
            "p99_ms": round(percentile(vals, 99) * 1000, 3),
            "max_ms": round(max(vals) * 1000, 3),
            "total_s": round(sum(vals), 3),
        }
    return out


def run_perf(
    *,
    config: Path,
    worker_counts: Sequence[int],
    sessions: int,
    runs_dir: Path,
) -> dict[str, object]:
    """Time one run per worker count; check the logical ledger hash does not change."""
    rows: list[dict[str, object]] = []
    accounts = 0
    for workers in worker_counts:
        cfg = load_run_config(config, overrides={"workers": workers, "num_sessions": sessions})
        accounts = len(cfg.clients)
        run_dir = runs_dir / f"perf_w{workers}"
        if run_dir.exists():
            shutil.rmtree(run_dir)
        with stage_timers() as samples:
            t0 = time.perf_counter()
            result = runner_mod.run_simulation(cfg, output_dir=run_dir)
            wall = time.perf_counter() - t0
        session_s = sum(samples.get("session", []))
        rows.append(
            {
                "workers": workers,
                "run_status": result.manifest.status,
                "logical_ledger_hash": result.logical_ledger_hash,
                "wall_s": round(wall, 2),
                "session_loop_s": round(session_s, 2),
                "sessions_per_s": round(sessions / session_s, 3) if session_s else 0.0,
                "account_sessions_per_s": round(sessions * accounts / session_s, 1)
                if session_s
                else 0.0,
                "stages": summarise(samples),
            }
        )
    base = rows[0]["session_loop_s"]
    for r in rows:
        loop = r["session_loop_s"]
        assert isinstance(base, float) and isinstance(loop, float)
        r["speedup_vs_first"] = round(base / loop, 2) if loop else 0.0
    hashes = {str(r["logical_ledger_hash"]) for r in rows}
    return {
        "config": config.as_posix(),
        "sessions": sessions,
        "accounts": accounts,
        "cpu_count": os.cpu_count(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "same_hash_for_every_worker_count": len(hashes) == 1,
        "runs": rows,
    }


def write_perf(
    report: dict[str, object], *, out_dir: Path, name: str, header: dict[str, object]
) -> tuple[Path, Path]:
    """Write ``<name>.json`` and ``<name>.md`` into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{name}.json"
    text = json.dumps({"header": header, **report}, indent=2, sort_keys=True) + "\n"
    json_path.write_text(text, encoding="utf-8", newline="\n")
    runs = report["runs"]
    assert isinstance(runs, list)
    lines = [
        f"# Performance: {report['accounts']} accounts x {report['sessions']} sessions",
        "",
        *(f"- {k}: `{v}`" for k, v in header.items()),
        f"- machine: `{report['platform']}`, {report['cpu_count']} logical CPUs, "
        f"Python {report['python']}",
        f"- same logical ledger hash for every worker count: "
        f"**{report['same_hash_for_every_worker_count']}**",
        "",
        "Timed from outside the run (`src/atlas/evaluation/perf.py`); one run per worker count, "
        "so the figures are single measurements on a shared desktop, not averages.",
        "",
        "## Throughput and scaling",
        "",
        "| Workers | Session loop s | Sessions/s | Account-sessions/s | Speed-up | Wall s | "
        "Status |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in runs:
        lines.append(
            f"| {r['workers']} | {r['session_loop_s']} | {r['sessions_per_s']} | "
            f"{r['account_sessions_per_s']} | {r['speedup_vs_first']}x | {r['wall_s']} | "
            f"{r['run_status']} |"
        )
    for r in runs:
        lines += [
            "",
            f"## Stage latency, {r['workers']} worker(s)",
            "",
            "| Stage | Calls | p50 ms | p95 ms | p99 ms | Max ms | Total s | Share of loop |",
            "|---|---|---|---|---|---|---|---|",
        ]
        loop = float(r["session_loop_s"]) or 1.0
        for stage, s in r["stages"].items():
            share = "" if stage == "session" else f"{float(s['total_s']) / loop * 100:.1f}%"
            lines.append(
                f"| {stage} | {s['calls']} | {s['p50_ms']} | {s['p95_ms']} | {s['p99_ms']} | "
                f"{s['max_ms']} | {s['total_s']} | {share} |"
            )
    md_path = out_dir / f"{name}.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return json_path, md_path
