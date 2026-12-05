"""Ledger record envelope, postings, and typed payloads (Sections 5.11, 8.2, 19.2)."""

from enum import StrEnum
from typing import Final, Literal, Self

from pydantic import AliasChoices, Field, model_validator

from atlas.contracts.approvals import ApprovalPayload
from atlas.contracts.base import (
    AtlasBool,
    AtlasInt,
    AtlasStr,
    BigInt,
    Frozen,
    NonEmptyStr,
    PositivePriceDecimal,
    validate_no_floats_or_unsafe_types,
)
from atlas.contracts.enums import BreachOrigin, ComplianceState, Side
from atlas.contracts.events import Event
from atlas.contracts.results import BasketVerdict, Case, RuleResult, RuleUnit
from atlas.contracts.trades import TradeBasket


class LedgerRecordType(StrEnum):
    """Ledger record types defined in Sections 5.11, 8.2, and 19.2."""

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
    SOFT_ALERT = "SOFT_ALERT"
    CASE_OPENED = "CASE_OPENED"
    CASE_UPDATED = "CASE_UPDATED"
    SETTLEMENT = "SETTLEMENT"
    COUPON = "COUPON"
    MATURITY = "MATURITY"
    RECOVERY_PAYMENT = "RECOVERY_PAYMENT"
    SESSION_CLOSE = "SESSION_CLOSE"
    CHECKPOINT = "CHECKPOINT"
    INCIDENT = "INCIDENT"
    WAL_RECOVERY = "WAL_RECOVERY"


class PostingEntry(Frozen):
    """Single debit or credit line within an accounting Posting (Section 8.2)."""

    name: NonEmptyStr
    side: Literal["DR", "CR"]
    amount_paise: AtlasInt = Field(ge=0)


