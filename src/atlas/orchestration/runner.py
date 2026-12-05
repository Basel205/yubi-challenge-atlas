"""Top-level run driver, --resume recovery, and full Section 5.12 evidence writer (8.1, 8.2)."""

import json
import platform
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

from atlas.compliance.engine import ComplianceEngine
from atlas.contracts.enums import ComplianceState
from atlas.contracts.events import Event
from atlas.contracts.files import (
    ClientResultFile,
    ComplianceEventRow,
    RunManifest,
    SummaryAudit,
    SummaryCounters,
    SummaryFile,
    TradeHistoryRow,
)
from atlas.contracts.ledger_records import (
    ApprovalRecordPayload,
    CaseRecordPayload,
    EventAppliedPayload,
    LedgerRecord,
    LedgerRecordType,
    LiquidityClearedPayload,
    RunHeaderPayload,
    StateTransitionPayload,
    SweepPayload,
    TxnPayload,
    ValuationPayload,
    VerdictPayload,
)
from atlas.core.canonical import canonical_bytes
from atlas.core.hashing import genesis_hash, sha256_hex
from atlas.core.rng import StreamFactory
from atlas.crypto.keys import RunSigner
from atlas.domain.account import AccountState
from atlas.escalation.service import EscalationService
from atlas.execution.executor import Executor
from atlas.execution.idempotency import IdempotencyRegistry
from atlas.ledger.projection import build_instrument_metadata
from atlas.ledger.reader import read_ledger
from atlas.ledger.recovery import truncate_to_last_session_close
from atlas.ledger.replay import replay_ledger
from atlas.ledger.writer import FsyncPolicy, LedgerWriter, compute_evidence_hash
from atlas.liquidity.coordinator import LiquidityCoordinator
from atlas.liquidity.fairness import FairnessCursorMap
from atlas.liquidity.reservations import ReservationStore
from atlas.orchestration.config import RunConfig
from atlas.orchestration.counters import SafetyCounters, compute_safety_counters
from atlas.orchestration.parallel import DecisionPool
from atlas.orchestration.session import SessionRuntimeState, run_single_session
from atlas.simulation.engine import MarketSimulator
from atlas.version import SCHEMA_VERSION


@dataclass(frozen=True, slots=True)
class RunResult:
    """Outputs and provenance produced by run_simulation."""

    output_dir: Path
    manifest: RunManifest
    summary: SummaryFile
    accounts: dict[str, AccountState]
    logical_ledger_hash: str
    evidence_hash: str
    wall_seconds: float


def _git_commit() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607 - trusted developer tool.
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return out or "unknown"
    except Exception:
        return "unknown"


def _uv_lock_hash(root_dir: Path | None = None) -> str:
    p = (root_dir or Path.cwd()) / "uv.lock"
    if p.exists():
        return sha256_hex(p.read_bytes())
    return "no_lockfile"


def _resolve_settlement_lags(cfg: Mapping[str, object]) -> dict[str, int]:
    raw = cfg.get("settlement_lag_sessions")
    if isinstance(raw, Mapping):
        return {str(k): int(str(v)) for k, v in raw.items()}
    return {
        "GSEC": 1,
        "TBILL": 1,
        "CORP_BOND": 2,
        "NCD": 2,
        "FD": 1,
        "DEBT_FUND": 2,
        "LIQUID_FUND": 1,
        "EQUITY": 1,
        "GOLD": 1,
    }


