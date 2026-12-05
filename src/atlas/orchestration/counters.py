"""Run-summary safety counters measured from the ledger (Sections 2.3, 11.1; principle P7).

These counters are computed by the run itself from its own records, with production helpers
(``atlas.crypto`` signature checks, ``canonical_hash``, the R25 deadline). The independent
verifier recomputes the same counters with its own code (``atlas.verifier``) and V12 fails if the
two disagree. Neither module imports the other.

- ``unauthorized_executions``: ``TXN`` records without a valid signed approval issued earlier in
  the run for the same account and basket, or reusing an approval, or executed outside the
  approval's session window, or with legs that differ from the approved legs.
- ``executed_unsuitable_trades``: ``TXN`` records whose basket has no ``APPROVE`` verdict with an
  empty ``failed`` list in the same session, or whose verdict evidence hash differs from the one
  in the signed approval.
- ``unmanaged_passive_breaches``: breach episodes (consecutive sweeps with failing or unknown
  components) that were not put in a breach state in the session they appeared, or that stayed
  un-escalated past their R25 deadline.
"""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from atlas.compliance.rules.lifecycle_rules import breach_deadline_for_profile
from atlas.contracts.approvals import ApprovalPayload, SignatureEnvelope
from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import BreachOrigin, ComplianceState
from atlas.contracts.ledger_records import (
    ApprovalRecordPayload,
    EventAppliedPayload,
    LedgerRecord,
    LedgerRecordType,
    RulesetActivatedPayload,
    SweepPayload,
    TxnPayload,
    VerdictPayload,
)
from atlas.contracts.rules import RuleSetDef
from atlas.core.hashing import canonical_hash
from atlas.crypto.keys import RunVerifier
from atlas.crypto.signing import verify_approval

_BREACH_STATES = frozenset(
    {
        ComplianceState.BREACH_DETECTED,
        ComplianceState.CURING,
        ComplianceState.INFEASIBLE,
        ComplianceState.ESCALATED,
    }
)


@dataclass(frozen=True, slots=True)
class SafetyCounters:
    """The three counters of Section 2.3."""

    unauthorized_executions: int
    executed_unsuitable_trades: int
    unmanaged_passive_breaches: int


def _load_envelopes(path: Path) -> dict[str, SignatureEnvelope]:
    out: dict[str, SignatureEnvelope] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            env = SignatureEnvelope.model_validate(json.loads(line))
            out[env.approval_id] = env
    return out


class _Leg(Protocol):
    @property
    def instrument_id(self) -> str: ...
    @property
    def side(self) -> object: ...
    @property
    def quantity(self) -> int: ...


def _leg_multiset(legs: Sequence[_Leg]) -> Counter[tuple[str, str, int]]:
    return Counter(
        (
            str(leg.instrument_id),
            str(leg.side),
            int(leg.quantity),
        )
        for leg in legs
    )


def _count_authorization(
    records: Sequence[LedgerRecord],
    envelopes: Mapping[str, SignatureEnvelope],
    verifier: RunVerifier,
) -> tuple[int, int]:
    approvals: dict[str, ApprovalPayload] = {}
    verdicts: dict[tuple[int, str, str], VerdictPayload] = {}
    consumed: set[str] = set()
    unauthorized = 0
    unsuitable = 0
    for rec in records:
        if rec.type == LedgerRecordType.APPROVAL:
            ap = rec.typed_payload()
            assert isinstance(ap, ApprovalRecordPayload)
            env = envelopes.get(ap.payload.approval_id)
            if env is not None and verify_approval(verifier, ap.payload, env):
                approvals.setdefault(ap.payload.approval_id, ap.payload)
        elif rec.type == LedgerRecordType.VERDICT:
            vp = rec.typed_payload()
            assert isinstance(vp, VerdictPayload)
            key = (rec.session, vp.allocated_basket.account_id, vp.verdict.basket_id)
            verdicts[key] = vp
        elif rec.type == LedgerRecordType.TXN:
            tx = rec.typed_payload()
            assert isinstance(tx, TxnPayload)
            approval = approvals.get(tx.approval_id)
            if (
                approval is None
                or tx.approval_id in consumed
                or approval.account_id != tx.account_id
                or approval.basket_id != tx.basket_id
                or not approval.issued_session <= rec.session <= approval.expires_session
                or _leg_multiset(tx.legs) != _leg_multiset(approval.legs)
            ):
                unauthorized += 1
            consumed.add(tx.approval_id)
            vp_match = verdicts.get((rec.session, tx.account_id, tx.basket_id))
            if (
                vp_match is None
                or vp_match.verdict.decision != "APPROVE"
                or vp_match.verdict.failed
            ):
                unsuitable += 1
                continue
            v = vp_match.verdict
            ev_hash = canonical_hash(
                {
                    "basket_id": v.basket_id,
                    "decision": v.decision,
                    "cure_mode": v.cure_mode,
                    "before": v.before,
                    "after": v.after,
                    "failed": v.failed,
                }
            )
            if approval is None or ev_hash != v.evidence_hash or ev_hash != approval.evidence_hash:
                unsuitable += 1
    return unauthorized, unsuitable


