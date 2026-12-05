"""Agent protocols, immutable context, and shared trace helpers (Section 8.6)."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.results import BasketVerdict, StateEvaluation
from atlas.contracts.rules import RuleSetDef
from atlas.contracts.trades import TradeBasket
from atlas.core.rng import StreamFactory
from atlas.domain.account import AccountState
from atlas.domain.market import AgentView
from atlas.optimization.scenarios import ScenarioMatrix

DryRunBasketFn = Callable[[AccountState, TradeBasket], BasketVerdict]
MaxBuyQtyFn = Callable[[AccountState, str], int]
MaxSellQtyFn = Callable[[AccountState, str], int]


@dataclass(frozen=True, slots=True)
class AgentContext:
    """Immutable per-account session inputs provided to decision agents (8.6, 8.9)."""

    session: int
    session_date: date
    account_index: int
    account: AccountState
    book: InstrumentBook
    view: AgentView
    ruleset: RuleSetDef
    pending_ruleset: RuleSetDef | None
    optimizer_cfg: Mapping[str, object]
    costs_config: Mapping[str, object]
    policy_portfolios: Mapping[str, object]
    scenarios: ScenarioMatrix
    stream_factory: StreamFactory
    state_eval: StateEvaluation
    nav_paise: int
    previous_target_weights_bps: Mapping[str, int]
    strategy: str
    dry_run_fn: DryRunBasketFn
    max_buy_qty_fn: MaxBuyQtyFn
    max_sell_qty_fn: MaxSellQtyFn
    pending_cash_purpose: bool = False
    has_cash_inflow_or_settlement: bool = False

    def archetype_name(self) -> str:
        """Return the free-form profile archetype (including unseen OOS labels)."""
        return self.account.profile.archetype


class Agent(Protocol):
    """Pure decision agent interface."""

    role: str
    name: str


def trace_step(step: str, detail: str) -> str:
    """Create canonical ASCII trace entry."""
    return f"{step}:{detail}"
