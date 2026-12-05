"""Collect the data shown in ``report.html`` from an evidence package, and nothing else.

Every number in the report comes from the files of one package: ``summary.json``,
``run_manifest.json``, ``verification_report.json``, ``config.json``, ``initial_state.json``,
``rules.json``, ``client_results.json``, ``trade_history.jsonl``, ``compliance_events.jsonl``,
``cases.jsonl``, ``external_events.jsonl`` and the ledger. The ledger is scanned line by line
and only ``VALUATION``, ``SWEEP`` records with failing or unknown components,
``RULESET_ACTIVATED``, ``SESSION_OPEN`` and client cash-flow ``EVENT_APPLIED`` records are
parsed. Client flows use the amount actually applied (``applied_paise``), not the amount asked.
"""

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

_PAISE_PER_RUPEE = 100
_FLOW_SIGN = {"CLIENT_DEPOSIT": 1, "CLIENT_WITHDRAWAL": -1}


def _read_json(path: Path, default: Any = None) -> Any:  # noqa: ANN401 - parsed JSON
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _rupees(paise: int) -> int:
    return round(paise / _PAISE_PER_RUPEE)


def _scan_ledger(path: Path, num_sessions: int) -> dict[str, Any]:
    nav: dict[str, list[int | None]] = defaultdict(lambda: [None] * num_sessions)
    last_positions: dict[str, list[dict[str, Any]]] = {}
    breach_keys: dict[str, dict[int, list[str]]] = defaultdict(dict)
    activations: list[dict[str, Any]] = []
    dates: dict[int, str] = {}
    flows: dict[str, list[int]] = defaultdict(lambda: [0] * num_sessions)
    invested = [0] * num_sessions
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if '"type":"VALUATION"' in line:
                rec = json.loads(line)
                p, s = rec["payload"], rec["session"]
                if 0 <= s < num_sessions:
                    nav[p["account_id"]][s] = _rupees(p["nav_paise"])
                    invested[s] += int(p["holdings_value_paise"]) + int(p["receivables_paise"])
                last_positions[p["account_id"]] = p["positions"]
            elif '"type":"SWEEP"' in line and not (
                '"failing":[]' in line and '"unknown":[]' in line
            ):
                rec = json.loads(line)
                p = rec["payload"]
                keys = [*p["failing"], *(f"{k} (unknown)" for k in p["unknown"])]
                if keys:
                    breach_keys[p["account_id"]][rec["session"]] = keys
            elif '"type":"RULESET_ACTIVATED"' in line:
                rec = json.loads(line)
                activations.append(
                    {
                        "session": rec["session"],
                        "version": rec["payload"]["version"],
                        "baseline_changes": len(rec["payload"]["baseline_changes"]),
                    }
                )
            elif '"type":"EVENT_APPLIED"' in line and '"type":"CLIENT_' in line:
                rec = json.loads(line)
                p, s = rec["payload"], rec["session"]
                sign = _FLOW_SIGN.get(p["event"]["type"], 0)
                if sign and 0 <= s < num_sessions and p.get("applied_paise"):
                    flows[p["account_id"]][s] += sign * _rupees(int(p["applied_paise"]))
            elif '"type":"SESSION_OPEN"' in line:
                rec = json.loads(line)
                dates[rec["session"]] = rec["payload"]["date"]
    return {
        "nav": nav,
        "positions": last_positions,
        "breach_keys": breach_keys,
        "activations": activations,
        "dates": dates,
        "flows": flows,
        "invested_paise": invested,
    }


def _episodes(sessions: dict[int, list[str]]) -> list[dict[str, Any]]:
    """Group consecutive breach sessions of one account into episodes."""
    out: list[dict[str, Any]] = []
    for s in sorted(sessions):
        keys = sessions[s]
        if out and out[-1]["end"] == s - 1:
            out[-1]["end"] = s
            out[-1]["keys"] = sorted(set(out[-1]["keys"]) | set(keys))
        else:
            out.append({"start": s, "end": s, "keys": sorted(keys)})
    return out


