"""V8: passive breaches are detected and managed within their window (Sections 2.3, 6.6, 9.3).

V8 works from the recorded ``SWEEP`` results; it does not re-run the sweep rules (that needs
re-running them on the V5 rebuilt state is not implemented). Per account, in session order:

- **Detection.** A sweep whose ``failing`` or ``unknown`` list is non-empty must leave the
  account in ``BREACH_DETECTED``, ``CURING``, ``INFEASIBLE`` or ``ESCALATED`` in that same
  session; a sweep with both lists empty must leave it ``COMPLIANT`` or ``AT_RISK``.
- **Episodes.** A breach episode is a maximal run of consecutive sweeps with a non-empty
  ``failing`` or ``unknown`` list. It starts at session ``s0``.
- **Window.** The verifier recomputes the R25 deadline itself from ``rules.json`` (per-rule
  ``on_change``, ``cure_window_sessions``, ``exit_deadline_sessions``), the active profile version
  (``initial_state.json`` ``versioned_profiles`` plus ``PROFILE_UPDATED`` events) and the episode
  origin: the exit deadline applies when a failing rule has ``on_change = EXIT`` and the origin is
  ``RULE_INDUCED`` or the rule is R06 or R07; otherwise the smallest per-rule cure window, or the
  profile's ``cure_window_sessions``.
- **Managed.** In every session with ``session - s0 > deadline`` the account must be
  ``ESCALATED``, and every ``ESCALATED`` sweep must have a ``CASE_OPENED`` or ``CASE_UPDATED``
  record for that account in the same session. An episode still open at the end of the run and
  inside its window is censored, not unmanaged.

``unmanaged_passive_breaches`` is the number of episodes with any detection or management
failure.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from atlas.contracts.ledger_records import LedgerRecord, LedgerRecordType
from atlas.verifier.results import VerificationCheck, fail, pass_

_IN_BREACH = frozenset({"BREACH_DETECTED", "CURING", "INFEASIBLE", "ESCALATED"})
_NOT_IN_BREACH = frozenset({"COMPLIANT", "AT_RISK"})


@dataclass(frozen=True, slots=True)
class PassiveOutcome:
    """V8 check plus recomputed passive-breach counters."""

    check: VerificationCheck
    unmanaged_passive_breaches: int
    passive_breach_sessions: int
    final_states: dict[str, str]


@dataclass(slots=True)
class _Episode:
    start: int
    origin: str | None
    flagged: bool = False


def breach_deadline(
    *,
    failing_rule_ids: list[str],
    origin: str | None,
    rules: Mapping[str, Mapping[str, object]],
    profile: Mapping[str, object],
) -> int:
    """Verifier-owned R25 deadline (sessions) for the currently failing rules."""
    use_exit = False
    cure: list[int] = []
    exits: list[int] = []
    for rid in failing_rule_ids:
        rdef = rules.get(rid)
        if rdef is None:
            continue
        if rdef.get("on_change") == "EXIT" and (origin == "RULE_INDUCED" or rid in ("R06", "R07")):
            use_exit = True
        cw, ed = rdef.get("cure_window_sessions"), rdef.get("exit_deadline_sessions")
        if isinstance(cw, int):
            cure.append(cw)
        if isinstance(ed, int):
            exits.append(ed)
    if use_exit:
        return min(exits) if exits else int(str(profile["exit_deadline_sessions"]))
    return min(cure) if cure else int(str(profile["cure_window_sessions"]))


def verify_passive_breaches(
    *,
    records: list[LedgerRecord],
    rules_by_version: Mapping[str, Mapping[str, Mapping[str, object]]],
    versioned_profiles: Mapping[str, Mapping[str, Mapping[str, object]]],
    initial_profile_versions: Mapping[str, int],
) -> PassiveOutcome:
    """V8 over all recorded sweeps; see the module docstring for scope."""
    name = "V8_PASSIVE_BREACHES"
    versions = sorted(rules_by_version, key=int)
    if not versions:
        return PassiveOutcome(fail(name, "rules.json has no ruleset versions"), 0, 0, {})
    active_rules = rules_by_version[versions[0]]
    profile_version = dict(initial_profile_versions)
    episodes: dict[str, _Episode] = {}
    cases_by_session: dict[int, set[str]] = {}
    pending_escalated: list[tuple[int, str, int, _Episode]] = []
    breach_sessions = 0
    unmanaged = 0
    first: tuple[str, int] | None = None
    final_states: dict[str, str] = {}

    def flag(acct: str, reason: str, seq: int, episode: _Episode | None = None) -> None:
        nonlocal unmanaged, first
        ep = episode if episode is not None else episodes.get(acct)
        if ep is None:
            ep = _Episode(start=-1, origin=None)
            episodes[acct] = ep
        if not ep.flagged:
            ep.flagged = True
            unmanaged += 1
        if first is None:
            first = (f"{acct}: {reason}", seq)

    for rec in records:
        p = rec.payload
        if rec.type == LedgerRecordType.RULESET_ACTIVATED:
            ver = str(p.get("version"))
            if ver not in rules_by_version:
                return PassiveOutcome(
                    fail(name, "activated ruleset version missing from rules.json", rec.seq),
                    0,
                    0,
                    {},
                )
            active_rules = rules_by_version[ver]
        elif rec.type == LedgerRecordType.EVENT_APPLIED:
            ev = p.get("event")
            if isinstance(ev, dict) and ev.get("type") == "PROFILE_UPDATED":
                payload = ev.get("payload")
                acct_id = ev.get("account_id")
                if isinstance(payload, dict) and isinstance(acct_id, str):
                    profile_version[acct_id] = int(str(payload["profile_version"]))
        elif rec.type in (LedgerRecordType.CASE_OPENED, LedgerRecordType.CASE_UPDATED):
            case = p.get("case")
            if isinstance(case, dict):
                cases_by_session.setdefault(rec.session, set()).add(str(case.get("account_id")))
        elif rec.type == LedgerRecordType.SWEEP:
            acct = str(p.get("account_id"))
            state = str(p.get("state"))
            final_states[acct] = state
            failing = [str(x) for x in p.get("failing") or []]  # type: ignore[attr-defined]
            unknown = [str(x) for x in p.get("unknown") or []]  # type: ignore[attr-defined]
            bad = bool(failing or unknown)
            if state in _IN_BREACH:
                breach_sessions += 1
            if not bad:
                episodes.pop(acct, None)
                if state not in _NOT_IN_BREACH:
                    flag(acct, f"sweep passes but state is {state}", rec.seq)
                    episodes.pop(acct, None)
                continue
            ep = episodes.get(acct)
            if ep is None or ep.start < 0:
                origin = p.get("origin")
                ep = _Episode(start=rec.session, origin=str(origin) if origin else None)
                episodes[acct] = ep
            if state not in _IN_BREACH:
                flag(acct, f"breach not detected (state {state})", rec.seq)
                continue
            prof_ver = profile_version.get(acct)
            profiles = versioned_profiles.get(acct, {})
            profile = profiles.get(str(prof_ver)) if prof_ver is not None else None
            if profile is None:
                flag(acct, f"profile version {prof_ver} missing from initial_state.json", rec.seq)
                continue
            deadline = breach_deadline(
                failing_rule_ids=[c.split("|", 1)[0] for c in (*failing, *unknown)],
                origin=ep.origin,
                rules=active_rules,
                profile=profile,
            )
            if rec.session - ep.start > deadline and state != "ESCALATED":
                flag(acct, f"breach older than {deadline} sessions and not escalated", rec.seq)
            if state == "ESCALATED":
                pending_escalated.append((rec.session, acct, rec.seq, ep))

    for session, acct, seq, esc_ep in pending_escalated:
        if acct not in cases_by_session.get(session, set()):
            flag(acct, "escalated without a case record in the same session", seq, esc_ep)

    if first is not None:
        return PassiveOutcome(
            fail(name, f"{first[0]}; unmanaged_passive_breaches={unmanaged}", first[1]),
            unmanaged,
            breach_sessions,
            final_states,
        )
    return PassiveOutcome(
        pass_(
            name,
            f"{breach_sessions} breach account-sessions detected and managed within window "
            "(recorded sweeps; not re-evaluated); unmanaged_passive_breaches=0",
        ),
        0,
        breach_sessions,
        final_states,
    )
