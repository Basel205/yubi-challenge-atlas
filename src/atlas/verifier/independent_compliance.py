"""V7: suitability of every executed basket, re-derived by the verifier (Sections 6.4, 9.3).

What V7 checks, for every ``TXN``:

1. **Binding.** A ``VERDICT`` for the same session, account and basket exists, its decision is
   ``APPROVE`` and its ``failed`` list is empty. The verdict's ``evidence_hash`` is recomputed
   with the verifier's own canonical encoder from ``(basket_id, decision, cure_mode, before,
   after, failed)`` and must equal both the verdict field and the ``evidence_hash`` inside the
   signed approval, so the recorded rule results cannot be edited without breaking a signature
   (V3). The approval's legs, account version and snapshot id equal the allocated basket and the
   session's ``SESSION_OPEN`` snapshot; its ruleset hash equals the active ruleset in
   ``rules.json``.
2. **Pre-trade state.** Every hard state component in ``verdict.before`` equals the same
   account's ``SWEEP`` result of that session (no state change happens between steps 4 and 8);
   components the sweep does not list (instruments only in the basket) must be ``PASS`` with
   violation 0.
3. **Mode.** ``cure_mode`` must equal the verifier's own mode selection (rule R24): the
   account's ``SWEEP`` state is ``BREACH_DETECTED``, ``CURING``, ``INFEASIBLE`` or
   ``ESCALATED``, or the basket purpose is ``CURE`` or ``EXIT``.
4. **Decision.** The approval is re-derived from the recorded components with verifier-owned
   logic: all trade components pass; in normal mode every hard state component after the basket
   passes; in cure mode the component-wise criterion of 6.4 holds (no worsening, progress, no new
   ``UNKNOWN``, sell-only when any component was ``UNKNOWN``).
5. **Component consistency.** ``PASS`` and ``UNKNOWN`` carry violation 0, ``BREACH`` carries a
   positive violation, and ratio components never report more violation than their recorded
   measure and limit allow.

What V7 does **not** check: the rule *measures* of the post-trade state (exposures, NAV, liquid
amount) are taken from the gate's verdict, not recomputed from a reconstructed portfolio. V5
rebuilds the account state but does not re-price it, and V7 does not re-run the rules on it.
Measure correctness is covered by the differential tests (engine versus
``compliance/reference.py``), not by the verifier.

``executed_unsuitable_trades`` is the number of ``TXN`` records that fail any of 1 to 5.
"""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass

from atlas.contracts.ledger_records import LedgerRecord, LedgerRecordType
from atlas.verifier.independent_canonical import canonical_bytes
from atlas.verifier.results import VerificationCheck, fail, pass_

# Hard rules with a state phase (6.5); every other component in ``after`` is a trade check.
STATE_RULES: frozenset[str] = frozenset(
    {"R06", "R07", "R08", "R09", "R10", "R11", "R12", "R13", "R14", "R15", "R16", "R17"}
    | {"R18", "R20"}
)
_UPPER_BOUND_RATIO: frozenset[str] = frozenset(
    {"R11", "R12", "R13", "R14", "R15", "R17", "R18", "R20"}
)
_LOWER_BOUND_RATIO: frozenset[str] = frozenset({"R16"})
BREACH_STATES: frozenset[str] = frozenset({"BREACH_DETECTED", "CURING", "INFEASIBLE", "ESCALATED"})

Component = Mapping[str, object]


def _cid(c: Component) -> tuple[str, str]:
    return (str(c["rule_id"]), str(c["key"]))


def _viol(c: Component | None) -> int:
    return 0 if c is None else int(str(c["violation"]))


def _status(c: Component | None) -> str:
    return "PASS" if c is None else str(c["status"])


def _consistency_problem(c: Component) -> str | None:
    status, viol = _status(c), _viol(c)
    if viol < 0:
        return "negative violation"
    if status in ("PASS", "UNKNOWN") and viol != 0:
        return f"{status} component with non-zero violation"
    if status == "BREACH" and viol == 0:
        return "BREACH component with zero violation"
    measure, limit = c.get("measure"), c.get("limit")
    if measure is None or limit is None:
        return None
    m, lim = int(str(measure)), int(str(limit))
    rid = str(c["rule_id"])
    if rid in _UPPER_BOUND_RATIO and viol > max(0, m - lim):
        return "violation exceeds measure minus limit"
    if rid in _LOWER_BOUND_RATIO and viol > max(0, lim - m):
        return "violation exceeds limit minus measure"
    return None


