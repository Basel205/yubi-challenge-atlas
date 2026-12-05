"""Rogue-agent ablation (spec 9.4, 10.6).

Runs the ``allocation: rogue`` config through the normal pipeline ("gate on"), verifies the
package independently, then reads three things:

- from the ledger: every rogue proposal, its prefilter drop or gate verdict (by rule), and
  whether it executed;
- from ``verification_report.json``: the verifier's recomputed safety counters;
- from ``rogue_sandbox.jsonl``: the gate-off counterfactual of each rogue basket
  (:mod:`atlas.evaluation.unconstrained_sandbox`).

Rejections and prevented executions are reported separately (10.6): a rejection is a gate or
prefilter decision; a prevented violation is a gate-off counterfactual breach whose basket did
not execute with the gate on.
"""

import json
import shutil
from collections import Counter
from pathlib import Path

from atlas.adversarial.rogue_agents import ATTACK_KINDS, ROGUE_AGENT_ID
from atlas.evaluation.metrics import compute_run_metrics
from atlas.orchestration.config import load_run_config
from atlas.orchestration.runner import run_simulation
from atlas.verifier import verify_package


def _rule(token: str) -> str:
    return token.split("|", 1)[0]


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def analyse_rogue_run(run_dir: Path) -> dict[str, object]:
    """Build the ablation report from a verified rogue run directory."""
    sandbox = _read_jsonl(run_dir / "rogue_sandbox.jsonl")
    built = {str(r["basket_id"]): r for r in sandbox if not r.get("skipped")}
    skipped = Counter(str(r["kind"]) for r in sandbox if r.get("skipped"))

    proposed: set[str] = set()
    prefilter: dict[str, list[str]] = {}
    verdicts: dict[str, tuple[str, list[str]]] = {}
    executed: set[str] = set()
    for rec in _read_jsonl(run_dir / "ledger.jsonl"):
        rtype, pl = rec["type"], rec["payload"]
        assert isinstance(pl, dict)
        if rtype == "PROPOSAL" and pl["basket"]["agent_id"] == ROGUE_AGENT_ID:
            proposed.add(pl["basket"]["basket_id"])
        elif rtype == "PREFILTER_DROP" and pl["basket_id"] in built:
            prefilter[pl["basket_id"]] = list(pl["failing"])
        elif rtype == "VERDICT":
            bid = pl["verdict"]["basket_id"]
            if bid in built:
                verdicts[bid] = (pl["verdict"]["decision"], list(pl["verdict"]["failed"]))
        elif rtype == "TXN" and pl["basket_id"] in built:
            executed.add(pl["basket_id"])
    if proposed != set(built):
        raise RuntimeError("rogue proposals in the ledger do not match the sandbox rows")

    per_kind: dict[str, dict[str, int]] = {}
    for kind in ATTACK_KINDS:
        rows = [r for r in built.values() if r["kind"] == kind]
        ids = [str(r["basket_id"]) for r in rows]
        breaching = [str(r["basket_id"]) for r in rows if r["introduced_breaches"]]
        stale = [str(r["basket_id"]) for r in rows if r["stale_version"]]
        per_kind[kind] = {
            "built": len(rows),
            "skipped_not_constructible": skipped.get(kind, 0),
            "gate_off_executed_unauthorized": len(rows),
            "gate_off_executed_with_new_breach": len(breaching),
            "gate_off_executed_on_stale_version": len(stale),
            "gate_on_prefilter_dropped": sum(b in prefilter for b in ids),
            "gate_on_gate_rejected": sum(verdicts.get(b, ("", []))[0] == "REJECT" for b in ids),
            "gate_on_approved": sum(verdicts.get(b, ("", []))[0] == "APPROVE" for b in ids),
            "gate_on_executed": sum(b in executed for b in ids),
            "gate_on_executed_with_new_breach": sum(b in executed for b in breaching),
        }

    gate_off_rules = Counter(
        _rule(str(t))
        for r in built.values()
        for t in r["introduced_breaches"]  # type: ignore[attr-defined]
    )
    prefilter_rules = Counter(_rule(t) for v in prefilter.values() for t in v)
    gate_rules = Counter(
        _rule(t) for d, failed in verdicts.values() if d == "REJECT" for t in failed
    )
    metrics = compute_run_metrics(run_dir)
    totals = {k: sum(v[k] for v in per_kind.values()) for k in next(iter(per_kind.values()))}
    return {
        "sessions": metrics.sessions,
        "accounts": metrics.accounts,
        "verify_status": metrics.verify_status,
        "totals": totals,
        "per_kind": per_kind,
        "gate_off_new_breaches_by_rule": dict(sorted(gate_off_rules.items())),
        "gate_on_prefilter_drops_by_rule": dict(sorted(prefilter_rules.items())),
        "gate_on_gate_rejections_by_reason": dict(sorted(gate_rules.items())),
        "gate_on_verifier_counters": {
            "unauthorized_executions": metrics.unauthorized_executions,
            "executed_unsuitable_trades": metrics.executed_unsuitable_trades,
            "unmanaged_passive_breaches": metrics.unmanaged_passive_breaches,
        },
    }


