"""Regression tests for defects found in the full sample run on 2026-12-05.

1. Profile updates built with ``model_copy(update=...)`` skipped validation, so raw
   strings reached enum fields and the Profiling agent crashed at session 250.
2. Optimization triggers re-fired every session: ``CREDIT_EVENT`` on any rating change
   (not only a held issuer, 8.7), event triggers on the whole event history, and level
   triggers (AT_RISK, utilization, drift) while the condition persisted. The sample run
   needed about 41 LP solves per session against a budget of 3,000 per run (8.11).
3. One account's Step 5 exception aborted the whole run instead of failing closed (P6).
"""

import pytest

from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import AssetClass, ComplianceState
from atlas.contracts.events import Event, EventType
from atlas.core.errors import InvariantViolation
from atlas.domain.account import AccountState, Position
from atlas.optimization.triggers import evaluate_optimization_triggers
from atlas.orchestration import parallel


def _profile() -> ClientProfile:
    return ClientProfile(
        client_id="C001",
        profile_version=1,
        archetype="BALANCED",
        effective_from_session=0,
        valid_until_session=None,
        risk_tier=4,
        horizon_months=60,
        initial_cash_paise=90_000_000,
        initial_holdings=(("INS001", 100),),
        permitted_asset_classes=(AssetClass.GSEC, AssetClass.CORP_BOND),
        excluded_issuers=(),
        excluded_sectors=(),
        min_rating_ord=9,
        max_tenor_months=120,
        max_issuer_bps=2500,
        max_sector_bps=4000,
        max_instrument_bps=2500,
        max_growth_bps=2000,
        max_lowrated_bps=4000,
        max_illiquid_bps=2000,
        min_liquid_bps=500,
        max_duration_milli=7000,
        liquidity_coverage_sessions=21,
        scheduled_withdrawals=(),
        monthly_income_target_paise=0,
        cvar_limit_bps=600,
        cost_budget_bps_per_year=75,
        cure_window_sessions=10,
        exit_deadline_sessions=20,
        notes="",
    )


def _account() -> AccountState:
    return AccountState(
        account_id="C001",
        version=1,
        profile=_profile(),
        cash_paise=90_000_000,
        positions={
            "INS001": Position(
                instrument_id="INS001",
                quantity=100,
                carrying_value_paise=10_000_000,
                acquired_session=0,
            )
        },
        receivables=[],
        journal={},
        compliance_state=ComplianceState.COMPLIANT,
        breach_origin=None,
        breach_since_session=None,
        grandfather_baseline={},
        last_cure_attempt_session=None,
        infeasible_streak=0,
        cum_cost_paise=0,
    )


def test_revalidated_profile_update_coerces_enum_strings() -> None:
    prof = _profile()
    raw_update = {"permitted_asset_classes": ["GSEC"], "profile_version": 2}
    updated = ClientProfile.model_validate({**prof.model_dump(), **raw_update})
    assert updated.permitted_asset_classes == (AssetClass.GSEC,)
    assert all(isinstance(ac, AssetClass) for ac in updated.permitted_asset_classes)


def _rating_event(instrument_id: str) -> Event:
    return Event(
        event_id="EV-0010-RATING_CHANGED-00001",
        type=EventType.RATING_CHANGED,
        event_session=10,
        available_session=10,
        account_id=None,
        instrument_id=instrument_id,
        payload={"new_rating_ord": 8},
    )


@pytest.mark.parametrize(
    ("event_instrument", "expected"),
    [("INS001", True), ("INS999", False)],
)
def test_credit_event_only_for_held_issuer(event_instrument: str, expected: bool) -> None:
    triggers = evaluate_optimization_triggers(
        session=10,
        account_index=3,
        account=_account(),
        held_issuers={"ISS01"},
        events=[_rating_event(event_instrument)],
        current_weights_bps={"INS001": 1000, "CASH": 9000},
        target_weights_bps={"INS001": 1000, "CASH": 9000},
        nav_paise=100_000_000,
        issuer_of={"INS001": "ISS01", "INS999": "ISS99"},
    )
    assert ("CREDIT_EVENT" in triggers) is expected


