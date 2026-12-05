"""ATLAS exception hierarchy (Section 3.7).

All domain and gate failures fail closed using explicit AtlasError subclasses.
"""


class AtlasError(Exception):
    """Base exception for all ATLAS failures."""


class ContractViolation(AtlasError):
    """Raised when an input, model, or encoding violates a frozen contract."""


class ComplianceUnknown(AtlasError):
    """Raised when required compliance data is missing, stale, or invalid."""


class ApprovalInvalid(AtlasError):
    """Raised when a gate approval fails signature, binding, or freshness checks."""


class LedgerCorrupt(AtlasError):
    """Raised when ledger hash-chain, sequence, or checkpoint verification fails."""


class InvariantViolation(AtlasError):
    """Raised when a system invariant (G1-G8) is violated."""


class UnauthorizedMessage(AtlasError):
    """Raised when an agent sends a disallowed message type (Section 5.10)."""


class DataQualityError(AtlasError):
    """Raised when market or reference data violates integrity constraints."""
