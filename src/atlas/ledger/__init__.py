"""Append-only hash-chained ledger writer, reader, recovery, checkpoints, projection, and replay."""

from atlas.ledger.checkpoints import CheckpointEntry, verify_checkpoint_entry
from atlas.ledger.projection import apply_record, build_instrument_metadata, project_all_accounts
from atlas.ledger.reader import read_checkpoints, read_ledger, read_signatures
from atlas.ledger.records import build_ledger_record, compute_record_hash
from atlas.ledger.recovery import recover_torn_tail, truncate_to_last_session_close
from atlas.ledger.replay import ReplayResult, replay_ledger
from atlas.ledger.writer import LedgerWriter, compute_evidence_hash

__all__ = [
    "CheckpointEntry",
    "LedgerWriter",
    "ReplayResult",
    "apply_record",
    "build_instrument_metadata",
    "build_ledger_record",
    "compute_evidence_hash",
    "compute_record_hash",
    "project_all_accounts",
    "read_checkpoints",
    "read_ledger",
    "read_signatures",
    "recover_torn_tail",
    "replay_ledger",
    "truncate_to_last_session_close",
    "verify_checkpoint_entry",
]