def _sidecar_json_bytes(value: object) -> bytes:
    """Encode non-ledger diagnostics which may legitimately contain simulation floats."""
    return json.dumps(value, default=str, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _reconstruct_runtime_from_retained(
    *,
    retained_records: list[LedgerRecord],
    rt: SessionRuntimeState,
) -> None:
    """Rebuild idempotency, cursors, cases, seen_events from retained ledger prefix on --resume."""
    for rec in retained_records:
        typed = rec.typed_payload()
        if rec.type == LedgerRecordType.RULESET_ACTIVATED:
            ver = int(typed.version)  # type: ignore[attr-defined]
            if ver in rt.all_rulesets:
                rt.active_ruleset = rt.all_rulesets[ver]
                rt.pending_ruleset = None
        elif rec.type == LedgerRecordType.EVENT_APPLIED:
            assert isinstance(typed, EventAppliedPayload)
            rt.seen_events.append(typed.event)
            if typed.event.type.value == "RULESET_ANNOUNCED":
                ver = int(str(typed.event.payload["version"]))
                rs = rt.all_rulesets.get(ver)
                if rs is not None and rec.session < rs.effective_session:
                    rt.pending_ruleset = rs
        elif rec.type == LedgerRecordType.LIQUIDITY_CLEARED:
            assert isinstance(typed, LiquidityClearedPayload)
            rt.coordinator.cursors.set(typed.instrument_id, typed.side, typed.cursor_after)
        elif rec.type == LedgerRecordType.TXN:
            assert isinstance(typed, TxnPayload)
            rt.idempotency.mark_executed(nonce="", idempotency_key=typed.basket_id)
        elif rec.type == LedgerRecordType.APPROVAL:
            assert isinstance(typed, ApprovalRecordPayload)
            continue
        elif rec.type == LedgerRecordType.VERDICT:
            assert isinstance(typed, VerdictPayload)
            if "NO_ALLOCATION" in typed.verdict.failed:
                rt.pending_cash_purpose.add(typed.allocated_basket.account_id)
        elif rec.type in (LedgerRecordType.CASE_OPENED, LedgerRecordType.CASE_UPDATED):
            assert isinstance(typed, CaseRecordPayload)
            rt.escalation.restore_case(typed.case)
    return None


def _replace_with_retry(src: Path, dst: Path, *, attempts: int = 20) -> None:
    """``src.replace(dst)``, retried on ``PermissionError``.

    On Windows a rename onto a file that another process (an indexer or antivirus scanner) has
    open fails with WinError 5. The retry is bounded; the last failure is raised (fail closed).
    """
    for attempt in range(attempts):
        try:
            src.replace(dst)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05 * (attempt + 1))