class Posting(Frozen):
    """Balanced double-entry posting for a single account (Section 8.2)."""

    account_id: NonEmptyStr
    entries: tuple[PostingEntry, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_balanced(self) -> Self:
        dr = sum(e.amount_paise for e in self.entries if e.side == "DR")
        cr = sum(e.amount_paise for e in self.entries if e.side == "CR")
        if dr != cr:
            raise ValueError(f"Unbalanced posting for {self.account_id}: DR={dr} != CR={cr}")
        return self


class RunHeaderPayload(Frozen):
    """Payload for RUN_HEADER (Section 8.2).

    Key material (``key_id``, ``public_key_hex``) is deliberately absent (ADR-0010): the run
    key is ephemeral, so putting it in the chain would change the logical hash on every run.
    """

    schema_version: AtlasInt = Field(ge=1)
    master_seed: AtlasInt
    config_hash: NonEmptyStr
    ruleset_hashes: dict[NonEmptyStr, NonEmptyStr]
    instrument_book_hash: NonEmptyStr
    client_set_hash: NonEmptyStr
    calendar_hash: NonEmptyStr
    fsync_policy: Literal["every_record", "per_batch", "none"]
    num_sessions: AtlasInt = Field(ge=1)


class SessionOpenPayload(Frozen):
    """Payload for SESSION_OPEN (Section 8.2)."""

    date: NonEmptyStr
    snapshot_id: NonEmptyStr
    snapshot_hash: NonEmptyStr


class EventAppliedPayload(Frozen):
    """Payload for EVENT_APPLIED (Sections 8.2 and 19.1 GAP-018)."""

    event: Event
    account_id: NonEmptyStr | None
    version_after: AtlasInt | None = Field(ge=0)
    state_hash_after: NonEmptyStr | None
    applied_paise: AtlasInt | None = Field(default=None, ge=0)
    shortfall_paise: AtlasInt | None = Field(default=None, ge=0)


class BaselineChangeEntry(Frozen):
    """Single baseline change inside RULESET_ACTIVATED (Section 8.2)."""

    account_id: NonEmptyStr
    key: NonEmptyStr
    baseline: BigInt


class RulesetActivatedPayload(Frozen):
    """Payload for RULESET_ACTIVATED (Section 8.2)."""

    ruleset_id: NonEmptyStr
    version: AtlasInt = Field(ge=1)
    ruleset_hash: NonEmptyStr
    baseline_changes: tuple[BaselineChangeEntry, ...]
    state_hash_after: dict[NonEmptyStr, NonEmptyStr]


class SettlementPayload(Frozen):
    """Payload for SETTLEMENT (Section 8.2)."""

    account_id: NonEmptyStr
    receivable_id: NonEmptyStr
    amount_paise: AtlasInt = Field(ge=0)
    postings: tuple[Posting, ...]
    version_after: AtlasInt = Field(ge=0)
    state_hash_after: NonEmptyStr


class CorporateActionCashPayload(Frozen):
    """Payload for COUPON, MATURITY, and RECOVERY_PAYMENT (Section 8.2)."""

    account_id: NonEmptyStr
    instrument_id: NonEmptyStr
    quantity: AtlasInt = Field(ge=0)
    amount_paise: AtlasInt = Field(ge=0)
    postings: tuple[Posting, ...]
    version_after: AtlasInt = Field(ge=0)
    state_hash_after: NonEmptyStr


class ValuationPositionEntry(Frozen):
    """Per-position valuation output inside VALUATION (Section 8.2)."""

    instrument_id: NonEmptyStr
    value_paise: AtlasInt = Field(ge=0)
    carrying_value_paise_after: AtlasInt = Field(ge=0)


class ValuationPayload(Frozen):
    """Payload for VALUATION (Section 8.2)."""

    account_id: NonEmptyStr
    nav_paise: AtlasInt
    cash_paise: AtlasInt = Field(ge=0)
    holdings_value_paise: AtlasInt = Field(ge=0)
    receivables_paise: AtlasInt = Field(ge=0)
    valuation_uncertain: AtlasBool
    markdown_total_paise: AtlasInt = Field(ge=0)
    positions: tuple[ValuationPositionEntry, ...]
    mark_posting: Posting | None
    state_hash_after: NonEmptyStr


class SweepPayload(Frozen):
    """Payload for SWEEP (Section 8.2)."""

    account_id: NonEmptyStr
    state: ComplianceState
    origin: BreachOrigin | None
    failing: tuple[NonEmptyStr, ...]
    unknown: tuple[NonEmptyStr, ...]
    results: tuple[RuleResult, ...]
    state_hash_after: NonEmptyStr


class StateTransitionPayload(Frozen):
    """Payload for STATE_TRANSITION (Section 8.2)."""

    account_id: NonEmptyStr
    from_state: ComplianceState = Field(
        validation_alias=AliasChoices("from", "from_state"),
        serialization_alias="from",
    )
    to: ComplianceState
    origin: BreachOrigin | None
    reason: NonEmptyStr


class ProposalPayload(Frozen):
    """Payload for PROPOSAL (Section 8.2)."""

    basket: TradeBasket
    agent_trace: tuple[NonEmptyStr, ...]
    selected: AtlasBool
    drop_reason: NonEmptyStr | None


class PrefilterDropPayload(Frozen):
    """Payload for PREFILTER_DROP (Section 8.2)."""

    basket_id: NonEmptyStr
    failing: tuple[NonEmptyStr, ...]


class LiquidityDemandEntry(Frozen):
    """Demand entry in LIQUIDITY_CLEARED (Section 8.2)."""

    account_id: NonEmptyStr
    basket_id: NonEmptyStr
    requested: AtlasInt = Field(gt=0)


class LiquidityAllocationEntry(Frozen):
    """Allocation entry in LIQUIDITY_CLEARED (Section 8.2)."""

    account_id: NonEmptyStr
    basket_id: NonEmptyStr
    allocated: AtlasInt = Field(ge=0)


class LiquidityClearedPayload(Frozen):
    """Payload for LIQUIDITY_CLEARED (Section 8.2)."""

    instrument_id: NonEmptyStr
    side: Side
    session_capacity_units: AtlasInt = Field(ge=0)
    demands: tuple[LiquidityDemandEntry, ...]
    allocations: tuple[LiquidityAllocationEntry, ...]
    cursor_before: AtlasStr
    cursor_after: AtlasStr


class VerdictPayload(Frozen):
    """Payload for VERDICT (Section 8.2)."""

    verdict: BasketVerdict
    allocated_basket: TradeBasket


class ApprovalRecordPayload(Frozen):
    """Payload for APPROVAL (Section 8.2)."""

    payload: ApprovalPayload
    payload_hash: NonEmptyStr


class TxnLegEntry(Frozen):
    """Executed leg record inside TXN (Section 8.2)."""

    instrument_id: NonEmptyStr
    side: Side
    quantity: AtlasInt = Field(gt=0)
    exec_price: PositivePriceDecimal
    gross_paise: AtlasInt = Field(ge=0)
    penalty_paise: AtlasInt = Field(ge=0)
    fee_paise: AtlasInt = Field(ge=0)
    net_paise: AtlasInt = Field(ge=0)


class TxnPayload(Frozen):
    """Payload for TXN (Section 8.2)."""

    approval_id: NonEmptyStr
    basket_id: NonEmptyStr
    account_id: NonEmptyStr
    legs: tuple[TxnLegEntry, ...] = Field(min_length=1)
    postings: tuple[Posting, ...]
    version_after: AtlasInt = Field(ge=0)
    state_hash_after: NonEmptyStr


class ExecRejectedPayload(Frozen):
    """Payload for EXEC_REJECTED (Section 8.2)."""

    approval_id: NonEmptyStr
    basket_id: NonEmptyStr
    account_id: NonEmptyStr
    failed_check: NonEmptyStr


class SoftAlertPayload(Frozen):
    """Payload for SOFT_ALERT (Section 8.2)."""

    account_id: NonEmptyStr
    rule_id: NonEmptyStr
    measure: BigInt
    limit: BigInt
    unit: RuleUnit


class CaseRecordPayload(Frozen):
    """Payload for CASE_OPENED and CASE_UPDATED (Section 8.2)."""

    case: Case


class TrialBalanceTotals(Frozen):
    """Total debits and credits at SESSION_CLOSE (Section 8.2)."""

    debits: BigInt
    credits: BigInt


class SessionClosePayload(Frozen):
    """Payload for SESSION_CLOSE (Section 8.2)."""

    account_hashes: dict[NonEmptyStr, NonEmptyStr]
    trial_balance: TrialBalanceTotals
    records_in_session: AtlasInt = Field(ge=0)


class CheckpointPayload(Frozen):
    """Payload for CHECKPOINT (Section 8.2; ``key_id`` removed by ADR-0010).

    The signature and ``key_id`` live only in the ``checkpoints.jsonl`` sidecar.
    """

    through_seq: AtlasInt = Field(ge=1)
    through_hash: NonEmptyStr


class IncidentPayload(Frozen):
    """Payload for INCIDENT (Section 8.2)."""

    kind: NonEmptyStr
    account_id: NonEmptyStr | None
    details: NonEmptyStr


class WalRecoveryPayload(Frozen):
    """Payload for WAL_RECOVERY (Section 8.2)."""

    truncated_bytes: AtlasInt = Field(ge=0)
    truncated_records: AtlasInt = Field(ge=0)


LEDGER_PAYLOAD_MODELS: Final[dict[LedgerRecordType, type[Frozen]]] = {
    LedgerRecordType.RUN_HEADER: RunHeaderPayload,
    LedgerRecordType.SESSION_OPEN: SessionOpenPayload,
    LedgerRecordType.EVENT_APPLIED: EventAppliedPayload,
    LedgerRecordType.RULESET_ACTIVATED: RulesetActivatedPayload,
    LedgerRecordType.VALUATION: ValuationPayload,
    LedgerRecordType.SWEEP: SweepPayload,
    LedgerRecordType.STATE_TRANSITION: StateTransitionPayload,
    LedgerRecordType.PROPOSAL: ProposalPayload,
    LedgerRecordType.PREFILTER_DROP: PrefilterDropPayload,
    LedgerRecordType.LIQUIDITY_CLEARED: LiquidityClearedPayload,
    LedgerRecordType.VERDICT: VerdictPayload,
    LedgerRecordType.APPROVAL: ApprovalRecordPayload,
    LedgerRecordType.TXN: TxnPayload,
    LedgerRecordType.EXEC_REJECTED: ExecRejectedPayload,
    LedgerRecordType.SOFT_ALERT: SoftAlertPayload,
    LedgerRecordType.CASE_OPENED: CaseRecordPayload,
    LedgerRecordType.CASE_UPDATED: CaseRecordPayload,
    LedgerRecordType.SETTLEMENT: SettlementPayload,
    LedgerRecordType.COUPON: CorporateActionCashPayload,
    LedgerRecordType.MATURITY: CorporateActionCashPayload,
    LedgerRecordType.RECOVERY_PAYMENT: CorporateActionCashPayload,
    LedgerRecordType.SESSION_CLOSE: SessionClosePayload,
    LedgerRecordType.CHECKPOINT: CheckpointPayload,
    LedgerRecordType.INCIDENT: IncidentPayload,
    LedgerRecordType.WAL_RECOVERY: WalRecoveryPayload,
}


class LedgerRecord(Frozen):
    """Hash-chained ledger record envelope with typed payload validation (Sections 5.11, 8.2)."""

    seq: AtlasInt = Field(ge=1)
    session: AtlasInt = Field(ge=0)
    type: LedgerRecordType
    payload: dict[NonEmptyStr, object]
    prev_hash: NonEmptyStr
    hash: NonEmptyStr

    @model_validator(mode="after")
    def _validate_payload(self) -> Self:
        validate_no_floats_or_unsafe_types(self.payload, path="ledger_record.payload")
        model_cls = LEDGER_PAYLOAD_MODELS[self.type]
        parsed = model_cls.model_validate(self.payload)
        normalized = parsed.model_dump(mode="json", by_alias=True)
        object.__setattr__(self, "payload", normalized)
        return self

    def typed_payload(self) -> Frozen:
        """Parse and return the strongly-typed ledger payload model."""
        return LEDGER_PAYLOAD_MODELS[self.type].model_validate(self.payload)
