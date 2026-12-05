"""Instrument and InstrumentBook contracts (Section 5.2, FROZEN)."""

from collections.abc import Iterable, Iterator
from typing import Literal, Self

from pydantic import Field, model_validator

from atlas.contracts.base import (
    AtlasBool,
    AtlasDate,
    AtlasInt,
    Frozen,
    NonEmptyStr,
    NonNegativeRateDecimal,
)
from atlas.contracts.enums import AssetClass, PriceBasis, price_basis_for


class FundModel(Frozen):
    """Modeled risk and credit parameters for fund instruments."""

    modeled_duration_milli: AtlasInt = Field(ge=0)
    modeled_spread_duration_milli: AtlasInt = Field(ge=0)
    credit_quality_ord: AtlasInt | None = Field(ge=0, le=14)


class Instrument(Frozen):
    """Frozen instrument master contract (Section 5.2)."""

    instrument_id: NonEmptyStr
    name: NonEmptyStr
    asset_class: AssetClass
    issuer_id: NonEmptyStr
    sector: NonEmptyStr
    rating_applicable: AtlasBool
    initial_rating_ord: AtlasInt | None = Field(ge=0, le=14)
    risk_level: AtlasInt = Field(ge=1, le=6)
    liquidity_tier: AtlasInt = Field(ge=1, le=4)
    is_growth: AtlasBool
    issuer_exempt: AtlasBool
    instrument_exempt: AtlasBool
    face_value_paise: AtlasInt = Field(ge=0)
    lot_size: AtlasInt = Field(ge=1)
    min_ticket_paise: AtlasInt = Field(ge=0)
    issue_date: AtlasDate | None
    maturity_date: AtlasDate | None
    coupon_rate: NonNegativeRateDecimal | None
    coupon_frequency: AtlasInt
    day_count: Literal["30/360", "ACT/365F"] | None
    fd_rate: NonNegativeRateDecimal | None
    fd_premature_penalty_bps: AtlasInt | None = Field(ge=0, le=10_000)
    fund_model: FundModel | None

    @property
    def price_basis(self) -> PriceBasis:
        """Derived pricing basis from asset_class."""
        return price_basis_for(self.asset_class)

    @model_validator(mode="after")
    def _validate_structure(self) -> Self:
        if self.coupon_frequency not in {0, 1, 2, 4, 12}:
            raise ValueError(
                f"coupon_frequency must be one of 0, 1, 2, 4, 12; got {self.coupon_frequency}"
            )
        basis = self.price_basis
        if basis == PriceBasis.PER_UNIT_PAISE and self.face_value_paise != 0:
            raise ValueError(
                f"{self.asset_class} uses PER_UNIT_PAISE and must have face_value_paise == 0"
            )
        if basis == PriceBasis.PER_100_FACE and self.face_value_paise <= 0:
            raise ValueError(
                f"{self.asset_class} uses PER_100_FACE and must have face_value_paise > 0"
            )
        # Note: Do not reject maturity_date < issue_date here so data_quality can
        # detect and quarantine inconsistent instrument records per Section 6.9.
        return self


class InstrumentBook(Frozen):
    """Sorted mapping of instrument_id -> Instrument (Section 5.2)."""

    instruments: dict[NonEmptyStr, Instrument]

    @model_validator(mode="after")
    def _validate_and_sort(self) -> Self:
        for key, inst in self.instruments.items():
            if key != inst.instrument_id:
                raise ValueError(
                    f"InstrumentBook key {key!r} does not match "
                    f"instrument_id {inst.instrument_id!r}"
                )
        sorted_items = {k: self.instruments[k] for k in sorted(self.instruments)}
        object.__setattr__(self, "instruments", sorted_items)
        return self

    @classmethod
    def from_instruments(cls, instruments: Iterable[Instrument]) -> Self:
        """Build a sorted InstrumentBook, rejecting duplicate instrument IDs."""
        by_id: dict[str, Instrument] = {}
        for inst in instruments:
            if inst.instrument_id in by_id:
                raise ValueError(f"Duplicate instrument_id in InstrumentBook: {inst.instrument_id}")
            by_id[inst.instrument_id] = inst
        return cls(instruments={k: by_id[k] for k in sorted(by_id)})

    def __getitem__(self, instrument_id: str) -> Instrument:
        return self.instruments[instrument_id]

    def __contains__(self, instrument_id: object) -> bool:
        return instrument_id in self.instruments

    def __len__(self) -> int:
        return len(self.instruments)

    def __iter__(self) -> Iterator[str]:  # type: ignore[override]
        return iter(self.instruments)

    def get(self, instrument_id: str) -> Instrument | None:
        """Return Instrument for instrument_id, or None if absent."""
        return self.instruments.get(instrument_id)

    def ids(self) -> tuple[str, ...]:
        """Return sorted instrument IDs."""
        return tuple(self.instruments.keys())