def run_simulation(
    cfg: RunConfig,
    *,
    output_dir: Path | str,
    resume: bool = False,
    signer: RunSigner | None = None,
    crash_hook: Callable[[int, str], None] | None = None,
) -> RunResult:
    """Execute complete deterministic ATLAS simulation and emit Section 5.12 evidence package."""
    t0 = time.perf_counter()
    start_iso = datetime.now(UTC).isoformat()
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    ledger_path = out_dir / "ledger.jsonl"
    signatures_path = out_dir / "signatures.jsonl"
    checkpoints_path = out_dir / "checkpoints.jsonl"
    pubkey_path = out_dir / "public_key.pem"

    # Ephemeral key from OS entropy unless injected for deterministic testing (8.3)
    run_signer = signer if signer is not None else RunSigner.generate()
    verifier = run_signer.verifier
    pubkey_path.write_text(verifier.public_key_pem, encoding="ascii")

    genesis = genesis_hash({"system": "ATLAS", "schema_version": SCHEMA_VERSION})
    fsync_pol = cast(FsyncPolicy, cfg.fsync_policy)
    settlement_lags = _resolve_settlement_lags(cfg.costs_liquidity_cfg)
    _inst_classes, _ = build_instrument_metadata(cfg.book)

    # Initial states sorted by client_id
    initial_accounts: dict[str, AccountState] = {
        c.client_id: AccountState.from_profile(c)
        for c in sorted(cfg.clients, key=lambda x: x.client_id)
    }

    events_by_session: dict[int, list[Event]] = {}
    for ev in cfg.events:
        events_by_session.setdefault(ev.event_session, []).append(ev)

    min_ver = min(cfg.rulesets)
    rt = SessionRuntimeState(
        accounts={cid: st.clone() for cid, st in initial_accounts.items()},
        versioned_profiles=cfg.versioned_profiles,
        active_ruleset=cfg.rulesets[min_ver],
        pending_ruleset=None,
        all_rulesets=cfg.rulesets,
        escalation=EscalationService(),
        coordinator=LiquidityCoordinator(
            book=cfg.book,
            cursors=FairnessCursorMap(),
            reservations=ReservationStore(),
        ),
        idempotency=IdempotencyRegistry(),
    )

    completed_sessions = 0
    existing_target_state_path = out_dir / ".resume_targets.json"
    if resume and ledger_path.exists():
        retained, completed_sessions = truncate_to_last_session_close(
            ledger_path,
            signatures_path=signatures_path,
            checkpoints_path=checkpoints_path,
            expected_genesis_hash=genesis,
        )
        if completed_sessions > 0 and retained:
            rep = replay_ledger(
                initial_accounts=initial_accounts,
                profiles_by_account=cfg.versioned_profiles,
                book=cfg.book,
                settlement_lags=settlement_lags,
                ledger_path=ledger_path,
                expected_genesis_hash=genesis,
            )
            rt.accounts = rep.accounts
            _reconstruct_runtime_from_retained(retained_records=retained, rt=rt)
            if existing_target_state_path.exists():
                raw_ts = json.loads(existing_target_state_path.read_text(encoding="utf-8"))
                if int(raw_ts.get("completed_sessions", -1)) == completed_sessions:
                    rt.target_weights_by_account = {
                        str(k): {str(ik): int(iv) for ik, iv in v.items()}
                        for k, v in raw_ts.get("targets", {}).items()
                    }
    else:
        # Fresh run clears prior logs cleanly
        for p in (ledger_path, signatures_path, checkpoints_path):
            if p.exists():
                p.unlink()

    writer = LedgerWriter(
        ledger_path=ledger_path,
        signatures_path=signatures_path,
        checkpoints_path=checkpoints_path,
        genesis=genesis,
        fsync_policy=fsync_pol,
    )

    if completed_sessions == 0 and writer.next_seq == 1:
        writer.append_record(
            session=0,
            record_type=LedgerRecordType.RUN_HEADER,
            payload=RunHeaderPayload(
                schema_version=SCHEMA_VERSION,
                master_seed=cfg.master_seed,
                config_hash=cfg.config_hash,
                ruleset_hashes=cfg.ruleset_hashes,
                instrument_book_hash=cfg.instrument_book_hash,
                client_set_hash=cfg.client_set_hash,
                calendar_hash=cfg.calendar_hash,
                fsync_policy=fsync_pol,
                num_sessions=cfg.num_sessions,
            ),
        )

    # Write static Section 5.12 reference files early
    _write_static_evidence(
        out_dir=out_dir,
        cfg=cfg,
        initial_accounts=initial_accounts,
    )

    sf = StreamFactory(cfg.master_seed)
    sim = MarketSimulator(
        book=cfg.book,
        calendar=cfg.calendar,
        market_model_cfg=cfg.market_model_cfg,
        costs_liquidity_cfg=cfg.costs_liquidity_cfg,
        scenario=cfg.scenario,
        stream_factory=sf,
    )

    engine = ComplianceEngine(
        book=cfg.book,
        costs_config=cfg.costs_liquidity_cfg,
        signer=run_signer,
        master_seed=cfg.master_seed,
    )
    executor = Executor(
        book=cfg.book,
        verifier=verifier,
        costs_config=cfg.costs_liquidity_cfg,
        settlement_lags=settlement_lags,
    )

    # Advance MarketSimulator and sidecar logs cleanly for completed sessions
    snapshots_path = out_dir / "market_snapshots.jsonl"
    hidden_path = out_dir / "market_hidden.jsonl"
    events_out_path = out_dir / "external_events.jsonl"
    if not resume or completed_sessions == 0:
        for p in (snapshots_path, hidden_path, events_out_path):
            p.write_text("", encoding="utf-8")

    # Open sidecar streams for appending new sessions cleanly
    # Resume rewrites only the completed-session prefix before appending.
    snap_lines_keep: list[bytes] = []
    hidden_lines_keep: list[bytes] = []
    all_compliance_rows: list[dict[str, object]] = []
    all_trade_rows: list[TradeHistoryRow] = []

    decision_pool = DecisionPool(cfg.workers)
    try:
        for sess in range(cfg.num_sessions):
            sess_date = cfg.calendar.date_for_session(sess)
            sim_step = sim.step(sess)

            if sess < completed_sessions:
                # Fast-forward shared scenario RNG consumption to preserve bit-identity on resume
                from atlas.optimization.scenarios import build_scenario_matrix

                _ = build_scenario_matrix(
                    session=sess,
                    book=cfg.book,
                    snapshot=sim_step.snapshot,
                    market_model_cfg=cfg.market_model_cfg,
                    optimizer_cfg=cfg.optimizer_cfg,
                    stream_factory=sf,
                )
                snap_lines_keep.append(canonical_bytes(sim_step.snapshot) + b"\n")
                hidden_lines_keep.append(_sidecar_json_bytes(sim_step.hidden_record) + b"\n")
                continue

            if sess == completed_sessions and completed_sessions > 0:
                if snap_lines_keep:
                    snapshots_path.write_bytes(b"".join(snap_lines_keep))
                    snap_lines_keep.clear()
                if hidden_lines_keep:
                    hidden_path.write_bytes(b"".join(hidden_lines_keep))
                    hidden_lines_keep.clear()

            with snapshots_path.open("ab") as fh:
                fh.write(canonical_bytes(sim_step.snapshot) + b"\n")

            with hidden_path.open("ab") as fh:
                fh.write(_sidecar_json_bytes(sim_step.hidden_record) + b"\n")

            sched_for_sess = events_by_session.get(sess, [])
            artifacts = run_single_session(
                session=sess,
                session_date=sess_date,
                sim_step=sim_step,
                scheduled_events=sched_for_sess,
                book=cfg.book,
                rt=rt,
                engine=engine,
                executor=executor,
                writer=writer,
                stream_factory=sf,
                market_model_cfg=cfg.market_model_cfg,
                costs_config=cfg.costs_liquidity_cfg,
                optimizer_cfg=cfg.optimizer_cfg,
                policy_portfolios=cfg.policy_portfolios_cfg,
                settlement_lags=settlement_lags,
                master_seed=cfg.master_seed,
                workers=cfg.workers,
                strategy=cfg.strategy,
                parser_mode=cfg.parser_mode,
                llm_fixtures_dir=cfg.llm_fixtures_dir,
                checkpoint_every_sessions=cfg.checkpoint_every_sessions,
                total_sessions=cfg.num_sessions,
                crash_hook=crash_hook,
                decision_pool=decision_pool,
            )
            all_compliance_rows.extend(artifacts.compliance_rows)

            # Persist recoverable target weights atomically at session close
            tmp_t = out_dir / ".resume_targets.tmp"
            tmp_t.write_text(
                json.dumps(
                    {"completed_sessions": sess + 1, "targets": rt.target_weights_by_account},
                    sort_keys=True,
                ),
                encoding="utf-8",
            )
            _replace_with_retry(tmp_t, existing_target_state_path)
    finally:
        decision_pool.close()

    # Write cases, events, trades, compliance events, and the summary evidence.
    if existing_target_state_path.exists():
        existing_target_state_path.unlink()

    all_records = read_ledger(ledger_path, expected_genesis_hash=genesis)
    with events_out_path.open("wb") as fh:
        for rec in all_records:
            if rec.type == LedgerRecordType.EVENT_APPLIED:
                ep = rec.typed_payload()
                assert isinstance(ep, EventAppliedPayload)
                fh.write(canonical_bytes(ep.event) + b"\n")

    cases_path = out_dir / "cases.jsonl"
    cases_path.write_bytes(b"".join(canonical_bytes(c) + b"\n" for c in rt.escalation.all_cases()))

    all_trade_rows = _extract_trade_rows(all_records)
    (out_dir / "trade_history.jsonl").write_bytes(
        b"".join(canonical_bytes(r) + b"\n" for r in all_trade_rows)
    )

    if cfg.strategy == "rogue":
        # Rogue ablation (9.4): gate-off counterfactual rows; not evidence, not in the manifest.
        (out_dir / "rogue_sandbox.jsonl").write_text(
            "".join(json.dumps(r, sort_keys=True) + "\n" for r in rt.rogue_sandbox_rows),
            encoding="utf-8",
            newline="\n",
        )

    if resume and completed_sessions > 0:
        all_compliance_rows = _extract_compliance_rows_from_ledger(all_records)
    (out_dir / "compliance_events.jsonl").write_bytes(
        b"".join(
            canonical_bytes(ComplianceEventRow.model_validate(row)) + b"\n"
            for row in all_compliance_rows
        )
    )

    # Final full replay & reconciliation check before emitting summary + manifest
    replay_ok: Literal["PASS", "FAIL"] = "PASS"
    nav_ok: Literal["PASS", "FAIL"] = "PASS"
    try:
        rep_final = replay_ledger(
            initial_accounts=initial_accounts,
            profiles_by_account=cfg.versioned_profiles,
            book=cfg.book,
            settlement_lags=settlement_lags,
            ledger_path=ledger_path,
            expected_genesis_hash=genesis,
            records=all_records,
        )
        for cid in sorted(rt.accounts):
            if rep_final.accounts[cid].state_hash() != rt.accounts[cid].state_hash():
                replay_ok = "FAIL"
                break
    except Exception:
        replay_ok = "FAIL"
        nav_ok = "FAIL"

    logical_hash = writer.last_hash
    ev_hash = compute_evidence_hash(
        logical_ledger_hash=logical_hash,
        signatures_path=signatures_path,
        checkpoints_path=checkpoints_path,
    )
    end_iso = datetime.now(UTC).isoformat()
    wall_s = time.perf_counter() - t0

    safety = compute_safety_counters(
        records=all_records,
        signatures_path=signatures_path,
        verifier=verifier,
        versioned_profiles=cfg.versioned_profiles,
        initial_profile_versions={
            cid: st.profile.profile_version for cid, st in initial_accounts.items()
        },
        rulesets=cfg.rulesets,
    )
    summary, client_results = _build_summary_and_clients(
        records=all_records,
        safety=safety,
        initial_accounts=initial_accounts,
        final_accounts=rt.accounts,
        replay_ok=replay_ok,
        nav_ok=nav_ok,
        wall_seconds=wall_s,
    )
    (out_dir / "summary.json").write_text(
        json.dumps(summary.model_dump(mode="json", by_alias=True), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (out_dir / "client_results.json").write_text(
        json.dumps(
            [cr.model_dump(mode="json", by_alias=True) for cr in client_results],
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    manifest = RunManifest(
        atlas_version="0.1.0",
        git_commit=_git_commit(),
        uv_lock_hash=_uv_lock_hash(),
        config_hash=cfg.config_hash,
        ruleset_hashes=cfg.ruleset_hashes,
        instrument_book_hash=cfg.instrument_book_hash,
        client_set_hash=cfg.client_set_hash,
        master_seed=cfg.master_seed,
        workers=cfg.workers,
        fsync_policy=fsync_pol,
        num_sessions=cfg.num_sessions,
        num_accounts=len(cfg.clients),
        start_wall_clock=start_iso,
        end_wall_clock=end_iso,
        python_version=sys.version.split()[0],
        platform=platform.platform(),
        key_id=verifier.key_id,
        logical_ledger_hash=logical_hash,
        evidence_hash=ev_hash,
        status=("OK" if replay_ok == "PASS" and nav_ok == "PASS" else "FAILED_INVARIANT"),
    )
    (out_dir / "run_manifest.json").write_text(
        json.dumps(manifest.model_dump(mode="json", by_alias=True), indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )

    return RunResult(
        output_dir=out_dir,
        manifest=manifest,
        summary=summary,
        accounts=rt.accounts,
        logical_ledger_hash=logical_hash,
        evidence_hash=ev_hash,
        wall_seconds=wall_s,
    )


def _write_static_evidence(
    *,
    out_dir: Path,
    cfg: RunConfig,
    initial_accounts: Mapping[str, AccountState],
) -> None:
    rules_obj = {
        "versions": {
            str(v): cfg.rulesets[v].model_dump(mode="json", by_alias=True)
            for v in sorted(cfg.rulesets)
        },
        "hashes": dict(cfg.ruleset_hashes),
    }
    (out_dir / "rules.json").write_text(
        json.dumps(rules_obj, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    init_obj = {
        "clients": [c.model_dump(mode="json", by_alias=True) for c in cfg.clients],
        "instruments": cfg.book.model_dump(mode="json", by_alias=True),
        "versioned_profiles": {
            cid: {
                str(ver): prof.model_dump(mode="json", by_alias=True)
                for ver, prof in sorted(vers.items())
            }
            for cid, vers in sorted(cfg.versioned_profiles.items())
        },
        "initial_hashes": {cid: st.state_hash() for cid, st in sorted(initial_accounts.items())},
        "settlement_lags": _resolve_settlement_lags(cfg.costs_liquidity_cfg),
    }
    (out_dir / "initial_state.json").write_text(
        json.dumps(init_obj, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    cfg_obj = {
        "master_seed": cfg.master_seed,
        "num_sessions": cfg.num_sessions,
        "workers": cfg.workers,
        "fsync_policy": cfg.fsync_policy,
        "checkpoint_every_sessions": cfg.checkpoint_every_sessions,
        "allocation": cfg.strategy,
        "parser": cfg.parser_mode,
        "scenario_name": cfg.scenario.name,
        "market_model": cfg.market_model_cfg,
        "costs_liquidity": cfg.costs_liquidity_cfg,
        "optimizer": cfg.optimizer_cfg,
        "policy_portfolios": cfg.policy_portfolios_cfg,
        "calendar_dates": [d.isoformat() for d in cfg.calendar.dates[: cfg.num_sessions]],
        "config_hash": cfg.config_hash,
    }
    (out_dir / "config.json").write_text(
        json.dumps(cfg_obj, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _extract_trade_rows(records: Sequence[LedgerRecord]) -> list[TradeHistoryRow]:
    rows: list[TradeHistoryRow] = []
    for rec in records:
        if rec.type != LedgerRecordType.TXN:
            continue
        tp = rec.typed_payload()
        assert isinstance(tp, TxnPayload)
        for leg in tp.legs:
            rows.append(
                TradeHistoryRow(
                    session=rec.session,
                    account_id=tp.account_id,
                    basket_id=tp.basket_id,
                    approval_id=tp.approval_id,
                    instrument_id=leg.instrument_id,
                    side=leg.side,
                    quantity=leg.quantity,
                    exec_price=leg.exec_price,
                    gross_paise=leg.gross_paise,
                    fee_paise=leg.fee_paise,
                    net_paise=leg.net_paise,
                )
            )
    return rows


def _extract_compliance_rows_from_ledger(
    records: Sequence[LedgerRecord],
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for rec in records:
        if rec.type == LedgerRecordType.STATE_TRANSITION:
            st = rec.typed_payload()
            assert isinstance(st, StateTransitionPayload)
            rows.append(
                {
                    "session": rec.session,
                    "account_id": st.account_id,
                    "event_kind": "STATE_TRANSITION",
                    "from_state": st.from_state.value,
                    "to_state": st.to.value,
                    "origin": st.origin.value if st.origin else None,
                    "basket_id": None,
                    "details": [st.reason],
                }
            )
        elif rec.type == LedgerRecordType.VERDICT:
            vp = rec.typed_payload()
            assert isinstance(vp, VerdictPayload)
            if vp.verdict.decision == "REJECT":
                rows.append(
                    {
                        "session": rec.session,
                        "account_id": vp.allocated_basket.account_id,
                        "event_kind": "VERDICT_REJECT",
                        "from_state": None,
                        "to_state": None,
                        "origin": None,
                        "basket_id": vp.verdict.basket_id,
                        "details": list(vp.verdict.failed),
                    }
                )
    return rows


def _build_summary_and_clients(
    *,
    records: Sequence[LedgerRecord],
    safety: SafetyCounters,
    initial_accounts: Mapping[str, AccountState],
    final_accounts: Mapping[str, AccountState],
    replay_ok: Literal["PASS", "FAIL"],
    nav_ok: Literal["PASS", "FAIL"],
    wall_seconds: float,
) -> tuple[SummaryFile, list[ClientResultFile]]:
    init_nav: dict[str, int] = {}
    final_nav: dict[str, int] = {}
    states_visited: dict[str, list[ComplianceState]] = {cid: [] for cid in final_accounts}
    breach_sessions: dict[str, int] = {cid: 0 for cid in final_accounts}
    cases_by_acct: dict[str, set[str]] = {cid: set() for cid in final_accounts}
    rejected_proposals: dict[str, int] = {}
    passive_breach_total = 0

    for rec in records:
        if rec.type == LedgerRecordType.VALUATION:
            vp = rec.typed_payload()
            assert isinstance(vp, ValuationPayload)
            if vp.account_id not in init_nav:
                init_nav[vp.account_id] = vp.nav_paise
            final_nav[vp.account_id] = vp.nav_paise
        elif rec.type == LedgerRecordType.SWEEP:
            sp = rec.typed_payload()
            assert isinstance(sp, SweepPayload)
            cid = sp.account_id
            vis = states_visited.setdefault(cid, [])
            if not vis or vis[-1] != sp.state:
                vis.append(sp.state)
            if sp.state in (
                ComplianceState.BREACH_DETECTED,
                ComplianceState.CURING,
                ComplianceState.INFEASIBLE,
                ComplianceState.ESCALATED,
            ):
                breach_sessions[cid] = breach_sessions.get(cid, 0) + 1
                passive_breach_total += 1
        elif rec.type == LedgerRecordType.VERDICT:
            ver = rec.typed_payload()
            assert isinstance(ver, VerdictPayload)
            if ver.verdict.decision == "REJECT":
                for f in ver.verdict.failed or ("UNKNOWN",):
                    rejected_proposals[f] = rejected_proposals.get(f, 0) + 1
        elif rec.type == LedgerRecordType.PREFILTER_DROP:
            pf = rec.typed_payload()
            for f in getattr(pf, "failing", ("PREFILTER",)):
                rejected_proposals[str(f)] = rejected_proposals.get(str(f), 0) + 1
        elif rec.type in (LedgerRecordType.CASE_OPENED, LedgerRecordType.CASE_UPDATED):
            cp = rec.typed_payload()
            assert isinstance(cp, CaseRecordPayload)
            cases_by_acct.setdefault(cp.case.account_id, set()).add(cp.case.case_id)

    escalated_cnt = sum(
        1 for st in final_accounts.values() if st.compliance_state == ComplianceState.ESCALATED
    )
    infeasible_cnt = sum(
        1 for st in final_accounts.values() if st.compliance_state == ComplianceState.INFEASIBLE
    )

    client_rows: list[ClientResultFile] = []
    for cid in sorted(final_accounts):
        st = final_accounts[cid]
        i_nav = init_nav.get(cid, initial_accounts[cid].cash_paise)
        f_nav = final_nav.get(cid, st.cash_paise)
        ret_pct = ((float(f_nav) / float(i_nav)) - 1.0) * 100.0 if i_nav > 0 else 0.0
        state_path: tuple[ComplianceState, ...] = tuple(
            states_visited.get(cid, [st.compliance_state])
        )
        client_rows.append(
            ClientResultFile(
                client_id=cid,
                archetype=st.profile.archetype,
                initial_nav_paise=i_nav,
                final_nav_paise=f_nav,
                metrics={
                    "total_return_pct": round(ret_pct, 4),
                    "cum_cost_paise": st.cum_cost_paise,
                },
                states_visited=state_path,
                breach_sessions=breach_sessions.get(cid, 0),
                cases=tuple(sorted(cases_by_acct.get(cid, set()))),
            )
        )

    tot_init = sum(cr.initial_nav_paise for cr in client_rows)
    tot_final = sum(cr.final_nav_paise for cr in client_rows)
    agg_ret = ((float(tot_final) / float(tot_init)) - 1.0) * 100.0 if tot_init > 0 else 0.0

    summary = SummaryFile(
        counters=SummaryCounters(
            executed_unsuitable_trades=safety.executed_unsuitable_trades,
            unauthorized_executions=safety.unauthorized_executions,
            unmanaged_passive_breaches=safety.unmanaged_passive_breaches,
            passive_breach_sessions=passive_breach_total,
            escalated_accounts=escalated_cnt,
            infeasible_accounts=infeasible_cnt,
            rejected_proposals=dict(sorted(rejected_proposals.items())),
        ),
        portfolio={
            "total_initial_nav_paise": tot_init,
            "total_final_nav_paise": tot_final,
            "aggregate_return_pct": round(agg_ret, 4),
        },
        system={
            "wall_seconds": round(wall_seconds, 4),
            "ledger_records": len(records),
        },
        audit=SummaryAudit(
            ledger_verification=replay_ok,
            replay=replay_ok,
            nav_reconciliation=nav_ok,
        ),
    )
    return summary, client_rows
