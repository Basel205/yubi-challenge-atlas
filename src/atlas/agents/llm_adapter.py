"""Schema-validated LLM/recorded profile constraint parser and merge_tighten (8.10)."""

import hashlib
import os
from pathlib import Path
from typing import Protocol

from pydantic import Field

from atlas.contracts.base import AtlasInt, Frozen, NonEmptyStr
from atlas.contracts.clients import ClientProfile
from atlas.contracts.events import ProfileUpdatedPayload
from atlas.contracts.ledger_records import IncidentPayload
from atlas.core.hashing import canonical_hash


class ParsedConstraints(Frozen):
    """Strict pydantic schema for constraints extracted from client profile notes."""

    risk_tier: AtlasInt | None = Field(default=None, ge=1, le=6)
    min_rating_ord: AtlasInt | None = Field(default=None, ge=0, le=14)
    max_tenor_months: AtlasInt | None = Field(default=None, ge=1)
    max_duration_milli: AtlasInt | None = Field(default=None, ge=0)
    max_instrument_bps: AtlasInt | None = Field(default=None, ge=0, le=10_000)
    max_issuer_bps: AtlasInt | None = Field(default=None, ge=0, le=10_000)
    max_sector_bps: AtlasInt | None = Field(default=None, ge=0, le=10_000)
    max_growth_bps: AtlasInt | None = Field(default=None, ge=0, le=10_000)
    max_lowrated_bps: AtlasInt | None = Field(default=None, ge=0, le=10_000)
    max_illiquid_bps: AtlasInt | None = Field(default=None, ge=0, le=10_000)
    min_liquid_bps: AtlasInt | None = Field(default=None, ge=0, le=10_000)
    excluded_issuers: tuple[NonEmptyStr, ...] = ()
    excluded_sectors: tuple[NonEmptyStr, ...] = ()


class ProfileParser(Protocol):
    """Protocol for parsing free-text client notes into candidate tightened constraints."""

    parser_id: str

    def parse(self, notes: str) -> ParsedConstraints | None: ...


class NullParser:
    """Default deterministic offline no-op parser."""

    parser_id: str = "null_parser_v1"

    def parse(self, notes: str) -> ParsedConstraints | None:
        return None


class RecordedParser:
    """Deterministic fixture parser keyed by sha256(notes) in llm_fixtures dir."""

    def __init__(
        self,
        fixtures_dir: Path | str = Path("datasets/synthetic/llm_fixtures"),
        parser_id: str = "recorded_parser_v1",
    ) -> None:
        self._dir = Path(fixtures_dir)
        self.parser_id = parser_id

    def parse(self, notes: str) -> ParsedConstraints | None:
        if not notes.strip():
            return None
        digest = hashlib.sha256(notes.encode("utf-8")).hexdigest()
        fpath = self._dir / f"{digest}.json"
        if not fpath.exists():
            return None
        import json

        raw = json.loads(fpath.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or "parsed" not in raw:
            return None
        return ParsedConstraints.model_validate(raw["parsed"])


class LiveParser:
    """Opt-in live LLM parser (never active unless --live-llm and API key are set)."""

    def __init__(self, *, enabled: bool = False, model: str = "gemini-2.5-flash") -> None:
        self._enabled = enabled
        self._model = model
        self.parser_id = f"live_{model}"

    def parse(self, notes: str) -> ParsedConstraints | None:
        if not self._enabled:
            raise RuntimeError("LiveParser requires explicit --live-llm enablement")
        api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("LiveParser requires GEMINI_API_KEY or OPENAI_API_KEY")
        # Not invoked during deterministic offline CI runs
        return None


def merge_tighten(
    profile: ClientProfile,
    parsed: ParsedConstraints,
    *,
    source: str = "llm_notes_parser",
    parser_id: str = "recorded_parser_v1",
    raw_notes: str | None = None,
) -> tuple[ClientProfile | None, ProfileUpdatedPayload | None, IncidentPayload | None]:
    """Validate and merge tightened constraints into ClientProfile (version + 1).

    If ANY field in `parsed` loosens an existing limit on `profile`, reject the entire
    result and return (None, None, IncidentPayload).
    """
    violations: list[str] = []

    upper_bound_fields: tuple[tuple[str, int | None, int | None], ...] = (
        ("risk_tier", parsed.risk_tier, profile.risk_tier),
        ("min_rating_ord", parsed.min_rating_ord, profile.min_rating_ord),
        ("max_tenor_months", parsed.max_tenor_months, profile.max_tenor_months),
        ("max_duration_milli", parsed.max_duration_milli, profile.max_duration_milli),
        ("max_instrument_bps", parsed.max_instrument_bps, profile.max_instrument_bps),
        ("max_issuer_bps", parsed.max_issuer_bps, profile.max_issuer_bps),
        ("max_sector_bps", parsed.max_sector_bps, profile.max_sector_bps),
        ("max_growth_bps", parsed.max_growth_bps, profile.max_growth_bps),
        ("max_lowrated_bps", parsed.max_lowrated_bps, profile.max_lowrated_bps),
        ("max_illiquid_bps", parsed.max_illiquid_bps, profile.max_illiquid_bps),
    )

    updates: dict[str, object] = {}
    for fname, p_val, cur_val in upper_bound_fields:
        if p_val is not None:
            if cur_val is not None and p_val > cur_val:
                violations.append(f"{fname}: parsed {p_val} > current {cur_val}")
            elif cur_val is None or p_val < cur_val:
                updates[fname] = p_val

    if parsed.min_liquid_bps is not None:
        if profile.min_liquid_bps is not None and parsed.min_liquid_bps < profile.min_liquid_bps:
            violations.append(
                f"min_liquid_bps: parsed {parsed.min_liquid_bps} < current {profile.min_liquid_bps}"
            )
        elif profile.min_liquid_bps is None or parsed.min_liquid_bps > profile.min_liquid_bps:
            updates["min_liquid_bps"] = parsed.min_liquid_bps

    if violations:
        notes_src = profile.notes if raw_notes is None else raw_notes
        input_prefix = hashlib.sha256(notes_src.encode("utf-8")).hexdigest()[:12]
        inc = IncidentPayload(
            kind="LLM_CONSTRAINT_LOOSENING",
            account_id=profile.client_id,
            details=(
                f"Rejected loosened constraint parse for {profile.client_id} "
                f"({parser_id}, hash={input_prefix}): " + "; ".join(violations)
            ),
        )
        return None, None, inc

    merged_issuers = tuple(sorted(set(profile.excluded_issuers) | set(parsed.excluded_issuers)))
    if merged_issuers != profile.excluded_issuers:
        updates["excluded_issuers"] = merged_issuers

    merged_sectors = tuple(sorted(set(profile.excluded_sectors) | set(parsed.excluded_sectors)))
    if merged_sectors != profile.excluded_sectors:
        updates["excluded_sectors"] = merged_sectors

    notes_src = profile.notes if raw_notes is None else raw_notes
    input_hash = hashlib.sha256(notes_src.encode("utf-8")).hexdigest()
    result_hash = canonical_hash(parsed.model_dump(mode="json"))

    if not updates:
        return profile, None, None

    new_version = profile.profile_version + 1
    updates["profile_version"] = new_version
    # Re-validate: model_copy(update=...) would skip contract validation of parsed values.
    updated_profile = ClientProfile.model_validate({**profile.model_dump(), **updates})
    payload = ProfileUpdatedPayload(
        profile_version=new_version,
        source=source,
        parser_id=parser_id,
        input_hash=input_hash,
        result_hash=result_hash,
    )
    return updated_profile, payload, None
