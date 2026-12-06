"""Offline evidence dashboard built from the committed benchmark files.

``dashboard.html`` is one self-contained page: ``dashboard_template.html`` with the contents of
the benchmark result files embedded as JSON. Each file is passed through unchanged; the only
numbers computed here are the headline sums across stress scenarios, and they are ``None``
whenever an input is missing, so a missing file can never show as a zero. The page loads no
network resource; a Content-Security-Policy in the page forbids it.
"""

import json
from importlib.resources import files
from pathlib import Path

_PLACEHOLDER = "/*__ATLAS_DATA__*/"
SAFETY_COUNTERS = (
    "unauthorized_executions",
    "executed_unsuitable_trades",
    "unmanaged_passive_breaches",
)


def _load(path: Path) -> object | None:
    if not path.is_file():
        return None
    doc: object = json.loads(path.read_text(encoding="utf-8"))
    return doc


def _stress(root: Path) -> dict[str, object] | None:
    """``stress.json``, or the per-scenario files when only those exist."""
    doc = _load(root / "stress.json")
    if isinstance(doc, dict):
        return doc
    parts = sorted((root / "stress").glob("*.json")) if (root / "stress").is_dir() else []
    if not parts:
        return None
    return {"header": None, "scenarios": [_load(p) for p in parts]}


def _safety_totals(stress: dict[str, object] | None) -> dict[str, object] | None:
    """Sum the verifier's safety counters over every scenario; ``None`` if any is missing."""
    if stress is None:
        return None
    scenarios = stress.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        return None
    totals: dict[str, int | None] = {}
    for key in SAFETY_COUNTERS:
        total: int | None = 0
        for s in scenarios:
            metrics = s.get("metrics") if isinstance(s, dict) else None
            value = metrics.get(key) if isinstance(metrics, dict) else None
            if not isinstance(value, int) or total is None:
                total = None
            else:
                total += value
        totals[key] = total
    checks_total = 0
    checks_passed = 0
    verified = 0
    for s in scenarios:
        if not isinstance(s, dict):
            continue
        checks = s.get("checks")
        if isinstance(checks, dict):
            checks_total += len(checks)
            checks_passed += sum(1 for v in checks.values() if v == "PASS")
        if s.get("verify_status") == "PASS":
            verified += 1
    return {
        **totals,
        "scenarios": len(scenarios),
        "scenarios_verified": verified,
        "checks_total": checks_total,
        "checks_passed": checks_passed,
    }


def collect_dashboard(results_dir: Path) -> dict[str, object]:
    """Read every benchmark result file in ``results_dir``; a missing file becomes ``None``."""
    root = Path(results_dir)
    stress = _stress(root)
    perf = []
    for p in sorted(root.glob("perf*.json")):
        doc = _load(p)
        if isinstance(doc, dict):
            perf.append({"file": p.name, **doc})
    return {
        "stress": stress,
        "safety": _safety_totals(stress),
        "seed_stats": _load(root / "seed_stats.json"),
        "quick_benchmark": _load(root / "quick_benchmark.json"),
        "ablation": _load(root / "ablation.json"),
        "perf": perf,
    }


def render_dashboard(results_dir: Path | str) -> str:
    """Return the dashboard document for one benchmark results folder."""
    data = collect_dashboard(Path(results_dir))
    template = (
        files("atlas.reporting").joinpath("dashboard_template.html").read_text(encoding="utf-8")
    )
    if template.count(_PLACEHOLDER) != 1:
        raise ValueError("dashboard template must contain the data placeholder exactly once")
    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    # Same escape as report.html: no "<" inside the <script> element, so no "</script".
    payload = payload.replace("<", "\\u003c")
    return template.replace(_PLACEHOLDER, payload)


def write_dashboard(results_dir: Path | str, out_path: Path | str) -> Path:
    """Write the dashboard for ``results_dir`` to ``out_path`` and return the path."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_dashboard(results_dir), encoding="utf-8")
    return out
