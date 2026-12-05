"""Append-only durable LedgerWriter with configurable fsync policy and sidecars (8.2, 8.3)."""

import hashlib
import os
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Literal

from atlas.contracts.approvals import SignatureEnvelope
from atlas.contracts.base import Frozen
from atlas.contracts.ledger_records import LedgerRecord, LedgerRecordType
from atlas.core.canonical import canonical_bytes
from atlas.core.errors import LedgerCorrupt
from atlas.core.hashing import genesis_hash, sha256_hex
from atlas.crypto.keys import RunSigner
from atlas.ledger.checkpoints import create_checkpoint
from atlas.ledger.records import build_ledger_record
from atlas.ledger.recovery import recover_torn_tail

FsyncPolicy = Literal["every_record", "per_batch", "none"]


def compute_evidence_hash(
    *,
    logical_ledger_hash: str,
    signatures_path: Path,
    checkpoints_path: Path,
) -> str:
    """Compute evidence_hash = sha256(logical_bytes || sha256(sigs) || sha256(ckpts)) (8.3)."""
    sig_bytes = signatures_path.read_bytes() if signatures_path.exists() else b""
    ck_bytes = checkpoints_path.read_bytes() if checkpoints_path.exists() else b""
    sig_hash = hashlib.sha256(sig_bytes).digest()
    ck_hash = hashlib.sha256(ck_bytes).digest()
    combined = bytes.fromhex(logical_ledger_hash) + sig_hash + ck_hash
    return sha256_hex(combined)


