"""SHA-256 domain-separated hashing and ledger chaining helpers (Section 3.5, FROZEN)."""

import hashlib
from typing import Final

from atlas.core.canonical import canonical_bytes
from atlas.core.errors import ContractViolation

PREFIX_LEDGER: Final[bytes] = b"ATLAS-LEDGER-v1\x00"
PREFIX_APPROVAL: Final[bytes] = b"ATLAS-APPROVAL-v1\x00"
PREFIX_CHECKPOINT: Final[bytes] = b"ATLAS-CHECKPOINT-v1\x00"
PREFIX_STATE: Final[bytes] = b"ATLAS-STATE-v1\x00"

_GENESIS_MARKER: Final[bytes] = b"GENESIS"


def sha256_bytes(data: bytes) -> bytes:
    """Return raw 32-byte SHA-256 digest."""
    return hashlib.sha256(data).digest()


def sha256_hex(data: bytes) -> str:
    """Return lowercase 64-character hex SHA-256 digest."""
    return hashlib.sha256(data).hexdigest()


def canonical_hash(obj: object) -> str:
    """Compute sha256(canonical_bytes(obj)) as lowercase hex."""
    return sha256_hex(canonical_bytes(obj))


def domain_hash(prefix: bytes, obj: object) -> str:
    """Compute sha256(prefix || canonical_bytes(obj)) as lowercase hex."""
    return sha256_hex(prefix + canonical_bytes(obj))


def genesis_hash(run_header: object) -> str:
    """Compute genesis hash_0 = sha256(PREFIX_LEDGER || b"GENESIS" || canonical(run_header))."""
    return sha256_hex(PREFIX_LEDGER + _GENESIS_MARKER + canonical_bytes(run_header))


def chain_hash(prev_hash_hex: str, record_without_hash: object) -> str:
    """Compute ledger hash_n = sha256(PREFIX_LEDGER || hash_{n-1}_bytes || canonical(record)).

    Validates that prev_hash_hex decodes to exactly 32 raw digest bytes.
    """
    if not isinstance(prev_hash_hex, str) or len(prev_hash_hex) != 64:
        raise ContractViolation(
            f"prev_hash_hex must be a 64-char hex string, got {prev_hash_hex!r}"
        )
    try:
        prev_bytes = bytes.fromhex(prev_hash_hex)
    except ValueError as exc:
        raise ContractViolation(f"Invalid hex in prev_hash_hex: {prev_hash_hex!r}") from exc
    if len(prev_bytes) != 32:
        raise ContractViolation(f"Decoded prev_hash must be 32 bytes, got {len(prev_bytes)}")

    return sha256_hex(PREFIX_LEDGER + prev_bytes + canonical_bytes(record_without_hash))
