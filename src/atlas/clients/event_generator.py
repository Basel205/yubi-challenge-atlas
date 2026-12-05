"""Seeded client deposit and profile-change event generator (Section 7.7)."""

from collections.abc import Sequence

from atlas.contracts.clients import ClientProfile
from atlas.contracts.events import Event, EventType
from atlas.core.ids import event_id
from atlas.core.rng import StreamFactory
from atlas.simulation.scenario_overlay import ScenarioOverlay


def generate_client_events(
    stream_factory: StreamFactory,
    profiles: Sequence[ClientProfile],
    versioned_profiles: dict[str, dict[int, ClientProfile]],
    *,
    num_sessions: int = 500,
    scenario: ScenarioOverlay | None = None,
) -> list[Event]:
    """Generate deterministic deposit and profile-update events per client (Section 7.7).

    Scheduled withdrawals already sit on ClientProfile.scheduled_withdrawals and emit
    CLIENT_WITHDRAWAL events at their due sessions if triggered; deposits follow a
    seeded Poisson process (0.5 to 2 per year), and ~10% of non-edge clients experience
    a one-step risk-tier change between sessions 100 and 400.
    """
    events: list[Event] = []
    type_seq: dict[tuple[int, str], int] = {}

    def next_eid(sess: int, etype: EventType) -> str:
        k = (sess, str(etype))
        type_seq[k] = type_seq.get(k, 0) + 1
        return event_id(sess, str(etype), type_seq[k])

    for profile in sorted(profiles, key=lambda p: p.client_id):
        cid = profile.client_id
        if cid.startswith("EDGE"):
            continue
        rng = stream_factory.stream("clients", "events", cid)

        # Deposits: Poisson rate 0.5..2.0 per year over horizon
        years = max(1.0, num_sessions / 252.0)
        annual_rate = float(rng.uniform(0.5, 2.0))
        num_deposits = int(rng.poisson(annual_rate * years))
        if num_deposits > 0 and num_sessions > 10:
            dep_sessions = sorted(
                int(s) for s in rng.integers(5, max(6, num_sessions - 5), size=num_deposits)
            )
            for sess in dep_sessions:
                pct_bps = int(rng.integers(500, 2001))  # 5%..20%
                base_cap = max(1_000_000, profile.initial_cash_paise)
                amt = max(10_000, (base_cap * pct_bps) // 10_000)
                events.append(
                    Event(
                        event_id=next_eid(sess, EventType.CLIENT_DEPOSIT),
                        type=EventType.CLIENT_DEPOSIT,
                        event_session=sess,
                        available_session=sess,
                        account_id=cid,
                        instrument_id=None,
                        payload={"amount_paise": amt},
                    )
                )

        # ~10% get one PROFILE_UPDATED between session 100 and 400
        if num_sessions > 150 and float(rng.random()) < 0.10:
            upd_sess = int(rng.integers(100, min(400, num_sessions - 10)))
            delta = -1 if profile.risk_tier > 1 else 1
            new_tier = max(1, min(6, profile.risk_tier + delta))
            new_ver = profile.profile_version + 1
            updated = ClientProfile.model_validate(
                {
                    **profile.model_dump(),
                    "profile_version": new_ver,
                    "effective_from_session": upd_sess,
                    "risk_tier": new_tier,
                }
            )
            versioned_profiles.setdefault(cid, {})[new_ver] = updated
            events.append(
                Event(
                    event_id=next_eid(upd_sess, EventType.PROFILE_UPDATED),
                    type=EventType.PROFILE_UPDATED,
                    event_session=upd_sess,
                    available_session=upd_sess,
                    account_id=cid,
                    instrument_id=None,
                    payload={"profile_version": new_ver},
                )
            )

        # Scenario-driven extra withdrawals (e.g. redemption_pressure 3x in [120, 160))
        if scenario is not None:
            for sess in range(num_sessions):
                w_mult = scenario.withdrawal_multiplier_for_session(sess)
                if w_mult > 1.0:
                    extra_rate = (w_mult - 1.0) / 40.0
                    if float(rng.random()) < extra_rate:
                        pct_bps = int(rng.integers(200, 501))  # 2%..5% extra redemption
                        base_cap = max(1_000_000, profile.initial_cash_paise)
                        amt = max(10_000, (base_cap * pct_bps) // 10_000)
                        events.append(
                            Event(
                                event_id=next_eid(sess, EventType.CLIENT_WITHDRAWAL),
                                type=EventType.CLIENT_WITHDRAWAL,
                                event_session=sess,
                                available_session=sess,
                                account_id=cid,
                                instrument_id=None,
                                payload={"amount_paise": amt},
                            )
                        )

    events.sort(key=lambda e: (e.event_session, str(e.type), e.event_id))
    return events
