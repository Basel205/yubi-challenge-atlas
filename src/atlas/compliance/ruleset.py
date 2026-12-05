"""Versioned ruleset loading, effective threshold resolution, and active manager (6.1, 6.7)."""

from collections.abc import Iterable, Mapping
from pathlib import Path

import yaml

from atlas.contracts.clients import ClientProfile
from atlas.contracts.rules import RuleDef, RuleSetDef
from atlas.core.errors import ContractViolation


def load_ruleset(path: Path) -> RuleSetDef:
    """Load and validate a YAML ruleset definition."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return RuleSetDef.model_validate(raw)


def load_rulesets(paths: Iterable[Path]) -> dict[int, RuleSetDef]:
    """Load ruleset versions keyed by integer version."""
    loaded: dict[int, RuleSetDef] = {}
    for p in paths:
        rs = load_ruleset(p)
        if rs.version in loaded:
            raise ContractViolation(f"Duplicate ruleset version {rs.version} in {p}")
        loaded[rs.version] = rs
    return loaded


def stricter_cap(client_val: int | None, global_val: int | None) -> int | None:
    """Stricter upper bound is the minimum of non-None thresholds."""
    vals = [v for v in (client_val, global_val) if v is not None]
    return min(vals) if vals else None


def stricter_floor(client_val: int | None, global_val: int | None) -> int | None:
    """Stricter lower bound is the maximum of non-None thresholds."""
    vals = [v for v in (client_val, global_val) if v is not None]
    return max(vals) if vals else None


def rule_lookup(ruleset: RuleSetDef, rule_id: str) -> RuleDef | None:
    """Safely look up a RuleDef by id, returning None if absent."""
    try:
        return ruleset.rule_by_id(rule_id)
    except KeyError:
        return None


def effective_rule_limit(rule: RuleDef, profile: ClientProfile, ruleset: RuleSetDef) -> int | None:
    """Resolve effective numeric threshold (stricter of client and global) for rule."""
    cval_raw: object = (
        getattr(profile, rule.client_param) if rule.client_param is not None else None
    )
    gval_raw: object = (
        getattr(ruleset.globals, rule.global_param) if rule.global_param is not None else None
    )
    cval: int | None = (
        cval_raw if isinstance(cval_raw, int) and not isinstance(cval_raw, bool) else None
    )
    gval: int | None = (
        gval_raw if isinstance(gval_raw, int) and not isinstance(gval_raw, bool) else None
    )
    if rule.id == "R16":
        return stricter_floor(cval, gval)
    return stricter_cap(cval, gval)


def rule_enabled(ruleset: RuleSetDef, rule_id: str) -> RuleDef | None:
    """Return RuleDef if defined and enabled in ruleset, else None."""
    r = rule_lookup(ruleset, rule_id)
    if r is None or not r.enabled:
        return None
    return r


class RulesetManager:
    """Tracks active ruleset and pending announced ruleset versions across sessions."""

    def __init__(self, rulesets_by_version: Mapping[int, RuleSetDef]) -> None:
        if not rulesets_by_version:
            raise ContractViolation("At least one ruleset version is required")
        self._versions: dict[int, RuleSetDef] = dict(rulesets_by_version)
        first_ver = min(self._versions)
        self.active: RuleSetDef = self._versions[first_ver]
        self.pending: RuleSetDef | None = None
        self.announced_at: int | None = None
        self.effective_at: int | None = None

    @property
    def versions(self) -> dict[int, RuleSetDef]:
        """All loaded ruleset definitions by version."""
        return self._versions

    def announce(self, version: int, *, announced_session: int, effective_session: int) -> None:
        """Record RULESET_ANNOUNCED for future version."""
        if version not in self._versions:
            raise ContractViolation(f"Unknown ruleset version {version} announced")
        self.pending = self._versions[version]
        self.announced_at = announced_session
        self.effective_at = effective_session

    def activate(self, version: int) -> RuleSetDef:
        """Activate a ruleset version (step 1 of session) and clear matching pending entry."""
        if version not in self._versions:
            raise ContractViolation(f"Unknown ruleset version {version} activated")
        self.active = self._versions[version]
        if self.pending is not None and self.pending.version == version:
            self.pending = None
            self.announced_at = None
            self.effective_at = None
        return self.active
