"""Client profile and scheduled withdrawal contracts (Sections 5.3 and 19.2, FROZEN)."""

from typing import Self

from pydantic import Field, model_validator

from atlas.contracts.base import AtlasInt, AtlasStr, Frozen, NonEmptyStr
from atlas.contracts.enums import AssetClass


class ScheduledWithdrawal(Frozen):
    """Scheduled client cash outflow (Section 5.3, updated in v1.1)."""

    session: AtlasInt = Field(ge=0)
    amount_paise: AtlasInt = Field(gt=0)
    available_session: AtlasInt

    @model_validator(mode="after")
    def _validate_availability(self) -> Self:
        if self.available_session > self.session:
            raise ValueError(
                f"available_session ({self.available_session}) must be <= session ({self.session})"
            )
        return self


class ClientProfile(Frozen):
    """Frozen client profile and mandate specification (Section 5.3)."""

    client_id: NonEmptyStr
    profile_version: AtlasInt = Field(ge=1)
    archetype: NonEmptyStr
    effective_from_session: AtlasInt = Field(ge=0)
    valid_until_session: AtlasInt | None
    risk_tier: AtlasInt = Field(ge=1, le=6)
    horizon_months: AtlasInt = Field(ge=1)
    initial_cash_paise: AtlasInt = Field(ge=0)
    initial_holdings: tuple[tuple[NonEmptyStr, AtlasInt], ...]
    permitted_asset_classes: tuple[AssetClass, ...]
    excluded_issuers: tuple[NonEmptyStr, ...]
    excluded_sectors: tuple[NonEmptyStr, ...]
    min_rating_ord: AtlasInt | None = Field(ge=0, le=14)
    max_tenor_months: AtlasInt | None = Field(ge=1)
    max_issuer_bps: AtlasInt | None = Field(ge=0, le=10_000)
    max_sector_bps: AtlasInt | None = Field(ge=0, le=10_000)
    max_instrument_bps: AtlasInt | None = Field(ge=0, le=10_000)
    max_growth_bps: AtlasInt | None = Field(ge=0, le=10_000)
    max_lowrated_bps: AtlasInt | None = Field(ge=0, le=10_000)
    max_illiquid_bps: AtlasInt | None = Field(ge=0, le=10_000)
    min_liquid_bps: AtlasInt | None = Field(ge=0, le=10_000)
    max_duration_milli: AtlasInt | None = Field(ge=0)
    liquidity_coverage_sessions: AtlasInt = Field(ge=0)
    scheduled_withdrawals: tuple[ScheduledWithdrawal, ...]
    monthly_income_target_paise: AtlasInt = Field(ge=0)
    cvar_limit_bps: AtlasInt | None = Field(ge=0)
    cost_budget_bps_per_year: AtlasInt | None = Field(ge=0)
    cure_window_sessions: AtlasInt = Field(ge=0)
    exit_deadline_sessions: AtlasInt = Field(ge=0)
    notes: AtlasStr

    @model_validator(mode="after")
    def _validate_profile(self) -> Self:
        if (
            self.valid_until_session is not None
            and self.valid_until_session < self.effective_from_session
        ):
            raise ValueError(
                f"valid_until_session ({self.valid_until_session}) must be >= "
                f"effective_from_session ({self.effective_from_session})"
            )

        seen_instruments: set[str] = set()
        for inst_id, qty in self.initial_holdings:
            if qty <= 0:
                raise ValueError(
                    f"initial_holdings quantity for {inst_id!r} must be positive, got {qty}"
                )
            if inst_id in seen_instruments:
                raise ValueError(f"Duplicate instrument_id in initial_holdings: {inst_id!r}")
            seen_instruments.add(inst_id)

        if len(set(self.permitted_asset_classes)) != len(self.permitted_asset_classes):
            raise ValueError("permitted_asset_classes must not contain duplicates")
        if len(set(self.excluded_issuers)) != len(self.excluded_issuers):
            raise ValueError("excluded_issuers must not contain duplicates")
        if len(set(self.excluded_sectors)) != len(self.excluded_sectors):
            raise ValueError("excluded_sectors must not contain duplicates")
        return self
