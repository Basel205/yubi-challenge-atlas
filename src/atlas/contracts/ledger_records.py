"""Ledger record envelope and record-type contracts (Section 5.11, FROZEN)."""

from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from atlas.contracts.base import (
    AtlasInt,
    Frozen,
    NonEmptyStr,
    validate_no_floats_or_unsafe_types,
)


class LedgerRecordType(StrEnum):
    """Ledger record types defined in Section 5.11.

    Note: Section 5.11 uses 'RECOVERY' for both default recovery postings and
    WAL torn-tail truncation records; see docs/SPEC_GAPS.md.
    """

    RUN_HEADER = "RUN_HEADER"
    SESSION_OPEN = "SESSION_OPEN"
    EVENT_APPLIED = "EVENT_APPLIED"
    RULESET_ACTIVATED = "RULESET_ACTIVATED"
    VALUATION = "VALUATION"
    SWEEP = "SWEEP"
    STATE_TRANSITION = "STATE_TRANSITION"
    PROPOSAL = "PROPOSAL"
    PREFILTER_DROP = "PREFILTER_DROP"
    LIQUIDITY_CLEARED = "LIQUIDITY_CLEARED"
    VERDICT = "VERDICT"
    APPROVAL = "APPROVAL"
    TXN = "TXN"
    EXEC_REJECTED = "EXEC_REJECTED"
    CASE_OPENED = "CASE_OPENED"
    CASE_UPDATED = "CASE_UPDATED"
    SETTLEMENT = "SETTLEMENT"
    COUPON = "COUPON"
    MATURITY = "MATURITY"
    RECOVERY = "RECOVERY"
    SESSION_CLOSE = "SESSION_CLOSE"
    CHECKPOINT = "CHECKPOINT"
    INCIDENT = "INCIDENT"


class LedgerRecord(Frozen):
    """Hash-chained ledger record envelope (Section 5.11)."""

    seq: AtlasInt = Field(ge=1)
    session: AtlasInt = Field(ge=0)
    type: LedgerRecordType
    payload: dict[NonEmptyStr, object]
    prev_hash: NonEmptyStr
    hash: NonEmptyStr

    @model_validator(mode="after")
    def _validate_payload(self) -> Self:
        validate_no_floats_or_unsafe_types(self.payload, path="ledger_record.payload")
        return self
