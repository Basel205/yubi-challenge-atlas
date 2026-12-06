"""Independent verifier for ATLAS evidence packages (Section 9.3).

Implemented checks: V1 (ledger chain), V2 (signed checkpoints), V3 (approvals and
authorization), V4 (binding), V7 (suitability of executed baskets, see
``independent_compliance``), V8 (passive-breach detection and management, see ``passive``),
V9 (liquidity), V10 (market and ruleset consistency), V11 (look-ahead) and V12 (summary
consistency), V6 scoped to postings (I1, I7, re-derived ``TXN`` and settlement postings) and
V5 scoped to state reconstruction, fresh-quote re-pricing and I1 to I7 on the rebuilt accounts (see
``state_reconstruction``); V4, V6 and V9 to V11 are in ``evidence_checks``, with their exact
scope. What remains unchecked is listed in ``NOT_IMPLEMENTED`` and reported as such in
``verification_report.json``.

The verifier imports nothing from ``compliance/``, ``accounting/``, ``execution/``,
``liquidity/``, ``simulation/``, ``agents/``, ``crypto/`` or ``core/``; only data contracts from
``contracts/`` (enforced by ``tests/independent_verification/test_verifier_imports.py``).
"""

import json
from collections.abc import Mapping
from pathlib import Path

from atlas.contracts.files import RunManifest, SummaryFile
from atlas.contracts.ledger_records import LedgerRecord
from atlas.verifier.authorization import verify_authorization, verify_checkpoints
from atlas.verifier.evidence_checks import (
    load_snapshots,
    verify_accounting,
    verify_binding,
    verify_liquidity,
    verify_look_ahead,
    verify_market_consistency,
)
from atlas.verifier.independent_canonical import genesis_hash, record_hash
from atlas.verifier.independent_compliance import verify_suitability
from atlas.verifier.independent_crypto import PublicKey
from atlas.verifier.passive import PassiveOutcome, verify_passive_breaches
from atlas.verifier.results import VerificationCheck, VerificationReport, fail, pass_
from atlas.verifier.state_reconstruction import verify_state_reconstruction

NOT_IMPLEMENTED: tuple[str, ...] = (
    "V5_STATE_RECONSTRUCTION positions valued on a stale, missing or invalid quote: their "
    "markdown is taken from the VALUATION record",
    "V7_SUITABILITY post-trade rule measures, taken from the gate's verdict",
)

# Backwards-compatible names for callers of the original module.
__all__ = ["NOT_IMPLEMENTED", "VerificationCheck", "VerificationReport", "verify_package"]


def _load_records(path: Path) -> list[LedgerRecord]:
    records: list[LedgerRecord] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            records.append(LedgerRecord.model_validate(json.loads(line)))
    return records


def _verify_chain(records: list[LedgerRecord]) -> VerificationCheck:
    previous = genesis_hash()
    for expected_seq, record in enumerate(records, start=1):
        if record.seq != expected_seq:
            return fail(
                "V1_LEDGER_CHAIN", f"sequence expected {expected_seq}, got {record.seq}", record.seq
            )
        if record.prev_hash != previous:
            return fail("V1_LEDGER_CHAIN", "previous hash mismatch", record.seq)
        expected_hash = record_hash(
            seq=record.seq,
            session=record.session,
            record_type=record.type.value,
            payload=record.payload,
            prev_hash=record.prev_hash,
        )
        if record.hash != expected_hash:
            return fail("V1_LEDGER_CHAIN", "record hash mismatch", record.seq)
        previous = record.hash
    return pass_("V1_LEDGER_CHAIN", f"verified {len(records)} records")


def _verify_summary(
    *,
    manifest: RunManifest,
    summary: SummaryFile,
    records: list[LedgerRecord],
    recomputed: Mapping[str, int],
) -> VerificationCheck:
    name = "V12_SUMMARY"
    if not records or manifest.logical_ledger_hash != records[-1].hash:
        return fail(name, "manifest logical ledger hash does not match ledger tail")
    if summary.audit.ledger_verification != "PASS":
        return fail(name, "summary records a failed ledger audit")
    reported = summary.counters.model_dump()
    for key, value in sorted(recomputed.items()):
        if reported.get(key) != value:
            return fail(name, f"summary {key}={reported.get(key)} but recomputed {value}")
    if summary.system.get("ledger_records") != len(records):
        return fail(name, "summary ledger_records differs from the ledger")
    return pass_(name, f"manifest hash and {len(recomputed)} counters agree with the evidence")


def _load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def _rules_by_version(rules_obj: object) -> tuple[dict[str, str], dict[str, dict[str, dict]]]:  # type: ignore[type-arg]
    if not isinstance(rules_obj, dict):
        raise ValueError("rules.json is not an object")
    hashes = {str(k): str(v) for k, v in dict(rules_obj["hashes"]).items()}
    by_version: dict[str, dict[str, dict]] = {}  # type: ignore[type-arg]
    for ver, body in dict(rules_obj["versions"]).items():
        by_version[str(ver)] = {str(r["id"]): r for r in body["rules"]}
    return hashes, by_version


