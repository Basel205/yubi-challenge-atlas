"""Malicious or wrong LLM output cannot loosen a client profile (spec 8.10, threat model)."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from atlas.agents.llm_adapter import LiveParser, ParsedConstraints, merge_tighten
from atlas.contracts.clients import ClientProfile

ROOT = Path(__file__).resolve().parents[2]


def _profile() -> ClientProfile:
    raw = json.loads(
        (ROOT / "datasets" / "evaluation" / "sample" / "clients.json").read_text(encoding="utf-8")
    )
    prof = ClientProfile.model_validate(raw[0])
    return prof.model_copy(update={"max_issuer_bps": 1_000, "min_rating_ord": 5})


def test_loosening_any_limit_rejects_the_whole_parse() -> None:
    prof = _profile()
    parsed = ParsedConstraints(max_issuer_bps=5_000, max_sector_bps=1)
    updated, payload, incident = merge_tighten(prof, parsed)
    assert updated is None and payload is None
    assert incident is not None and incident.kind == "LLM_CONSTRAINT_LOOSENING"


def test_worse_rating_floor_is_a_loosening() -> None:
    # Higher rating ordinal is a worse rating, so raising the floor ordinal loosens it.
    _, _, incident = merge_tighten(_profile(), ParsedConstraints(min_rating_ord=9))
    assert incident is not None


def test_tightening_is_applied_with_a_new_version() -> None:
    prof = _profile()
    parsed = ParsedConstraints(max_issuer_bps=500, excluded_issuers=("ISSUER-X",))
    updated, payload, incident = merge_tighten(prof, parsed)
    assert incident is None and updated is not None and payload is not None
    assert updated.max_issuer_bps == 500
    assert "ISSUER-X" in updated.excluded_issuers
    assert updated.profile_version == prof.profile_version + 1


def test_parser_cannot_remove_exclusions() -> None:
    prof = _profile().model_copy(update={"excluded_issuers": ("ISSUER-Y",)})
    updated, _, _ = merge_tighten(prof, ParsedConstraints(excluded_issuers=()))
    assert updated is not None and "ISSUER-Y" in updated.excluded_issuers


def test_out_of_schema_values_are_rejected() -> None:
    with pytest.raises(ValidationError):
        ParsedConstraints(max_issuer_bps=20_000)
    with pytest.raises(ValidationError):
        ParsedConstraints.model_validate({"max_issuer_bps": 100, "permitted_asset_classes": []})


def test_live_parser_is_off_unless_enabled() -> None:
    with pytest.raises(RuntimeError):
        LiveParser().parse("any notes")
