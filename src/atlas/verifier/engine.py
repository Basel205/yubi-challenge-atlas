"""Independent structural verifier for ATLAS evidence packages (V1, V3, V10, V12)."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from atlas.contracts.files import RunManifest, SummaryFile
from atlas.contracts.ledger_records import LedgerRecord, LedgerRecordType
from atlas.verifier.independent_canonical import genesis_hash, record_hash


@dataclass(frozen=True, slots=True)
class VerificationCheck:
    """One named verifier outcome with the first failing ledger sequence when applicable."""

    name: str
    status: str
    detail: str
    first_failing_seq: int | None = None


@dataclass(frozen=True, slots=True)
class VerificationReport:
    """Serializable independent-verification result."""

    status: str
    checks: tuple[VerificationCheck, ...]
    records_checked: int

    def as_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "checks": [asdict(c) for c in self.checks],
            "records_checked": self.records_checked,
        }


def _fail(name: str, detail: str, seq: int | None = None) -> VerificationCheck:
    return VerificationCheck(name=name, status="FAIL", detail=detail, first_failing_seq=seq)


def _pass(name: str, detail: str) -> VerificationCheck:
    return VerificationCheck(name=name, status="PASS", detail=detail)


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
            return _fail(
                "V1_LEDGER_CHAIN", f"sequence expected {expected_seq}, got {record.seq}", record.seq
            )
        if record.prev_hash != previous:
            return _fail("V1_LEDGER_CHAIN", "previous hash mismatch", record.seq)
        expected_hash = record_hash(
            seq=record.seq,
            session=record.session,
            record_type=record.type.value,
            payload=record.payload,
            prev_hash=record.prev_hash,
        )
        if record.hash != expected_hash:
            return _fail("V1_LEDGER_CHAIN", "record hash mismatch", record.seq)
        previous = record.hash
    return _pass("V1_LEDGER_CHAIN", f"verified {len(records)} records")


def _verify_approval_links(records: list[LedgerRecord]) -> VerificationCheck:
    approvals: set[str] = set()
    used_nonces: set[str] = set()
    for record in records:
        typed = record.typed_payload()
        if record.type == LedgerRecordType.APPROVAL:
            approval_id = typed.payload.approval_id  # type: ignore[attr-defined]
            nonce = typed.payload.nonce  # type: ignore[attr-defined]
            if approval_id in approvals or nonce in used_nonces:
                return _fail("V3_APPROVAL_LINKS", "duplicate approval id or nonce", record.seq)
            approvals.add(approval_id)
            used_nonces.add(nonce)
        elif record.type == LedgerRecordType.TXN:
            approval_id = typed.approval_id  # type: ignore[attr-defined]
            if approval_id not in approvals:
                return _fail("V3_APPROVAL_LINKS", "transaction lacks prior approval", record.seq)
    return _pass("V3_APPROVAL_LINKS", "all transactions reference unique prior approvals")


def _verify_manifest_and_summary(
    results_dir: Path, records: list[LedgerRecord]
) -> VerificationCheck:
    manifest_path = results_dir / "run_manifest.json"
    summary_path = results_dir / "summary.json"
    if not manifest_path.exists() or not summary_path.exists():
        return _fail("V12_SUMMARY", "missing run_manifest.json or summary.json")
    manifest = RunManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    summary = SummaryFile.model_validate_json(summary_path.read_text(encoding="utf-8"))
    if not records or manifest.logical_ledger_hash != records[-1].hash:
        return _fail("V12_SUMMARY", "manifest logical ledger hash does not match ledger tail")
    if summary.audit.ledger_verification != "PASS":
        return _fail("V12_SUMMARY", "summary records a failed ledger audit")
    return _pass("V12_SUMMARY", "manifest and summary agree with evidence ledger")


def verify_package(results_dir: Path | str) -> VerificationReport:
    """Verify a generated package without importing production execution/compliance modules."""
    root = Path(results_dir)
    ledger_path = root / "ledger.jsonl"
    if not ledger_path.exists():
        report = VerificationReport("FAIL", (_fail("V1_LEDGER_CHAIN", "missing ledger.jsonl"),), 0)
    else:
        records = _load_records(ledger_path)
        checks = (
            _verify_chain(records),
            _verify_approval_links(records),
            _verify_manifest_and_summary(root, records),
        )
        report = VerificationReport(
            "PASS" if all(check.status == "PASS" for check in checks) else "FAIL",
            checks,
            len(records),
        )
    (root / "verification_report.json").write_text(
        json.dumps(report.as_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return report