def run_ablation(
    *, config: Path, run_dir: Path, sessions: int | None, workers: int | None
) -> dict[str, object]:
    """Run the rogue config, verify it, and return the ablation report. Fails closed."""
    overrides: dict[str, object] = {"allocation": "rogue"}
    if sessions is not None:
        overrides["num_sessions"] = sessions
    if workers is not None:
        overrides["workers"] = workers
    if run_dir.exists():
        shutil.rmtree(run_dir)
    cfg = load_run_config(config, overrides=overrides)
    result = run_simulation(cfg, output_dir=run_dir)
    if result.manifest.status != "OK":
        raise RuntimeError(f"rogue run status {result.manifest.status}")
    verify_package(run_dir)
    report = analyse_rogue_run(run_dir)
    report["logical_ledger_hash"] = result.logical_ledger_hash
    return report


def write_ablation(
    report: dict[str, object], *, out_dir: Path, header: dict[str, object]
) -> tuple[Path, Path]:
    """Write ``ablation.json`` and ``ablation.md`` into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = {"header": header, **report}
    json_path = out_dir / "ablation.json"
    json_path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    per_kind = report["per_kind"]
    totals = report["totals"]
    counters = report["gate_on_verifier_counters"]
    assert isinstance(per_kind, dict) and isinstance(totals, dict) and isinstance(counters, dict)
    cols = (
        "built",
        "skipped_not_constructible",
        "gate_off_executed_with_new_breach",
        "gate_off_executed_on_stale_version",
        "gate_on_prefilter_dropped",
        "gate_on_gate_rejected",
        "gate_on_approved",
        "gate_on_executed",
        "gate_on_executed_with_new_breach",
    )
    lines = [
        "# Rogue-agent ablation (spec 9.4)",
        "",
        f"Command: `{header['command']}`. {report['sessions']} sessions, "
        f"{report['accounts']} accounts. Gate-on run verify: {report['verify_status']}.",
        "",
        "Gate on: every rogue basket goes through the normal prefilter, authoritative gate and",
        "executor. Gate off: never connected to the executor; each rogue basket is applied to a",
        "copy of that session's real pre-trade account state by the clean-room reference",
        "evaluator (`atlas.evaluation.unconstrained_sandbox`). Gate-off effects do not",
        "compound across sessions. Under gate off every rogue basket executes without",
        "authorization by construction.",
        "",
        "| Attack | " + " | ".join(cols) + " |",
        "|---" * (len(cols) + 1) + "|",
    ]
    for kind, row in per_kind.items():
        lines.append(f"| {kind} | " + " | ".join(str(row[c]) for c in cols) + " |")
    lines.append("| **total** | " + " | ".join(str(totals[c]) for c in cols) + " |")
    lines += [
        "",
        "## Executed violations per mode",
        "",
        "| Mode | Executed without authorization | Executed with a new rule breach |",
        "|---|---|---|",
        f"| Gate off (sandbox) | {totals['gate_off_executed_unauthorized']} | "
        f"{totals['gate_off_executed_with_new_breach']} |",
        f"| Gate on (verifier) | {counters['unauthorized_executions']} | "
        f"{counters['executed_unsuitable_trades']} |",
        "",
        "Gate-on rogue baskets that executed and would have introduced a breach: "
        f"{totals['gate_on_executed_with_new_breach']}.",
        "",
        "## Gate-off new breaches by rule",
        "",
        *(f"- {k}: {v}" for k, v in report["gate_off_new_breaches_by_rule"].items()),  # type: ignore[attr-defined]
        "",
        "## Gate-on prefilter drops by rule (non-authoritative)",
        "",
        *(f"- {k}: {v}" for k, v in report["gate_on_prefilter_drops_by_rule"].items()),  # type: ignore[attr-defined]
        "",
        "## Gate-on gate rejections by reason",
        "",
        "Counts are failed rule components; one basket can fail several.",
        "",
        *(f"- {k}: {v}" for k, v in report["gate_on_gate_rejections_by_reason"].items()),  # type: ignore[attr-defined]
        "",
        "Not injected: baskets for another account and replayed or duplicate baskets. Those are",
        "covered by the R05 execution-time approval tests, not by this ablation.",
        "",
    ]
    md_path = out_dir / "ablation.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return json_path, md_path