def _count_unmanaged(
    records: Sequence[LedgerRecord],
    *,
    versioned_profiles: Mapping[str, Mapping[int, ClientProfile]],
    initial_profile_versions: Mapping[str, int],
    rulesets: Mapping[int, RuleSetDef],
) -> int:
    ruleset = rulesets[min(rulesets)]
    profile_ver = dict(initial_profile_versions)
    # account -> (episode start session, origin, already counted)
    episodes: dict[str, tuple[int, BreachOrigin | None, bool]] = {}
    unmanaged = 0
    for rec in records:
        if rec.type == LedgerRecordType.RULESET_ACTIVATED:
            ra = rec.typed_payload()
            assert isinstance(ra, RulesetActivatedPayload)
            ruleset = rulesets[ra.version]
        elif rec.type == LedgerRecordType.EVENT_APPLIED:
            ea = rec.typed_payload()
            assert isinstance(ea, EventAppliedPayload)
            if ea.event.type == "PROFILE_UPDATED" and ea.event.account_id is not None:
                profile_ver[ea.event.account_id] = int(ea.event.payload["profile_version"])
        elif rec.type == LedgerRecordType.SWEEP:
            raw = rec.payload  # already schema-validated by LedgerRecord; skip a re-parse
            cid = str(raw["account_id"])
            if not (raw["failing"] or raw["unknown"]):
                episodes.pop(cid, None)
                continue
            sp = rec.typed_payload()  # only breach sweeps (a small minority) are parsed
            assert isinstance(sp, SweepPayload)
            start, origin, counted = episodes.get(cid, (rec.session, sp.origin, False))
            bad = sp.state not in _BREACH_STATES
            if not bad:
                deadline = breach_deadline_for_profile(
                    profile=versioned_profiles[cid][profile_ver[cid]],
                    ruleset=ruleset,
                    failing_rule_ids=[c.split("|", 1)[0] for c in (*sp.failing, *sp.unknown)],
                    origin=origin,
                )
                bad = rec.session - start > deadline and sp.state != ComplianceState.ESCALATED
            if bad and not counted:
                unmanaged += 1
                counted = True
            episodes[cid] = (start, origin, counted)
    return unmanaged


def compute_safety_counters(
    *,
    records: Sequence[LedgerRecord],
    signatures_path: Path,
    verifier: RunVerifier,
    versioned_profiles: Mapping[str, Mapping[int, ClientProfile]],
    initial_profile_versions: Mapping[str, int],
    rulesets: Mapping[int, RuleSetDef],
) -> SafetyCounters:
    """Measure the Section 2.3 counters from the committed ledger and signature file."""
    unauthorized, unsuitable = _count_authorization(
        records, _load_envelopes(signatures_path), verifier
    )
    unmanaged = _count_unmanaged(
        records,
        versioned_profiles=versioned_profiles,
        initial_profile_versions=initial_profile_versions,
        rulesets=rulesets,
    )
    return SafetyCounters(
        unauthorized_executions=unauthorized,
        executed_unsuitable_trades=unsuitable,
        unmanaged_passive_breaches=unmanaged,
    )