class LedgerWriter:
    """Single-writer append-only ledger & sidecar writer enforcing Section 8.2 durability."""

    def __init__(
        self,
        *,
        ledger_path: Path,
        signatures_path: Path,
        checkpoints_path: Path,
        genesis: str | None = None,
        fsync_policy: FsyncPolicy = "per_batch",
    ) -> None:
        self._ledger_path = ledger_path
        self._signatures_path = signatures_path
        self._checkpoints_path = checkpoints_path
        self._fsync_policy: FsyncPolicy = fsync_policy
        self._ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self._signatures_path.parent.mkdir(parents=True, exist_ok=True)
        self._checkpoints_path.parent.mkdir(parents=True, exist_ok=True)
        # A run without approvals (e.g. the reject_all control) still ships an (empty)
        # signatures.jsonl: the package is complete and the verifier can fail closed on absence.
        self._signatures_path.touch(exist_ok=True)

        self._genesis = genesis if genesis is not None else genesis_hash({"system": "ATLAS"})
        self._next_seq = 1
        self._last_hash = self._genesis
        self._records_in_current_session = 0

        # Open & validate / recover torn tail on existing ledger
        outcome = recover_torn_tail(
            self._ledger_path,
            expected_genesis_hash=self._genesis if genesis is not None else None,
        )
        if outcome.valid_records:
            last = outcome.valid_records[-1]
            self._next_seq = last.seq + 1
            self._last_hash = last.hash
        if outcome.truncated_records > 0:
            last_sess = outcome.valid_records[-1].session if outcome.valid_records else 0
            self.append_record(
                session=last_sess,
                record_type=LedgerRecordType.WAL_RECOVERY,
                payload={
                    "truncated_bytes": outcome.truncated_bytes,
                    "truncated_records": outcome.truncated_records,
                },
                fsync=True,
            )

    @property
    def next_seq(self) -> int:
        """Next gap-free sequence number to be assigned."""
        return self._next_seq

    @property
    def last_hash(self) -> str:
        """Hash of the latest appended record (or genesis before seq 1)."""
        return self._last_hash

    @property
    def records_in_session(self) -> int:
        """Number of records written since last SESSION_OPEN."""
        return self._records_in_current_session

    def reset_session_counter(self) -> None:
        """Reset per-session record counter upon SESSION_OPEN."""
        self._records_in_current_session = 0

    def _fsync_file(self, fh: object) -> None:
        flush_fn = getattr(fh, "flush", None)
        if callable(flush_fn):
            flush_fn()
        fileno_fn = getattr(fh, "fileno", None)
        if callable(fileno_fn):
            fd = fileno_fn()
            if isinstance(fd, int):
                os.fsync(fd)

    def append_record(
        self,
        *,
        session: int,
        record_type: LedgerRecordType,
        payload: dict[str, object] | Frozen,
        fsync: bool | None = None,
    ) -> LedgerRecord:
        """Seal and durably append one LedgerRecord to ledger.jsonl."""
        rec = build_ledger_record(
            seq=self._next_seq,
            session=session,
            record_type=record_type,
            payload=payload,
            prev_hash=self._last_hash,
        )
        line = canonical_bytes(rec) + b"\n"
        do_fsync = fsync if fsync is not None else (self._fsync_policy == "every_record")
        with self._ledger_path.open("ab") as fh:
            fh.write(line)
            if do_fsync:
                self._fsync_file(fh)
            else:
                fh.flush()

        self._next_seq += 1
        self._last_hash = rec.hash
        if record_type == LedgerRecordType.SESSION_OPEN:
            self._records_in_current_session = 1
        else:
            self._records_in_current_session += 1
        return rec

    def append_batch(
        self,
        entries: Iterable[tuple[int, LedgerRecordType, dict[str, object] | Frozen]],
    ) -> list[LedgerRecord]:
        """Seal and append a batch of records, honoring per_batch/every_record fsync."""
        sealed: list[LedgerRecord] = []
        lines: list[bytes] = []
        cur_seq = self._next_seq
        cur_prev = self._last_hash

        for sess, rtype, pl in entries:
            rec = build_ledger_record(
                seq=cur_seq,
                session=sess,
                record_type=rtype,
                payload=pl,
                prev_hash=cur_prev,
            )
            sealed.append(rec)
            lines.append(canonical_bytes(rec) + b"\n")
            cur_seq += 1
            cur_prev = rec.hash

        if not sealed:
            return []

        with self._ledger_path.open("ab") as fh:
            if self._fsync_policy == "every_record":
                for line in lines:
                    fh.write(line)
                    self._fsync_file(fh)
            elif self._fsync_policy == "per_batch":
                fh.writelines(lines)
                self._fsync_file(fh)
            else:
                fh.writelines(lines)
                fh.flush()

        for rec in sealed:
            if rec.type == LedgerRecordType.SESSION_OPEN:
                self._records_in_current_session = 1
            else:
                self._records_in_current_session += 1
        self._next_seq = cur_seq
        self._last_hash = cur_prev
        return sealed

    def append_signature(self, envelope: SignatureEnvelope) -> None:
        """Append detached SignatureEnvelope to signatures.jsonl."""
        line = canonical_bytes(envelope) + b"\n"
        with self._signatures_path.open("ab") as fh:
            fh.write(line)
            if self._fsync_policy in ("every_record", "per_batch"):
                self._fsync_file(fh)
            else:
                fh.flush()

    def write_checkpoint(self, *, signer: RunSigner, session: int) -> LedgerRecord:
        """Write signed CHECKPOINT record to ledger and detached checkpoints.jsonl (8.2, 8.3)."""
        if self._next_seq <= 1:
            raise LedgerCorrupt("Cannot write checkpoint before any ledger record exists")
        payload, sidecar = create_checkpoint(
            signer=signer,
            through_seq=self._next_seq - 1,
            through_hash=self._last_hash,
        )
        with self._checkpoints_path.open("ab") as fh:
            fh.write(canonical_bytes(sidecar) + b"\n")
            if self._fsync_policy in ("every_record", "per_batch"):
                self._fsync_file(fh)
            else:
                fh.flush()
        return self.append_record(
            session=session,
            record_type=LedgerRecordType.CHECKPOINT,
            payload=payload,
            fsync=(self._fsync_policy in ("every_record", "per_batch")),
        )

    def evidence_hash(self) -> str:
        """Compute composite evidence hash combining logical hash and sidecars."""
        return compute_evidence_hash(
            logical_ledger_hash=self._last_hash,
            signatures_path=self._signatures_path,
            checkpoints_path=self._checkpoints_path,
        )


def verify_records_state_hashes(
    records: Iterable[LedgerRecord],
    state_by_account: Mapping[str, object],
) -> None:
    """Assert expected state hashes helper placeholder when checking batch invariants."""
    _ = (records, state_by_account)
