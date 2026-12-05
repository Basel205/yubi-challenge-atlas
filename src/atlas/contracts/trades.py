"""Trade leg and atomic trade basket contracts (Section 5.7, FROZEN)."""

from typing import Self

from pydantic import Field, model_validator

from atlas.contracts.base import AtlasInt, Frozen, NonEmptyStr, PositivePriceDecimal
from atlas.contracts.enums import Purpose, Side


class TradeLeg(Frozen):
    """Single leg of a proposed trade basket (Section 5.7)."""

    instrument_id: NonEmptyStr
    side: Side
    quantity: AtlasInt = Field(gt=0)
    limit_price: PositivePriceDecimal


class TradeBasket(Frozen):
    """Atomic trade basket proposal (Section 5.7)."""

    basket_id: NonEmptyStr
    account_id: NonEmptyStr
    agent_id: NonEmptyStr
    purpose: Purpose
    legs: tuple[TradeLeg, ...] = Field(min_length=1, max_length=20)
    based_on_account_version: AtlasInt = Field(ge=0)
    based_on_snapshot_id: NonEmptyStr
    idempotency_key: NonEmptyStr
    trigger_codes: tuple[NonEmptyStr, ...]

    @model_validator(mode="after")
    def _validate_basket(self) -> Self:
        if self.idempotency_key != self.basket_id:
            raise ValueError(
                f"idempotency_key ({self.idempotency_key!r}) must equal "
                f"basket_id ({self.basket_id!r})"
            )

        seen_instruments: set[str] = set()
        for leg in self.legs:
            if leg.instrument_id in seen_instruments:
                raise ValueError(
                    f"Duplicate instrument_id {leg.instrument_id!r} in basket legs "
                    "(legs must be unique per (instrument_id, side) and not on both sides)"
                )
            seen_instruments.add(leg.instrument_id)
        return self
