"""Client profile schema, feasibility, and contradiction checks (Section 7.8)."""

from dataclasses import dataclass

from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import AssetClass
from atlas.contracts.instruments import InstrumentBook


@dataclass(frozen=True, slots=True)
class ProfileValidationIssue:
    """Detected feasibility or contradiction issue on a ClientProfile."""

    client_id: str
    code: str
    detail: str


def validate_client_profile(
    profile: ClientProfile,
    book: InstrumentBook,
) -> list[ProfileValidationIssue]:
    """Check profile feasibility and detect contradictory constraints (EDGE01)."""
    issues: list[ProfileValidationIssue] = []

    if (
        profile.min_liquid_bps is not None
        and profile.min_liquid_bps == 10_000
        and (
            profile.monthly_income_target_paise > 0
            or profile.permitted_asset_classes == (AssetClass.GSEC,)
        )
    ):
        issues.append(
            ProfileValidationIssue(
                client_id=profile.client_id,
                code="OBJECTIVE_UNATTAINABLE",
                detail=(
                    "min_liquid_bps=10000 with positive income target or GSEC-only "
                    "constraint admits all-cash only and cannot satisfy income objective"
                ),
            )
        )

    if (
        profile.min_liquid_bps is not None
        and profile.max_growth_bps is not None
        and profile.min_liquid_bps + profile.max_growth_bps > 10_000
        and not any(book[i].liquidity_tier <= 2 and book[i].is_growth for i in book.ids())
    ):
        issues.append(
            ProfileValidationIssue(
                client_id=profile.client_id,
                code="INFEASIBLE_CAPS",
                detail="min_liquid_bps + max_growth_bps leaves insufficient room",
            )
        )

    for inst_id, _ in profile.initial_holdings:
        if inst_id not in book:
            issues.append(
                ProfileValidationIssue(
                    client_id=profile.client_id,
                    code="UNKNOWN_INITIAL_HOLDING",
                    detail=f"Initial holding {inst_id} not found in InstrumentBook",
                )
            )

    return issues