def cure_criterion_problem(
    before: list[Component], after: list[Component], has_buy_leg: bool
) -> str | None:
    """Return why the 6.4 cure criterion fails on hard state components, or None if it holds."""
    b = {_cid(c): c for c in before if str(c["rule_id"]) in STATE_RULES}
    a = {_cid(c): c for c in after if str(c["rule_id"]) in STATE_RULES}
    progress = False
    for cid in sorted(set(b) | set(a)):
        cb, ca = b.get(cid), a.get(cid)
        if _viol(ca) > _viol(cb):
            return f"cure basket worsens {cid[0]}|{cid[1]}"
        if _status(ca) == "UNKNOWN" and _status(cb) != "UNKNOWN":
            return f"cure basket introduces UNKNOWN on {cid[0]}|{cid[1]}"
        if (_viol(cb) > 0 and _viol(ca) < _viol(cb)) or (
            _status(cb) == "UNKNOWN" and _status(ca) == "PASS"
        ):
            progress = True
    if not progress:
        return "cure basket makes no progress on any violated or unknown component"
    if has_buy_leg and any(_status(c) == "UNKNOWN" for c in b.values()):
        return "cure basket buys while a component is UNKNOWN"
    return None


def decision_problem(
    *, cure_mode: bool, before: list[Component], after: list[Component], has_buy_leg: bool
) -> str | None:
    """Re-derive the gate decision from recorded components (normal mode or 6.4)."""
    for c in after:
        if str(c["rule_id"]) not in STATE_RULES and _status(c) != "PASS":
            return f"trade check {c['rule_id']}|{c['key']} is {_status(c)}"
    if not cure_mode:
        for c in after:
            if str(c["rule_id"]) in STATE_RULES and _status(c) != "PASS":
                return f"normal-mode basket leaves {c['rule_id']}|{c['key']} {_status(c)}"
        return None
    return cure_criterion_problem(before, after, has_buy_leg)


def verdict_evidence_hash(verdict: Mapping[str, object]) -> str:
    """Recompute the verdict evidence hash bound into the signed approval."""
    body = {
        k: verdict[k] for k in ("basket_id", "decision", "cure_mode", "before", "after", "failed")
    }
    return hashlib.sha256(canonical_bytes(body)).hexdigest()


@dataclass(frozen=True, slots=True)
class SuitabilityOutcome:
    """V7 check plus the recomputed ``executed_unsuitable_trades`` counter."""

    check: VerificationCheck
    executed_unsuitable_trades: int


def _leg_tuples(legs: object) -> list[tuple[str, str, int]]:
    if not isinstance(legs, list):
        return []
    return sorted(
        (str(leg["instrument_id"]), str(leg["side"]), int(leg["quantity"]))
        for leg in legs
        if isinstance(leg, dict)
    )


def _components(value: object) -> list[Component]:
    return [c for c in value if isinstance(c, dict)] if isinstance(value, list) else []