def _profiles(initial_obj: object) -> tuple[dict[str, dict[str, dict]], dict[str, int]]:  # type: ignore[type-arg]
    if not isinstance(initial_obj, dict):
        raise ValueError("initial_state.json is not an object")
    versioned = {
        str(cid): {str(v): p for v, p in dict(vers).items()}
        for cid, vers in dict(initial_obj["versioned_profiles"]).items()
    }
    initial = {str(c["client_id"]): int(c["profile_version"]) for c in initial_obj["clients"]}
    return versioned, initial


def _instruments(initial_obj: object) -> dict[str, dict]:  # type: ignore[type-arg]
    if not isinstance(initial_obj, dict):
        raise ValueError("initial_state.json is not an object")
    return {str(k): dict(v) for k, v in dict(initial_obj["instruments"]["instruments"]).items()}


def verify_package(results_dir: Path | str) -> VerificationReport:
    """Verify a generated package without importing production execution/compliance modules."""
    root = Path(results_dir)
    report = _verify(root)
    (root / "verification_report.json").write_text(
        json.dumps(report.as_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return report


def _verify(root: Path) -> VerificationReport:
    ledger_path = root / "ledger.jsonl"
    required = (
        "ledger.jsonl",
        "run_manifest.json",
        "summary.json",
        "rules.json",
        "initial_state.json",
        "public_key.pem",
        "market_snapshots.jsonl",
    )
    missing = [f for f in required if not (root / f).exists()]
    if missing:
        return VerificationReport(
            "FAIL",
            (fail("V0_EVIDENCE_FILES", f"missing {', '.join(missing)}"),),
            0,
            not_implemented=NOT_IMPLEMENTED,
        )
    try:
        records = _load_records(ledger_path)
        manifest = RunManifest.model_validate_json(
            (root / "run_manifest.json").read_text(encoding="utf-8")
        )
        summary = SummaryFile.model_validate_json(
            (root / "summary.json").read_text(encoding="utf-8")
        )
        rules_obj = _load_json(root / "rules.json")
        ruleset_hashes, rules_by_version = _rules_by_version(rules_obj)
        if not isinstance(rules_obj, dict):
            raise TypeError("rules.json is not an object")
        snapshots = load_snapshots(root / "market_snapshots.jsonl")
        initial_obj = _load_json(root / "initial_state.json")
        versioned_profiles, initial_versions = _profiles(initial_obj)
        instruments = _instruments(initial_obj)
    except (ValueError, KeyError, TypeError) as exc:
        return VerificationReport(
            "FAIL",
            (fail("V0_EVIDENCE_FILES", f"unreadable evidence: {exc}"),),
            0,
            not_implemented=NOT_IMPLEMENTED,
        )
    if not records:
        return VerificationReport(
            "FAIL",
            (fail("V1_LEDGER_CHAIN", "empty ledger"),),
            0,
            not_implemented=NOT_IMPLEMENTED,
        )
    try:
        key: PublicKey | None = PublicKey.from_pem_file(root / "public_key.pem")
    except ValueError:
        key = None

    v1 = _verify_chain(records)
    v2 = verify_checkpoints(
        records=records,
        checkpoints_path=root / "checkpoints.jsonl",
        key=key,
        manifest_key_id=manifest.key_id,
    )
    v3 = verify_authorization(records=records, signatures_path=root / "signatures.jsonl", key=key)
    v7 = verify_suitability(records=records, ruleset_hashes=ruleset_hashes)
    v8: PassiveOutcome = verify_passive_breaches(
        records=records,
        rules_by_version=rules_by_version,
        versioned_profiles=versioned_profiles,
        initial_profile_versions=initial_versions,
    )
    counters = {
        "unauthorized_executions": v3.unauthorized_executions,
        "executed_unsuitable_trades": v7.executed_unsuitable_trades,
        "unmanaged_passive_breaches": v8.unmanaged_passive_breaches,
        "passive_breach_sessions": v8.passive_breach_sessions,
        "escalated_accounts": sum(1 for s in v8.final_states.values() if s == "ESCALATED"),
        "infeasible_accounts": sum(1 for s in v8.final_states.values() if s == "INFEASIBLE"),
    }
    v12 = _verify_summary(manifest=manifest, summary=summary, records=records, recomputed=counters)
    v4 = verify_binding(records=records, rules_obj=rules_obj)
    v5 = verify_state_reconstruction(records=records, initial_obj=initial_obj, snapshots=snapshots)
    v6 = verify_accounting(records=records, instruments=instruments)
    v9 = verify_liquidity(records=records, snapshots=snapshots, instruments=instruments)
    v10 = verify_market_consistency(records=records, snapshots=snapshots, rules_obj=rules_obj)
    v11 = verify_look_ahead(records=records, snapshots=snapshots)
    checks = (v1, v2, v3.check, v4, v5, v6, v7.check, v8.check, v9, v10, v11, v12)
    return VerificationReport(
        "PASS" if all(c.status == "PASS" for c in checks) else "FAIL",
        checks,
        len(records),
        counters=counters,
        not_implemented=NOT_IMPLEMENTED,
    )
