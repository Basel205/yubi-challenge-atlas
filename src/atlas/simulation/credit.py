"""Credit spread, rating migration, and default/recovery simulation (Section 7.5)."""

import math
from collections.abc import Mapping
from typing import Any, cast

import numpy as np

RATING_ORDINALS: dict[str, int] = {
    "SOV": 0,
    "AAA": 1,
    "AA+": 2,
    "AA": 3,
    "AA-": 4,
    "A+": 5,
    "A": 6,
    "A-": 7,
    "BBB+": 8,
    "BBB": 9,
    "BBB-": 10,
    "BB": 11,
    "B": 12,
    "C": 13,
    "D": 14,
}
ORDINAL_TO_RATING: dict[int, str] = {v: k for k, v in RATING_ORDINALS.items()}


class CreditModel:
    """Tracks issuer true vs published ratings, spreads, and defaults."""

    def __init__(self, market_model: Mapping[str, object]) -> None:
        spread_cfg = cast(Mapping[str, Any], market_model["spread"])
        self.base_bps_by_ord: dict[int, float] = {
            RATING_ORDINALS[str(k)]: float(v)
            for k, v in cast(Mapping[str, Any], spread_cfg["base_bps"]).items()
        }
        lm = cast(Mapping[str, Any], spread_cfg["log_multiplier"])
        self.g_kappa: float = float(lm["kappa"])
        self.g_sigma: float = float(lm["sigma"])
        self.g_mu: dict[str, float] = {
            str(k): float(v) for k, v in cast(Mapping[str, Any], lm["mu"]).items()
        }

        idio = cast(Mapping[str, Any], spread_cfg["idiosyncratic"])
        self.u_kappa: float = float(idio["kappa"])
        self.u_sigma_bps: float = float(idio["sigma_bps"])

        credit_cfg = cast(Mapping[str, Any], market_model["credit"])
        self.rating_lag_sessions: int = int(credit_cfg["rating_lag_sessions"])
        self.annual_transition: dict[str, dict[str, float]] = {
            str(reg): {str(k): float(v) for k, v in cast(Mapping[str, Any], tbl).items()}
            for reg, tbl in cast(Mapping[str, Any], credit_cfg["annual_transition"]).items()
        }
        self.annual_pd_bps: dict[int, float] = {
            RATING_ORDINALS[str(k)]: float(v)
            for k, v in cast(Mapping[str, Any], credit_cfg["annual_pd_bps"]).items()
        }
        self.pd_mult: dict[str, float] = {
            str(k): float(v)
            for k, v in cast(Mapping[str, Any], credit_cfg["pd_regime_multiplier"]).items()
        }
        self.recovery_bps: dict[str, int] = {
            str(k): int(v) for k, v in cast(Mapping[str, Any], credit_cfg["recovery_bps"]).items()
        }
        self.recovery_delay_sessions: int = int(credit_cfg["recovery_delay_sessions"])

        self.g_state: float = 0.0
        self.u_state: dict[str, float] = {}
        self.true_issuer_rating: dict[str, int] = {}
        self.published_issuer_rating: dict[str, int] = {}
        self.published_session: dict[str, int] = {}
        self.pending_rating_changes: list[tuple[int, str, int]] = []  # (pub_session, issuer, ord)
        self.defaulted_issuers: dict[
            str, tuple[int, int]
        ] = {}  # issuer -> (recovery_bps, rec_sess)

    def init_issuer(self, issuer_id: str, initial_rating_ord: int) -> None:
        """Initialize issuer spread state and rating if not already registered."""
        if issuer_id not in self.true_issuer_rating:
            self.true_issuer_rating[issuer_id] = initial_rating_ord
            self.published_issuer_rating[issuer_id] = initial_rating_ord
            self.published_session[issuer_id] = 0
            self.u_state[issuer_id] = 0.0

    def step_spreads(
        self,
        regime: str,
        eps_spread: float,
        rng_idio: np.random.Generator,
    ) -> float:
        """Advance common log-spread multiplier g_t and issuer idiosyncratic terms u_{i,t}."""
        self.g_state = (
            self.g_state
            + self.g_kappa * (self.g_mu[regime] - self.g_state)
            + self.g_sigma * eps_spread
        )
        for issuer_id in sorted(self.u_state):
            u_prev = self.u_state[issuer_id]
            shock = float(rng_idio.normal()) * self.u_sigma_bps
            self.u_state[issuer_id] = u_prev + self.u_kappa * (-u_prev) + shock
        return self.g_state

    def step_ratings_and_defaults(
        self,
        session: int,
        regime: str,
        rng_credit: np.random.Generator,
    ) -> tuple[list[tuple[str, int]], list[tuple[str, int, int]]]:
        """Step true rating migrations and default hazards.

        Returns:
          - newly_published: [(issuer_id, new_rating_ord)] becoming visible this session
          - newly_defaulted: [(issuer_id, recovery_bps, recovery_session)]
        """
        trans = self.annual_transition[regime]
        p_down1 = trans["down1"] / 252.0
        p_down2 = trans["down2"] / 252.0
        p_up1 = trans["up1"] / 252.0
        mult = self.pd_mult[regime]

        newly_defaulted: list[tuple[str, int, int]] = []
        for issuer_id in sorted(self.true_issuer_rating):
            cur = self.true_issuer_rating[issuer_id]
            if cur == 0 or issuer_id in self.defaulted_issuers or cur >= 14:
                continue

            # Default draw
            pd_ann = (self.annual_pd_bps.get(cur, 0.0) / 10_000.0) * mult
            pd_ann = min(0.99, max(0.0, pd_ann))
            pd_daily = 1.0 - (1.0 - pd_ann) ** (1.0 / 252.0)
            if float(rng_credit.random()) < pd_daily:
                self.true_issuer_rating[issuer_id] = 14
                rec_bps = self.recovery_bps[regime]
                rec_sess = session + self.recovery_delay_sessions
                self.defaulted_issuers[issuer_id] = (rec_bps, rec_sess)
                self.pending_rating_changes.append((session, issuer_id, 14))
                newly_defaulted.append((issuer_id, rec_bps, rec_sess))
                continue

            # Rating migration draw
            u = float(rng_credit.random())
            new_ord = cur
            if u < p_down2:
                new_ord = min(13, cur + 2)
            elif u < p_down2 + p_down1:
                new_ord = min(13, cur + 1)
            elif u < p_down2 + p_down1 + p_up1:
                new_ord = max(1, cur - 1)

            if new_ord != cur:
                self.true_issuer_rating[issuer_id] = new_ord
                pub_sess = session + self.rating_lag_sessions
                self.pending_rating_changes.append((pub_sess, issuer_id, new_ord))

        newly_published: list[tuple[str, int]] = []
        remaining: list[tuple[int, str, int]] = []
        for pub_sess, issuer_id, new_ord in self.pending_rating_changes:
            if pub_sess <= session:
                self.published_issuer_rating[issuer_id] = new_ord
                self.published_session[issuer_id] = pub_sess
                newly_published.append((issuer_id, new_ord))
            else:
                remaining.append((pub_sess, issuer_id, new_ord))
        self.pending_rating_changes = remaining
        return newly_published, newly_defaulted

    def apply_forced_downgrade(self, issuer_id: str, notches: int, session: int) -> int:
        """Apply immediate scenario rating downgrade on both true and published ratings."""
        cur = self.true_issuer_rating[issuer_id]
        if cur == 0:
            return cur
        new_ord = min(13, max(1, cur + notches))
        self.true_issuer_rating[issuer_id] = new_ord
        self.published_issuer_rating[issuer_id] = new_ord
        self.published_session[issuer_id] = session
        return new_ord

    def apply_forced_default(self, issuer_id: str, regime: str, session: int) -> tuple[int, int]:
        """Force immediate default from scenario overlay."""
        self.true_issuer_rating[issuer_id] = 14
        self.published_issuer_rating[issuer_id] = 14
        self.published_session[issuer_id] = session
        rec_bps = self.recovery_bps[regime]
        rec_sess = session + self.recovery_delay_sessions
        self.defaulted_issuers[issuer_id] = (rec_bps, rec_sess)
        return rec_bps, rec_sess

    def spread_bps(self, issuer_id: str, spread_mult: float = 1.0) -> float:
        """Compute current issuer credit spread in bps."""
        rating = self.true_issuer_rating.get(issuer_id, 1)
        if rating == 0:
            return 0.0
        base = self.base_bps_by_ord.get(rating, 60.0)
        raw = base * math.exp(self.g_state) * spread_mult + self.u_state.get(issuer_id, 0.0)
        return max(0.0, raw)
