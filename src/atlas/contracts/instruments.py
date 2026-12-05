"""Instrument and InstrumentBook contracts (Sections 5.2, 6.9, and 19.2, FROZEN)."""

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
        # Inconsistent dates (maturity_date < issue_date) are quarantined at InstrumentBook load.
        return self


def _quarantine_reason(inst: Instrument) -> str | None:
    if (
        inst.issue_date is not None
        and inst.maturity_date is not None
        and inst.maturity_date < inst.issue_date
    ):
        return "MATURITY_BEFORE_ISSUE"
    if (
        inst.asset_class
        in {AssetClass.GSEC, AssetClass.TBILL, AssetClass.CORP_BOND, AssetClass.NCD}
        and inst.maturity_date is None
    ):
        return "MISSING_MATURITY_DATE"
    if inst.coupon_frequency > 0 and inst.day_count is None:
        return "MISSING_DAY_COUNT"
    return None


class InstrumentBook(Frozen):
    """Sorted mapping of instrument_id -> Instrument with data-quality quarantine (5.2, 19.2)."""

    instruments: dict[NonEmptyStr, Instrument]
    quarantined: dict[NonEmptyStr, NonEmptyStr] = Field(default_factory=dict)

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

        detected: dict[str, str] = dict(self.quarantined)
        for key in sorted_items:
            if key not in detected:
                reason = _quarantine_reason(sorted_items[key])
                if reason is not None:
                    detected[key] = reason
            elif key not in sorted_items:
                raise ValueError(f"Quarantined id {key!r} not in instruments")

        for q_id in list(detected):
            if q_id not in sorted_items:
                raise ValueError(f"Quarantined id {q_id!r} not in instruments")

        sorted_quarantined = {k: detected[k] for k in sorted(detected)}
        object.__setattr__(self, "quarantined", sorted_quarantined)
        return self

    @classmethod
    def from_instruments(cls, instruments: Iterable[Instrument]) -> Self:
        """Build a sorted InstrumentBook, detecting duplicates and quarantining anomalies."""
        by_id: dict[str, Instrument] = {}
        quarantined: dict[str, str] = {}
        for inst in instruments:
            if inst.instrument_id in by_id:
                raise ValueError(f"Duplicate instrument_id in InstrumentBook: {inst.instrument_id}")
            by_id[inst.instrument_id] = inst
            reason = _quarantine_reason(inst)
            if reason is not None:
                quarantined[inst.instrument_id] = reason
        return cls(
            instruments={k: by_id[k] for k in sorted(by_id)},
            quarantined={k: quarantined[k] for k in sorted(quarantined)},
        )

    def is_quarantined(self, instrument_id: str) -> bool:
        """Return True iff instrument_id failed structural/date consistency checks."""
        return instrument_id in self.quarantined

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
