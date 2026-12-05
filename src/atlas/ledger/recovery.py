"""Torn-tail WAL recovery and --resume session truncation (Section 8.2)."""

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from atlas.contracts.ledger_records import (
    ApprovalRecordPayload,
    LedgerRecord,
    LedgerRecordType,
)
from atlas.core.errors import LedgerCorrupt
from atlas.ledger.records import compute_record_hash


@dataclass(frozen=True, slots=True)
class RecoveryOutcome:
    """Summary of torn-tail recovery inspection or truncation."""

    valid_records: list[LedgerRecord]
    truncated_bytes: int
    truncated_records: int


def recover_torn_tail(
    path: Path,
    *,
    expected_genesis_hash: str | None = None,
) -> RecoveryOutcome:
    """Validate prefix chain and truncate only if a torn tail occurs on the last record (8.2).

    Raises LedgerCorrupt if any non-terminal record is invalid or broken.
    """
    if not path.exists():
        return RecoveryOutcome(valid_records=[], truncated_bytes=0, truncated_records=0)

    raw_bytes = path.read_bytes()
    if not raw_bytes:
        return RecoveryOutcome(valid_records=[], truncated_bytes=0, truncated_records=0)

    # Split preserving exact byte offsets per line
    byte_lines = raw_bytes.splitlines(keepends=True)
    valid: list[LedgerRecord] = []
    expected_prev: str | None = expected_genesis_hash
    valid_end_offset = 0

    for idx, line_bytes in enumerate(byte_lines):
        is_last = idx == len(byte_lines) - 1
        seq_expected = idx + 1

        if not line_bytes.endswith(b"\n"):
            if not is_last:
                raise LedgerCorrupt(f"Non-terminal line {seq_expected} missing newline")
            trunc_bytes = len(raw_bytes) - valid_end_offset
            with path.open("r+b") as fh:
                fh.truncate(valid_end_offset)
                fh.flush()
            return RecoveryOutcome(
                valid_records=valid,
                truncated_bytes=trunc_bytes,
                truncated_records=1,
            )

        try:
            text = line_bytes.decode("utf-8")
            rec = LedgerRecord.model_validate(json.loads(text))
        except (UnicodeDecodeError, json.JSONDecodeError, ValidationError, ValueError) as exc:
            if not is_last:
                raise LedgerCorrupt(f"Corrupt record at seq={seq_expected}: {exc}") from exc
            trunc_bytes = len(raw_bytes) - valid_end_offset
            with path.open("r+b") as fh:
                fh.truncate(valid_end_offset)
                fh.flush()
            return RecoveryOutcome(
                valid_records=valid,
                truncated_bytes=trunc_bytes,
                truncated_records=1,
            )

        if rec.seq != seq_expected:
            if not is_last:
                raise LedgerCorrupt(f"Sequence mismatch at line {seq_expected}: got {rec.seq}")
            trunc_bytes = len(raw_bytes) - valid_end_offset
            with path.open("r+b") as fh:
                fh.truncate(valid_end_offset)
                fh.flush()
            return RecoveryOutcome(
                valid_records=valid,
                truncated_bytes=trunc_bytes,
                truncated_records=1,
            )

        if expected_prev is not None and rec.prev_hash != expected_prev:
            if not is_last:
                raise LedgerCorrupt(
                    f"Broken chain before end at seq={rec.seq}: "
                    f"expected {expected_prev}, got {rec.prev_hash}"
                )
            trunc_bytes = len(raw_bytes) - valid_end_offset
            with path.open("r+b") as fh:
                fh.truncate(valid_end_offset)
                fh.flush()
            return RecoveryOutcome(
                valid_records=valid,
                truncated_bytes=trunc_bytes,
                truncated_records=1,
            )

        actual_hash = compute_record_hash(
            seq=rec.seq,
            session=rec.session,
            record_type=rec.type,
            payload=rec.payload,
            prev_hash=rec.prev_hash,
        )
        if actual_hash != rec.hash:
            if not is_last:
                raise LedgerCorrupt(f"Hash mismatch before end at seq={rec.seq}")
            trunc_bytes = len(raw_bytes) - valid_end_offset
            with path.open("r+b") as fh:
                fh.truncate(valid_end_offset)
                fh.flush()
            return RecoveryOutcome(
                valid_records=valid,
                truncated_bytes=trunc_bytes,
                truncated_records=1,
            )

        expected_prev = rec.hash
        valid.append(rec)
        valid_end_offset += len(line_bytes)

    return RecoveryOutcome(valid_records=valid, truncated_bytes=0, truncated_records=0)


def truncate_to_last_session_close(
    ledger_path: Path,
    *,
    signatures_path: Path | None = None,
    checkpoints_path: Path | None = None,
    expected_genesis_hash: str | None = None,
) -> tuple[list[LedgerRecord], int]:
    """Truncate torn tail if needed, then rewind ledger to last complete SESSION_CLOSE (8.2).

    Returns (retained_records, completed_sessions_count). Notice any trailing records after
    the last SESSION_CLOSE (or partial session before any SESSION_CLOSE except RUN_HEADER)
    are truncated from disk cleanly before resuming execution.
    """
    outcome = recover_torn_tail(ledger_path, expected_genesis_hash=expected_genesis_hash)
    valid = outcome.valid_records
    if not valid:
        return [], 0

    last_close_idx = -1
    completed_sessions = 0
    for idx, rec in enumerate(valid):
        if rec.type == LedgerRecordType.SESSION_CLOSE:
            last_close_idx = idx
            completed_sessions += 1

    # Keep trailing CHECKPOINT right after SESSION_CLOSE if present cleanly.
    cut_idx = last_close_idx
    if (
        last_close_idx >= 0
        and last_close_idx + 1 < len(valid)
        and valid[last_close_idx + 1].type == LedgerRecordType.CHECKPOINT
    ):
        cut_idx = last_close_idx + 1

    if cut_idx < 0:
        # No completed session yet; preserve only RUN_HEADER if seq 1 is RUN_HEADER
        cut_idx = 0 if valid[0].type == LedgerRecordType.RUN_HEADER else -1

    retained = valid[: cut_idx + 1]
    if len(retained) < len(valid):
        byte_lines = ledger_path.read_bytes().splitlines(keepends=True)
        keep_bytes = sum(len(byte_lines[i]) for i in range(len(retained)))
        with ledger_path.open("r+b") as fh:
            fh.truncate(keep_bytes)
            fh.flush()

    max_seq = retained[-1].seq if retained else 0
    kept_approval_ids: set[str] = set()
    for r in retained:
        if r.type == LedgerRecordType.APPROVAL:
            tp = r.typed_payload()
            assert isinstance(tp, ApprovalRecordPayload)
            kept_approval_ids.add(tp.payload.approval_id)

    if signatures_path is not None and signatures_path.exists():
        sig_lines = [
            ln
            for ln in signatures_path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and str(json.loads(ln)["approval_id"]) in kept_approval_ids
        ]
        signatures_path.write_text(
            ("\n".join(sig_lines) + "\n") if sig_lines else "",
            encoding="utf-8",
        )

    if checkpoints_path is not None and checkpoints_path.exists():
        ck_lines = [
            ln
            for ln in checkpoints_path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and int(json.loads(ln)["through_seq"]) <= max_seq
        ]
        checkpoints_path.write_text(
            ("\n".join(ck_lines) + "\n") if ck_lines else "",
            encoding="utf-8",
        )

    return retained, completed_sessions
