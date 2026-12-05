"""Fallback valuation marks and data-quality policy wrapper (Sections 6.9, 8.8)."""

from collections.abc import Mapping

from atlas.contracts.instruments import InstrumentBook
from atlas.domain.account import AccountState
from atlas.domain.market import MarketSnapshot
from atlas.domain.valuation import ValuationSnapshot, value_account


def apply_valuation_policy(
    state: AccountState,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    *,
    session: int,
    costs_config: Mapping[str, object] | None = None,
) -> ValuationSnapshot:
    """Apply Section 6.9 fallback valuation marks using optional costs_liquidity config."""
    if costs_config is None:
        return value_account(state, book, snapshot, session=session)

    raw_haircuts = costs_config.get("liquid_haircut_bps")
    haircuts: dict[int, int] | None = None
    if isinstance(raw_haircuts, Mapping):
        haircuts = {int(k): int(v) for k, v in raw_haircuts.items()}

    raw_stale = costs_config.get("stale_after_sessions")
    stale_map: dict[str, int] | None = None
    if isinstance(raw_stale, Mapping):
        stale_map = {str(k): int(v) for k, v in raw_stale.items()}

    max_age = int(str(costs_config.get("max_valuation_age_sessions", 20)))
    per_sess = int(str(costs_config.get("stale_markdown_bps_per_session", 10)))
    cap_bps = int(str(costs_config.get("stale_markdown_cap_bps", 300)))

    return value_account(
        state,
        book,
        snapshot,
        session=session,
        liquid_haircut_bps=haircuts,
        stale_after_sessions=stale_map,
        max_valuation_age_sessions=max_age,
        stale_markdown_bps_per_session=per_sess,
        stale_markdown_cap_bps=cap_bps,
    )
