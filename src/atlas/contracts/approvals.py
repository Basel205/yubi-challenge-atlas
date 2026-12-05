"""Signed gate approval contracts (Section 5.9, FROZEN)."""

from typing import Self

from pydantic import Field, model_validator

from atlas.contracts.base import AtlasInt, Frozen, NonEmptyStr, PositivePriceDecimal
from atlas.contracts.enums import Side


class ApprovedLeg(Frozen):
    """Single approved leg matching the evaluated basket leg (Section 5.9)."""

    instrument_id: NonEmptyStr
    side: Side
    quantity: AtlasInt = Field(gt=0)
    limit_price: PositivePriceDecimal


class ApprovalPayload(Frozen):
    """Gate-minted approval payload bound to account, ruleset, and snapshot (Section 5.9)."""

    approval_id: NonEmptyStr
    basket_id: NonEmptyStr
    account_id: NonEmptyStr
    account_version: AtlasInt = Field(ge=0)
    ruleset_id: NonEmptyStr
    ruleset_version: AtlasInt = Field(ge=1)
    ruleset_hash: NonEmptyStr
    market_snapshot_id: NonEmptyStr
    legs: tuple[ApprovedLeg, ...] = Field(min_length=1, max_length=20)
    reservation_ids: tuple[NonEmptyStr, ...]
    nonce: NonEmptyStr
    issued_session: AtlasInt = Field(ge=0)
    expires_session: AtlasInt = Field(ge=0)
    evidence_hash: NonEmptyStr

    @model_validator(mode="after")
    def _validate_approval(self) -> Self:
        if self.expires_session < self.issued_session:
            raise ValueError(
                f"expires_session ({self.expires_session}) must be >= "
                f"issued_session ({self.issued_session})"
            )
        seen_instruments: set[str] = set()
        for leg in self.legs:
            if leg.instrument_id in seen_instruments:
                raise ValueError(
                    f"Duplicate instrument_id {leg.instrument_id!r} in ApprovalPayload.legs"
                )
            seen_instruments.add(leg.instrument_id)
        return self


class SignatureEnvelope(Frozen):
    """Ed25519 signature envelope stored separately from the logical ledger (Section 5.9, D6)."""

    approval_id: NonEmptyStr
    payload_hash: NonEmptyStr
    signature_b64: NonEmptyStr
    key_id: NonEmptyStr
