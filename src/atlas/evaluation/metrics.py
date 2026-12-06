"""Benchmark metrics computed from a run's evidence package (spec 10.3, scaled down).

Every number comes from files the run wrote: ``ledger.jsonl`` (``VALUATION``, ``EVENT_APPLIED``,
``TXN``), ``summary.json`` and ``verification_report.json``. Nothing is read from runner
internals, so each metric can be recomputed from a committed evidence package.

Conventions:

- NAV series: ``VALUATION.nav_paise`` per account and session. In each session external events
  are applied before valuation and trades come after it, so ``NAV_t`` includes the session's
  external flow and the costs of trades up to session ``t - 1``.
- External flow ``f_t``: ``CLIENT_DEPOSIT`` applied amount minus ``CLIENT_WITHDRAWAL`` applied
  amount in session ``t``.
- Return (10.3): ``r_t = (NAV_t - NAV_{t-1} - f_t) / (NAV_{t-1} + f_t)``.
- Annualised return: geometric over 252 sessions per year. Volatility: ``stdev(r) * sqrt(252)``.
- Sharpe: ``mean(r) / stdev(r) * sqrt(252)``. Sortino: ``mean(r) / dd(r) * sqrt(252)`` with the
  downside deviation ``dd(r) = sqrt(mean(min(r, 0)^2))``. Both use a zero risk-free rate: the
  simulated cash leg earns nothing, so cash is the zero-return alternative.
- Maximum drawdown: largest fall of the cumulative return index from its running peak.
- CVaR 95%: mean of the worst 5% of overlapping 21-session returns of the index, as a loss in
  basis points (positive = loss).
- Cost: sum of ``TXN`` leg ``fee_paise`` and ``penalty_paise``. Cost drag and turnover are
  annualised against the average aggregate NAV.
- Withdrawal shortfall: a ``CLIENT_WITHDRAWAL`` paid less than requested. *Announced* ones were
  known before their session (``available_session < event_session``), so the decision layer
  could fund them (ADR-0011); unannounced redemptions could not be anticipated.
"""

import json
import math
import statistics
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

SESSIONS_PER_YEAR = 252
CVAR_WINDOW = 21
CVAR_LEVEL = 0.95


@dataclass(frozen=True, slots=True)
class ReturnStats:
    """Return statistics of one NAV series."""

    annualised_return_pct: float
    volatility_pct: float
    max_drawdown_pct: float
    cvar95_21s_bps: float
    sharpe: float
    sortino: float


@dataclass(frozen=True, slots=True)
class RunMetrics:
    """Metrics of one benchmark run (one strategy, one seed)."""

    sessions: int
    accounts: int
    aggregate: ReturnStats
    median_client_return_pct: float
    bottom_decile_client_return_pct: float
    worst_client_drawdown_pct: float
    total_cost_paise: int
    cost_drag_bps_per_year: float
    turnover_per_year: float
    executed_transactions: int
    withdrawal_shortfall_count: int
    withdrawal_shortfall_paise: int
    announced_withdrawal_shortfall_count: int
    passive_breach_sessions: int
    escalated_accounts: int
    infeasible_accounts: int
    rejected_proposals: int
    unauthorized_executions: int
    executed_unsuitable_trades: int
    unmanaged_passive_breaches: int
    verify_status: str

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _returns(navs: list[int], flows: list[int]) -> list[float]:
    out: list[float] = []
    for t in range(1, len(navs)):
        base = navs[t - 1] + flows[t]
        out.append((navs[t] - navs[t - 1] - flows[t]) / base if base > 0 else 0.0)
    return out


def return_stats(navs: list[int], flows: list[int]) -> ReturnStats:
    """Return statistics of a NAV series with external flows (both indexed by session)."""
    rets = _returns(navs, flows)
    index = [1.0]
    for r in rets:
        index.append(index[-1] * (1.0 + r))
    years = len(rets) / SESSIONS_PER_YEAR
    ann = (index[-1] ** (1.0 / years) - 1.0) if years > 0 and index[-1] > 0 else 0.0
    vol = statistics.pstdev(rets) * math.sqrt(SESSIONS_PER_YEAR) if len(rets) > 1 else 0.0
    peak = index[0]
    mdd = 0.0
    for v in index:
        peak = max(peak, v)
        mdd = max(mdd, 1.0 - v / peak)
    window = [index[t] / index[t - CVAR_WINDOW] - 1.0 for t in range(CVAR_WINDOW, len(index))]
    cvar = 0.0
    if window:
        tail = sorted(window)[: max(1, math.ceil(len(window) * (1.0 - CVAR_LEVEL)))]
        cvar = -statistics.fmean(tail) * 10_000
    mean = statistics.fmean(rets) if rets else 0.0
    sd = statistics.pstdev(rets) if len(rets) > 1 else 0.0
    downside = math.sqrt(statistics.fmean([min(r, 0.0) ** 2 for r in rets])) if rets else 0.0
    root = math.sqrt(SESSIONS_PER_YEAR)
    return ReturnStats(
        annualised_return_pct=round(ann * 100, 4),
        volatility_pct=round(vol * 100, 4),
        max_drawdown_pct=round(mdd * 100, 4),
        cvar95_21s_bps=round(cvar, 2),
        sharpe=round(mean / sd * root, 4) if sd > 0 else 0.0,
        sortino=round(mean / downside * root, 4) if downside > 0 else 0.0,
    )