def test_step5_exception_fails_closed_with_incident(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(task: object) -> object:
        raise AttributeError("'str' object has no attribute 'value'")

    monkeypatch.setattr(parallel, "_evaluate_account_task", _boom)

    class _Task:
        account = _account()

    res = parallel._evaluate_chunk([_Task()])  # type: ignore[list-item]
    assert len(res) == 1
    assert res[0].account_id == "C001"
    assert res[0].proposals == ()
    assert [inc.kind for inc in res[0].incidents] == ["DECISION_PIPELINE_ERROR"]
    assert "AttributeError" in res[0].incidents[0].details


def test_step5_invariant_violation_still_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(task: object) -> object:
        raise InvariantViolation("trial balance not zero")

    monkeypatch.setattr(parallel, "_evaluate_account_task", _boom)

    class _Task:
        account = _account()

    with pytest.raises(InvariantViolation):
        parallel._evaluate_chunk([_Task()])  # type: ignore[list-item]


def test_historic_events_do_not_retrigger() -> None:
    old = _rating_event("INS001")  # available at session 10
    triggers = evaluate_optimization_triggers(
        session=11,
        account_index=3,
        account=_account(),
        held_issuers={"ISS01"},
        events=[old],
        current_weights_bps={"INS001": 1000, "CASH": 9000},
        target_weights_bps={"INS001": 1000, "CASH": 9000},
        nav_paise=100_000_000,
        issuer_of={"INS001": "ISS01"},
    )
    assert "CREDIT_EVENT" not in triggers


def test_utilization_on_target_does_not_trigger() -> None:
    # On target (no drift) at 99% utilization: re-solving would return the same target.
    triggers = evaluate_optimization_triggers(
        session=13,
        account_index=3,
        account=_account(),
        held_issuers={"ISS01"},
        events=[],
        current_weights_bps={"INS001": 2475, "CASH": 7525},
        target_weights_bps={"INS001": 2475, "CASH": 7525},
        nav_paise=100_000_000,
        max_utilization_bps=9900,
        at_risk_bps=9000,
    )
    assert triggers == []


@pytest.mark.parametrize(("session", "fires"), [(13, True), (14, False)])
def test_drift_rechecked_on_staggered_cadence(session: int, fires: bool) -> None:
    # account_index 3, cadence 5: level conditions are checked when session % 5 == 3.
    triggers = evaluate_optimization_triggers(
        session=session,
        account_index=3,
        account=_account(),
        held_issuers={"ISS01"},
        events=[],
        current_weights_bps={"INS001": 3000, "CASH": 7000},
        target_weights_bps={"INS001": 1000, "CASH": 9000},
        nav_paise=100_000_000,
        max_utilization_bps=9900,
        at_risk_bps=9000,
    )
    assert ("DRIFT" in triggers) is fires
    assert ("UTILIZATION_AT_RISK" in triggers) is fires


def test_preannounced_event_triggers_when_it_takes_effect() -> None:
    deposit = Event(
        event_id="EV-0021-CLIENT_DEPOSIT-00001",
        type=EventType.CLIENT_DEPOSIT,
        event_session=21,
        available_session=0,
        account_id="C001",
        instrument_id=None,
        payload={"amount_paise": 30_000_000},
    )
    kwargs: dict[str, object] = {
        "account_index": 3,
        "account": _account(),
        "held_issuers": {"ISS01"},
        "events": [deposit],
        "current_weights_bps": {"INS001": 1000, "CASH": 9000},
        "target_weights_bps": {"INS001": 1000, "CASH": 9000},
        "nav_paise": 100_000_000,
    }
    assert "INFLOW" in evaluate_optimization_triggers(session=21, **kwargs)  # type: ignore[arg-type]
    assert "INFLOW" not in evaluate_optimization_triggers(session=22, **kwargs)  # type: ignore[arg-type]
