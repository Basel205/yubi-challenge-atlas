"""Compliance rule evaluation results and basket verdict contracts (Section 5.8, FROZEN)."""

from typing import Literal, Self

from pydantic import Field, model_validator

from atlas.contracts.base import AtlasBool, AtlasInt, AtlasStr, Frozen, NonEmptyStr
from atlas.contracts.enums import RuleStatus


class RuleResult(Frozen):
    """Tri-state evaluation result for a single (rule_id, key) component (Section 5.8)."""

    rule_id: NonEmptyStr
    rule_version: AtlasInt = Field(ge=1)
    key: AtlasStr
    status: RuleStatus
    applicable: AtlasBool
    measure: AtlasInt | None
    limit: AtlasInt | None
    violation: AtlasInt = Field(ge=0)
    unit: NonEmptyStr
    reason_code: NonEmptyStr

    @model_validator(mode="after")
    def _validate_invariants(self) -> Self:
        if not self.applicable and self.status != RuleStatus.PASS:
            raise ValueError(
                f"Inapplicable rule {self.rule_id} must have status PASS, got {self.status}"
            )
        if self.status in (RuleStatus.PASS, RuleStatus.UNKNOWN) and self.violation != 0:
            raise ValueError(
                f"RuleResult with status {self.status} must have violation == 0, "
                f"got {self.violation}"
            )
        return self


class BasketVerdict(Frozen):
    """Authoritative compliance gate verdict for a TradeBasket (Section 5.8)."""

    basket_id: NonEmptyStr
    decision: Literal["APPROVE", "REJECT"]
    cure_mode: AtlasBool
    before: tuple[RuleResult, ...]
    after: tuple[RuleResult, ...]
    failed: tuple[NonEmptyStr, ...]
    evidence_hash: NonEmptyStr

    @model_validator(mode="after")
    def _validate_sorted_results(self) -> Self:
        before_keys = [(r.rule_id, r.key) for r in self.before]
        if before_keys != sorted(before_keys):
            raise ValueError("BasketVerdict.before must be sorted by (rule_id, key)")
        after_keys = [(r.rule_id, r.key) for r in self.after]
        if after_keys != sorted(after_keys):
            raise ValueError("BasketVerdict.after must be sorted by (rule_id, key)")
        return self