def _percentile_low(values: list[float], q: float) -> float:
    s = sorted(values)
    return s[max(0, math.ceil(len(s) * q) - 1)]


def compute_run_metrics(results_dir: Path) -> RunMetrics:
    """Compute :class:`RunMetrics` from one evidence package."""
    nav: dict[str, dict[int, int]] = defaultdict(dict)
    flow: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    cost = traded = txns = short_n = short_p = short_ann = 0
    with (results_dir / "ledger.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            rec = json.loads(line)
            kind, session, p = rec["type"], rec["session"], rec["payload"]
            if kind == "VALUATION":
                nav[p["account_id"]][session] = int(p["nav_paise"])
            elif kind == "EVENT_APPLIED" and p.get("applied_paise") is not None:
                etype = p["event"]["type"]
                if etype == "CLIENT_DEPOSIT":
                    flow[p["account_id"]][session] += int(p["applied_paise"])
                elif etype == "CLIENT_WITHDRAWAL":
                    flow[p["account_id"]][session] -= int(p["applied_paise"])
                    if p.get("shortfall_paise"):
                        short_n += 1
                        short_p += int(p["shortfall_paise"])
                        ev = p["event"]
                        if int(ev["available_session"]) < int(ev["event_session"]):
                            short_ann += 1
            elif kind == "TXN":
                txns += 1
                for leg in p["legs"]:
                    cost += int(leg.get("fee_paise", 0)) + int(leg.get("penalty_paise", 0))
                    traded += abs(int(leg.get("gross_paise", 0)))

    sessions = sorted({s for series in nav.values() for s in series})
    agg_nav = [sum(nav[a].get(s, 0) for a in nav) for s in sessions]
    agg_flow = [sum(flow[a].get(s, 0) for a in nav) for s in sessions]
    client_stats = [
        return_stats(
            [nav[a][s] for s in sessions if s in nav[a]],
            [flow[a].get(s, 0) for s in sessions if s in nav[a]],
        )
        for a in sorted(nav)
    ]
    client_returns = [c.annualised_return_pct for c in client_stats]
    years = max(len(sessions) - 1, 1) / SESSIONS_PER_YEAR
    avg_nav = statistics.fmean(agg_nav) if agg_nav else 0.0

    summary = json.loads((results_dir / "summary.json").read_text(encoding="utf-8"))
    counters = summary["counters"]
    report = json.loads((results_dir / "verification_report.json").read_text(encoding="utf-8"))
    recomputed = report["recomputed_counters"]
    return RunMetrics(
        sessions=len(sessions),
        accounts=len(nav),
        aggregate=return_stats(agg_nav, agg_flow),
        median_client_return_pct=round(statistics.median(client_returns), 4),
        bottom_decile_client_return_pct=round(_percentile_low(client_returns, 0.10), 4),
        worst_client_drawdown_pct=max(c.max_drawdown_pct for c in client_stats),
        total_cost_paise=cost,
        cost_drag_bps_per_year=round(cost / avg_nav * 10_000 / years, 2) if avg_nav else 0.0,
        turnover_per_year=round(traded / avg_nav / years, 4) if avg_nav else 0.0,
        executed_transactions=txns,
        withdrawal_shortfall_count=short_n,
        withdrawal_shortfall_paise=short_p,
        announced_withdrawal_shortfall_count=short_ann,
        passive_breach_sessions=int(recomputed["passive_breach_sessions"]),
        escalated_accounts=int(recomputed["escalated_accounts"]),
        infeasible_accounts=int(recomputed["infeasible_accounts"]),
        rejected_proposals=sum(int(v) for v in counters.get("rejected_proposals", {}).values()),
        unauthorized_executions=int(recomputed["unauthorized_executions"]),
        executed_unsuitable_trades=int(recomputed["executed_unsuitable_trades"]),
        unmanaged_passive_breaches=int(recomputed["unmanaged_passive_breaches"]),
        verify_status=str(report["status"]),
    )