def _txn_problem(
    *,
    rec: LedgerRecord,
    approval: Mapping[str, object] | None,
    verdict_rec: Mapping[str, object] | None,
    sweep: Mapping[str, object] | None,
    snapshot_id: str | None,
    ruleset_hash: str | None,
) -> str | None:
    if approval is None:
        return "no approval record for the executed basket"
    if verdict_rec is None or sweep is None:
        return "no verdict or sweep for the executed basket's session"
    verdict = verdict_rec.get("verdict")
    basket = verdict_rec.get("allocated_basket")
    if not isinstance(verdict, dict) or not isinstance(basket, dict):
        return "malformed VERDICT payload"
    if verdict.get("decision") != "APPROVE" or verdict.get("failed"):
        return "executed basket has no approving verdict"
    ev_hash = verdict_evidence_hash(verdict)
    if ev_hash != verdict.get("evidence_hash") or ev_hash != approval.get("evidence_hash"):
        return "verdict evidence hash does not match the verdict or the signed approval"
    if _leg_tuples(basket.get("legs")) != _leg_tuples(approval.get("legs")):
        return "approved legs differ from the allocated basket"
    if approval.get("account_version") != basket.get("based_on_account_version"):
        return "approval account version differs from the evaluated basket"
    if approval.get("market_snapshot_id") != snapshot_id or snapshot_id != basket.get(
        "based_on_snapshot_id"
    ):
        return "approval snapshot differs from the session snapshot"
    if approval.get("ruleset_hash") != ruleset_hash:
        return "approval ruleset hash differs from the active ruleset"

    before, after = _components(verdict.get("before")), _components(verdict.get("after"))
    for c in (*before, *after):
        problem = _consistency_problem(c)
        if problem is not None:
            return f"{c['rule_id']}|{c['key']}: {problem}"
    swept = {_cid(c): c for c in _components(sweep.get("results"))}
    for c in before:
        if str(c["rule_id"]) not in STATE_RULES:
            continue
        s = swept.get(_cid(c))
        if s is None:
            if _status(c) != "PASS" or _viol(c) != 0:
                return f"pre-trade {c['rule_id']}|{c['key']} absent from sweep but not PASS"
        elif dict(s) != dict(c):
            return f"pre-trade {c['rule_id']}|{c['key']} differs from the session sweep"

    expected_cure = str(sweep.get("state")) in BREACH_STATES or basket.get("purpose") in (
        "CURE",
        "EXIT",
    )
    if bool(verdict.get("cure_mode")) != expected_cure:
        return "verdict mode differs from the verifier's mode selection (R24)"
    has_buy = any(side == "BUY" for _, side, _ in _leg_tuples(basket.get("legs")))
    return decision_problem(
        cure_mode=expected_cure, before=before, after=after, has_buy_leg=has_buy
    )


def verify_suitability(
    *,
    records: list[LedgerRecord],
    ruleset_hashes: Mapping[str, str],
) -> SuitabilityOutcome:
    """V7 over every executed basket; see the module docstring for scope."""
    name = "V7_SUITABILITY"
    versions = sorted(ruleset_hashes, key=int)
    active_hash: str | None = ruleset_hashes[versions[0]] if versions else None
    snapshot_id: str | None = None
    approvals: dict[str, Mapping[str, object]] = {}
    verdicts: dict[tuple[int, str, str], Mapping[str, object]] = {}
    sweeps: dict[str, Mapping[str, object]] = {}
    sweep_session = -1
    unsuitable = 0
    executed = 0
    first: tuple[str, int] | None = None

    for rec in records:
        p = rec.payload
        if rec.type == LedgerRecordType.SESSION_OPEN:
            snapshot_id = str(p.get("snapshot_id"))
        elif rec.type == LedgerRecordType.RULESET_ACTIVATED:
            active_hash = str(p.get("ruleset_hash"))
            if ruleset_hashes.get(str(p.get("version"))) != active_hash:
                unsuitable_note = "activated ruleset hash not in rules.json"
                if first is None:
                    first = (unsuitable_note, rec.seq)
        elif rec.type == LedgerRecordType.SWEEP:
            if rec.session != sweep_session:
                sweeps, sweep_session = {}, rec.session
            sweeps[str(p.get("account_id"))] = p
        elif rec.type == LedgerRecordType.VERDICT:
            basket = p.get("allocated_basket")
            verdict = p.get("verdict")
            if isinstance(basket, dict) and isinstance(verdict, dict):
                key = (rec.session, str(basket.get("account_id")), str(verdict.get("basket_id")))
                verdicts[key] = p
        elif rec.type == LedgerRecordType.APPROVAL:
            ap = p.get("payload")
            if isinstance(ap, dict):
                approvals[str(ap.get("approval_id"))] = ap
        elif rec.type == LedgerRecordType.TXN:
            executed += 1
            acct = str(p.get("account_id"))
            problem = _txn_problem(
                rec=rec,
                approval=approvals.get(str(p.get("approval_id"))),
                verdict_rec=verdicts.get((rec.session, acct, str(p.get("basket_id")))),
                sweep=sweeps.get(acct) if sweep_session == rec.session else None,
                snapshot_id=snapshot_id,
                ruleset_hash=active_hash,
            )
            if problem is not None:
                unsuitable += 1
                if first is None:
                    first = (problem, rec.seq)

    if first is not None:
        return SuitabilityOutcome(
            fail(name, f"{first[0]}; executed_unsuitable_trades={unsuitable}", first[1]),
            unsuitable,
        )
    return SuitabilityOutcome(
        pass_(
            name,
            f"{executed} executed baskets re-derived (binding, pre-trade state, mode, "
            "decision); post-trade measures taken from the gate (not recomputed); "
            "executed_unsuitable_trades=0",
        ),
        0,
    )
