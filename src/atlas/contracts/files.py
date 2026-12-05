"""Output evidence-package file contracts (Sections 4.3, 5.12, 11.1, and 19.2)."""

from typing import Literal

from pydantic import Field

from atlas.contracts.base import AtlasInt, Frozen, NonEmptyStr, PositivePriceDecimal
from atlas.contracts.enums import BreachOrigin, ComplianceState, Side


class RunManifest(Frozen):
    """Manifest describing a complete ATLAS run and provenance (Section 11.1)."""

    atlas_version: NonEmptyStr
    git_commit: NonEmptyStr
    uv_lock_hash: NonEmptyStr
    config_hash: NonEmptyStr
    ruleset_hashes: dict[NonEmptyStr, NonEmptyStr]
    instrument_book_hash: NonEmptyStr
    client_set_hash: NonEmptyStr
    master_seed: AtlasInt
    workers: AtlasInt = Field(ge=1)
    fsync_policy: Literal["every_record", "per_batch", "none"]
    num_sessions: AtlasInt = Field(ge=1)
    num_accounts: AtlasInt = Field(ge=1)
    start_wall_clock: NonEmptyStr
    end_wall_clock: NonEmptyStr
    python_version: NonEmptyStr
    platform: NonEmptyStr
    key_id: NonEmptyStr
    logical_ledger_hash: NonEmptyStr
    evidence_hash: NonEmptyStr
    status: Literal["OK", "FAILED_INVARIANT", "ERROR"]


class SummaryCounters(Frozen):
    """Compliance counters reported in summary.json (Sections 2.3 and 11.1)."""

    executed_unsuitable_trades: AtlasInt = Field(ge=0)
    unauthorized_executions: AtlasInt = Field(ge=0)
    unmanaged_passive_breaches: AtlasInt = Field(ge=0)
    passive_breach_sessions: AtlasInt = Field(ge=0)
    escalated_accounts: AtlasInt = Field(ge=0)
    infeasible_accounts: AtlasInt = Field(ge=0)
    rejected_proposals: dict[NonEmptyStr, AtlasInt]


class SummaryAudit(Frozen):
    """Audit outcomes in summary.json (Section 11.1)."""

    ledger_verification: Literal["PASS", "FAIL"]
    replay: Literal["PASS", "FAIL"]
    nav_reconciliation: Literal["PASS", "FAIL"]


class SummaryFile(Frozen):
    """Top-level summary.json evidence contract (Section 11.1)."""

    counters: SummaryCounters
    portfolio: dict[NonEmptyStr, float | int | str | None]
    system: dict[NonEmptyStr, float | int | str | None]
    audit: SummaryAudit


class ClientResultFile(Frozen):
    """Per-client entry in client_results.json (Section 11.1)."""

    client_id: NonEmptyStr
    archetype: NonEmptyStr
    initial_nav_paise: AtlasInt
    final_nav_paise: AtlasInt
    metrics: dict[NonEmptyStr, float | int | str | None]
    states_visited: tuple[ComplianceState, ...]
    breach_sessions: AtlasInt = Field(ge=0)
    cases: tuple[NonEmptyStr, ...]


class TradeHistoryRow(Frozen):
    """Single executed leg entry in trade_history.jsonl (Section 11.1)."""

    session: AtlasInt = Field(ge=0)
    account_id: NonEmptyStr
    basket_id: NonEmptyStr
    approval_id: NonEmptyStr
    instrument_id: NonEmptyStr
    side: Side
    quantity: AtlasInt = Field(gt=0)
    exec_price: PositivePriceDecimal
    gross_paise: AtlasInt = Field(ge=0)
    fee_paise: AtlasInt = Field(ge=0)
    net_paise: AtlasInt = Field(ge=0)


class ComplianceEventRow(Frozen):
    """Compliance lifecycle / rejection row in compliance_events.jsonl (Section 11.1)."""

    session: AtlasInt = Field(ge=0)
    account_id: NonEmptyStr
    event_kind: Literal["STATE_TRANSITION", "VERDICT_REJECT", "PREFILTER_DROP"]
    from_state: ComplianceState | None = None
    to_state: ComplianceState | None = None
    origin: BreachOrigin | None = None
    basket_id: NonEmptyStr | None = None
    details: tuple[NonEmptyStr, ...] = ()
