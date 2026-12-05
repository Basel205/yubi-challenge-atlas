"""Streaming reader and integrity validator for ledger, signatures, and checkpoints (8.2)."""

import json
from pathlib import Path

from pydantic import ValidationError

from atlas.contracts.approvals import SignatureEnvelope
from atlas.contracts.ledger_records import LedgerRecord
from atlas.core.errors import LedgerCorrupt
from atlas.ledger.checkpoints import CheckpointEntry
from atlas.ledger.records import compute_record_hash


def read_ledger(
    path: Path,
    *,
    expected_genesis_hash: str | None = None,
) -> list[LedgerRecord]:
    """Read ledger.jsonl and verify gap-free sequence numbers, prev_hash, and record hashes."""
    if not path.exists():
        return []

    raw_bytes = path.read_bytes()
    if not raw_bytes:
        return []
    if not raw_bytes.endswith(b"\n"):
        raise LedgerCorrupt("Ledger does not end with a newline (possible torn write)")

    lines = raw_bytes.decode("utf-8").splitlines()
    records: list[LedgerRecord] = []
    expected_prev: str | None = expected_genesis_hash

    for idx, line in enumerate(lines, start=1):
        try:
            parsed_json = json.loads(line)
            rec = LedgerRecord.model_validate(parsed_json)
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            raise LedgerCorrupt(f"Corrupt JSON or schema at ledger line {idx}: {exc}") from exc

        if rec.seq != idx:
            raise LedgerCorrupt(f"Sequence gap at line {idx}: got seq={rec.seq}")
        if expected_prev is not None and rec.prev_hash != expected_prev:
            raise LedgerCorrupt(
                f"Broken prev_hash chain at seq={rec.seq}: "
                f"expected {expected_prev}, got {rec.prev_hash}"
            )
        actual_hash = compute_record_hash(
            seq=rec.seq,
            session=rec.session,
            record_type=rec.type,
            payload=rec.payload,
            prev_hash=rec.prev_hash,
        )
        if actual_hash != rec.hash:
            raise LedgerCorrupt(
                f"Hash mismatch at seq={rec.seq}: computed {actual_hash}, recorded {rec.hash}"
            )
        expected_prev = rec.hash
        records.append(rec)

    return records


def read_signatures(path: Path) -> list[SignatureEnvelope]:
    """Read detached approval signature envelopes from signatures.jsonl."""
    if not path.exists():
        return []
    raw = path.read_text(encoding="utf-8")
    out: list[SignatureEnvelope] = []
    for idx, line in enumerate(raw.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            out.append(SignatureEnvelope.model_validate_json(line))
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            raise LedgerCorrupt(f"Invalid SignatureEnvelope at line {idx}: {exc}") from exc
    return out


def read_checkpoints(path: Path) -> list[CheckpointEntry]:
    """Read detached checkpoint signature entries from checkpoints.jsonl."""
    if not path.exists():
        return []
    raw = path.read_text(encoding="utf-8")
    out: list[CheckpointEntry] = []
    for idx, line in enumerate(raw.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            out.append(CheckpointEntry.model_validate_json(line))
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            raise LedgerCorrupt(f"Invalid CheckpointEntry at line {idx}: {exc}") from exc
    return out
