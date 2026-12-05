"""Ruleset definition contracts (Section 6.7, Appendix A, Section 19.2, FROZEN)."""

from typing import Literal, Self

from pydantic import AliasChoices, Field, model_validator

from atlas.contracts.base import AtlasBool, AtlasInt, Frozen, NonEmptyStr
from atlas.contracts.enums import OnChange
from atlas.contracts.results import RuleUnit
from atlas.core.hashing import canonical_hash

RulePhase = Literal["trade", "state", "execution", "clearing", "lifecycle"]
RuleClass = Literal["hard", "soft"]


class RuleGlobals(Frozen):
    """Global ruleset parameters from policies/ruleset_vN.yaml (Appendix A)."""

    global_min_rating_ord: AtlasInt | None = Field(ge=0, le=14)
    global_max_tenor_months: AtlasInt | None = Field(ge=1)
    global_max_issuer_bps: AtlasInt | None = Field(ge=0, le=10_000)
    global_max_sector_bps: AtlasInt | None = Field(ge=0, le=10_000)
    global_max_instrument_bps: AtlasInt | None = Field(ge=0, le=10_000)
    global_max_growth_bps: AtlasInt | None = Field(ge=0, le=10_000)
    global_max_lowrated_bps: AtlasInt | None = Field(ge=0, le=10_000)
    global_max_illiquid_bps: AtlasInt | None = Field(ge=0, le=10_000)
    global_min_liquid_bps: AtlasInt | None = Field(ge=0, le=10_000)
    global_max_duration_milli: AtlasInt | None = Field(ge=0)
    global_max_cvar_bps: AtlasInt | None = Field(default=None, ge=0)
    lowrated_threshold_ord: AtlasInt = Field(ge=0, le=14)
    at_risk_bps: AtlasInt = Field(ge=0, le=10_000)
    infeasible_after_sessions: AtlasInt = Field(ge=1)


class RuleDef(Frozen):
    """Definition of a single compliance rule in a ruleset (Appendix A)."""

    id: NonEmptyStr
    version: AtlasInt = Field(ge=1)
    name: NonEmptyStr
    phase: tuple[RulePhase, ...] = Field(min_length=1)
    class_: RuleClass = Field(
        validation_alias=AliasChoices("class", "class_"),
        serialization_alias="class",
    )
    prefilter: AtlasBool
    enabled: AtlasBool
    client_param: NonEmptyStr | None
    global_param: NonEmptyStr | None
    unit: RuleUnit
    on_change: OnChange
    cure_window_sessions: AtlasInt | None = Field(ge=0)
    exit_deadline_sessions: AtlasInt | None = Field(ge=0)

    @model_validator(mode="after")
    def _validate_rule_def(self) -> Self:
        if len(set(self.phase)) != len(self.phase):
            raise ValueError(f"Duplicate phases in RuleDef {self.id}: {self.phase}")
        if self.global_param is not None and self.global_param not in RuleGlobals.model_fields:
            raise ValueError(
                f"RuleDef {self.id} references unknown global_param {self.global_param!r}"
            )
        return self


class RuleSetDef(Frozen):
    """Complete versioned ruleset contract (Section 6.7, Appendix A, FROZEN)."""

    ruleset_id: NonEmptyStr
    version: AtlasInt = Field(ge=1)
    announced_session: AtlasInt = Field(ge=0)
    effective_session: AtlasInt = Field(ge=0)
    pre_effective_purchase_block: AtlasBool
    globals: RuleGlobals
    rules: tuple[RuleDef, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_ruleset(self) -> Self:
        if self.effective_session < self.announced_session:
            raise ValueError(
                f"effective_session ({self.effective_session}) must be >= "
                f"announced_session ({self.announced_session})"
            )
        seen_ids: set[str] = set()
        for rule in self.rules:
            if rule.id in seen_ids:
                raise ValueError(f"Duplicate rule id in RuleSetDef: {rule.id}")
            seen_ids.add(rule.id)
        return self

    def rule_by_id(self, rule_id: str) -> RuleDef:
        """Look up a RuleDef by id, raising KeyError if missing."""
        for rule in self.rules:
            if rule.id == rule_id:
                return rule
        raise KeyError(rule_id)

    def ruleset_hash(self) -> str:
        """Compute canonical SHA-256 hash of the parsed ruleset (Appendix A)."""
        return canonical_hash(self)