def _state_segments(transitions: list[dict[str, Any]], num_sessions: int) -> list[list[Any]]:
    """[[start, end, state], ...] covering every session; same-session moves keep the last."""
    by_session: dict[int, str] = {}
    first_from = transitions[0]["from_state"] if transitions else "COMPLIANT"
    for t in transitions:
        by_session[int(t["session"])] = str(t["to_state"])
    segs: list[list[Any]] = []
    state = first_from
    start = 0
    for s in range(num_sessions):
        new = by_session.get(s, state)
        if new != state:
            if s > start:
                segs.append([start, s - 1, state])
            start, state = s, new
    segs.append([start, num_sessions - 1, state])
    return segs


_PROFILE_FIELDS = (
    "max_issuer_bps",
    "max_sector_bps",
    "max_instrument_bps",
    "min_rating_ord",
    "max_tenor_months",
    "max_duration_milli",
    "min_liquid_bps",
    "cvar_limit_bps",
    "cure_window_sessions",
)


def collect(root: Path) -> dict[str, Any]:
    """Return the JSON-serialisable data model for the report."""
    summary = _read_json(root / "summary.json", {})
    manifest = _read_json(root / "run_manifest.json", {})
    verification = _read_json(
        root / "verification_report.json", {"status": "NOT_RUN", "checks": []}
    )
    config = _read_json(root / "config.json", {})
    initial = _read_json(root / "initial_state.json", {})
    rules = _read_json(root / "rules.json", {"versions": {}})
    client_results = _read_json(root / "client_results.json", [])
    num_sessions = int(manifest.get("num_sessions") or config.get("num_sessions") or 0)

    scan = _scan_ledger(root / "ledger.jsonl", num_sessions)
    trades = _read_jsonl(root / "trade_history.jsonl")
    transitions = _read_jsonl(root / "compliance_events.jsonl")
    cases = _read_jsonl(root / "cases.jsonl")
    events = _read_jsonl(root / "external_events.jsonl")

    rule_names: dict[str, str] = {}
    for body in rules.get("versions", {}).values():
        for r in body.get("rules", []):
            rule_names[str(r["id"])] = str(r.get("name", r["id"])).replace("_", " ")

    sessions = list(range(num_sessions))
    dates = [scan["dates"].get(s, "") for s in sessions]
    accounts = sorted(scan["nav"])
    total_nav = [sum(v for a in accounts if (v := scan["nav"][a][s]) is not None) for s in sessions]
    net_flow = [sum(f[s] for f in scan["flows"].values()) for s in sessions]
    invested: list[int] = []
    running = total_nav[0] - net_flow[0] if total_nav else 0
    for s in sessions:
        running += net_flow[s]
        invested.append(running)
    breached = [0] * num_sessions
    rule_counter: Counter[str] = Counter()
    for acct, per_session in scan["breach_keys"].items():
        del acct
        for s, keys in per_session.items():
            if 0 <= s < num_sessions:
                breached[s] += 1
            for k in keys:
                rule_counter[k.split("|")[0].split(" ")[0]] += 1

    profiles = {str(c["client_id"]): c for c in initial.get("clients", [])}
    results = {str(c["client_id"]): c for c in client_results}
    trades_by: dict[str, list[list[Any]]] = defaultdict(list)
    turnover: Counter[str] = Counter()
    for t in trades:
        trades_by[t["account_id"]].append(
            [
                t["session"],
                t["side"],
                t["instrument_id"],
                t["quantity"],
                t["exec_price"],
                _rupees(t["net_paise"]),
                _rupees(t["fee_paise"]),
                t["basket_id"],
            ]
        )
        turnover[t["account_id"]] += _rupees(t["gross_paise"])
    trans_by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for t in transitions:
        if t.get("event_kind") == "STATE_TRANSITION":
            trans_by[t["account_id"]].append(t)
    cases_by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in cases:
        cases_by[c["account_id"]].append(
            {
                "id": c["case_id"],
                "type": c["type"],
                "opened": c["opened_session"],
                "status": c["status"],
                "components": c.get("components", []),
                "notes": c.get("evidence", {}).get("notes", []),
            }
        )
    events_by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    market_events: list[dict[str, Any]] = []
    for e in events:
        row = {
            "session": e["event_session"],
            "type": e["type"],
            "instrument": e.get("instrument_id"),
            "amount": _rupees(e["payload"]["amount_paise"])
            if isinstance(e.get("payload"), dict) and "amount_paise" in e["payload"]
            else None,
        }
        if e.get("account_id"):
            events_by[e["account_id"]].append(row)
        else:
            market_events.append(row)
    instruments = initial.get("instruments", {}).get("instruments", {})

    clients: list[dict[str, Any]] = []
    detail: dict[str, Any] = {}
    for acct in sorted(set(accounts) | set(profiles)):
        prof = profiles.get(acct, {})
        res = results.get(acct, {})
        nav_series = scan["nav"].get(acct, [None] * num_sessions)
        first = next((v for v in nav_series if v is not None), None)
        last = next((v for v in reversed(nav_series) if v is not None), None)
        episodes = _episodes(scan["breach_keys"].get(acct, {}))
        states = _state_segments(trans_by.get(acct, []), num_sessions)
        acct_flows = scan["flows"].get(acct, [0] * num_sessions)
        inflow = sum(f for f in acct_flows if f > 0)
        outflow = -sum(f for f in acct_flows if f < 0)
        # The session-0 valuation already includes session-0 flows, so the base removes them.
        base = first - acct_flows[0] if first is not None else None
        gain = last - base - (inflow - outflow) if base is not None and last is not None else None
        clients.append(
            {
                "id": acct,
                "archetype": str(prof.get("archetype", "")).replace("_", " ").lower(),
                "tier": prof.get("risk_tier"),
                "nav0": first,
                "nav1": last,
                "inflow": inflow,
                "outflow": outflow,
                "gain": gain,
                "gain_pct": round(100 * gain / (base + inflow), 2)
                if gain is not None and base is not None and base + inflow > 0
                else None,
                "trades": len(trades_by.get(acct, [])),
                "breach": sum(e["end"] - e["start"] + 1 for e in episodes),
                "episodes": len(episodes),
                "cases": len(cases_by.get(acct, [])),
                "final": states[-1][2] if states else "COMPLIANT",
            }
        )
        holdings = sorted(
            (
                [
                    p["instrument_id"],
                    str(instruments.get(p["instrument_id"], {}).get("name", "")),
                    str(instruments.get(p["instrument_id"], {}).get("asset_class", "")),
                    _rupees(p["value_paise"]),
                ]
                for p in scan["positions"].get(acct, [])
            ),
            key=lambda h: -int(h[3]),
        )
        detail[acct] = {
            "nav": nav_series,
            "states": states,
            "episodes": episodes,
            "trades": trades_by.get(acct, []),
            "turnover": turnover.get(acct, 0),
            "cases": cases_by.get(acct, []),
            "events": events_by.get(acct, []),
            "holdings": holdings,
            "notes": prof.get("notes", ""),
            "profile": {k: prof.get(k) for k in _PROFILE_FIELDS},
            "classes": prof.get("permitted_asset_classes", []),
            "cost": _rupees(int((res.get("metrics") or {}).get("cum_cost_paise", 0))),
        }

    checks = verification.get("checks", [])
    return {
        "run": {
            "sessions": num_sessions,
            "accounts": len(clients),
            "first_date": dates[0] if dates else "",
            "last_date": dates[-1] if dates else "",
            "seed": manifest.get("master_seed"),
            "strategy": config.get("allocation"),
            "scenario": config.get("scenario_name"),
            "workers": manifest.get("workers"),
            "commit": manifest.get("git_commit"),
            "logical_hash": manifest.get("logical_ledger_hash"),
            "evidence_hash": manifest.get("evidence_hash"),
            "key_id": manifest.get("key_id"),
            "records": (summary.get("system") or {}).get("ledger_records"),
            "wall_seconds": (summary.get("system") or {}).get("wall_seconds"),
            "status": manifest.get("status"),
        },
        "summary": summary,
        "verification": {
            "status": verification.get("status", "NOT_RUN"),
            "checks": checks,
            "counters": verification.get("recomputed_counters", {}),
            "not_implemented": verification.get("not_implemented", []),
            "records": verification.get("records_checked"),
        },
        "dates": dates,
        "total_nav": total_nav,
        "invested": invested,
        "invested_pct": [
            round(100 * _rupees(v) / total_nav[s], 2) if total_nav[s] > 0 else None
            for s, v in enumerate(scan["invested_paise"])
        ],
        "breached": breached,
        "activations": scan["activations"],
        "market_events": market_events,
        "rules": [
            {"id": rid, "name": rule_names.get(rid, rid), "count": n}
            for rid, n in rule_counter.most_common()
        ],
        "trades_total": len(trades),
        "clients": clients,
        "detail": detail,
    }
