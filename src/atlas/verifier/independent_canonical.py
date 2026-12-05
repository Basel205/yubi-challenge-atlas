"""Verifier-owned canonical JSON and ledger hashing; deliberately not imported from core."""

import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Never


def _normalise(value: object) -> object:
    if isinstance(value, float):
        raise ValueError("float is not valid in canonical evidence")
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        if abs(value) >= 2**53:
            raise ValueError("unsafe integer in canonical evidence")
        return value
    if isinstance(value, (list, tuple)):
        return [_normalise(item) for item in value]
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise ValueError("canonical object keys must be strings")
        return {key: _normalise(value[key]) for key in sorted(value)}
    if hasattr(value, "model_dump"):
        return _normalise(value.model_dump(mode="json", by_alias=True))
    _unreachable(value)


def _unreachable(value: object) -> Never:
    raise TypeError(f"Unsupported canonical value: {type(value).__name__}")


def canonical_bytes(value: object) -> bytes:
    """Return exact UTF-8 canonical JSON used for independent chain recomputation."""
    encoded = json.dumps(
        _normalise(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return encoded.encode("utf-8")


def sha256_hex(value: bytes) -> str:
    """Return lowercase SHA-256 hex digest."""
    return hashlib.sha256(value).hexdigest()


def genesis_hash() -> str:
    """Return the fixed ATLAS run genesis hash (ledger schema version 2, ADR-0010)."""
    header = {"system": "ATLAS", "schema_version": 2}
    return sha256_hex(b"ATLAS-LEDGER-v1\x00GENESIS" + canonical_bytes(header))


def record_hash(
    *, seq: int, session: int, record_type: str, payload: dict[str, object], prev_hash: str
) -> str:
    """Recompute a ledger record hash using raw previous digest bytes."""
    body = {
        "seq": seq,
        "session": session,
        "type": record_type,
        "payload": payload,
        "prev_hash": prev_hash,
    }
    return sha256_hex(b"ATLAS-LEDGER-v1\x00" + bytes.fromhex(prev_hash) + canonical_bytes(body))
