"""V2 (checkpoints) and V3 (approvals and authorization) of the independent verifier (9.3).

Both checks work from the evidence files only: ``public_key.pem``, ``checkpoints.jsonl``,
``signatures.jsonl``, ``run_manifest.json`` and the ledger. Signatures are verified with the
verifier's own Ed25519 wrapper (``independent_crypto``), not with ``atlas.crypto``.

``unauthorized_executions`` (2.3) is the number of ``TXN`` records that are not covered by a
valid, signed, single-use approval for the same account and basket, issued and executed in an
allowed session, whose legs equal the executed legs and whose limit prices bound the execution
prices.
"""

import json
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from atlas.contracts.ledger_records import LedgerRecord, LedgerRecordType
from atlas.verifier.independent_crypto import (
    PublicKey,
    approval_message,
    checkpoint_message,
    sha256_hex,
)
from atlas.verifier.results import VerificationCheck, fail, pass_


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError(f"{path.name}: line is not a JSON object")
            rows.append(obj)
    return rows


def verify_checkpoints(
    *,
    records: list[LedgerRecord],
    checkpoints_path: Path,
    key: PublicKey | None,
    manifest_key_id: str,
) -> VerificationCheck:
    """V2: checkpoint signatures, chain binding and coverage of the ledger tail."""
    name = "V2_CHECKPOINTS"
    if key is None:
        return fail(name, "public_key.pem missing or not an Ed25519 key")
    if key.key_id != manifest_key_id:
        return fail(name, "run_manifest key_id does not match sha256(public_key)[:16]")
    if not checkpoints_path.exists():
        return fail(name, "missing checkpoints.jsonl")
    try:
        sidecar = _read_jsonl(checkpoints_path)
    except (ValueError, json.JSONDecodeError) as exc:
        return fail(name, f"checkpoints.jsonl unreadable: {exc}")

    in_ledger = [r for r in records if r.type == LedgerRecordType.CHECKPOINT]
    if not in_ledger:
        return fail(name, "ledger has no CHECKPOINT record")
    if len(in_ledger) != len(sidecar):
        return fail(
            name,
            f"{len(in_ledger)} CHECKPOINT records but {len(sidecar)} signed checkpoint entries",
        )
    for rec, entry in zip(in_ledger, sidecar, strict=True):
        seq = rec.payload.get("through_seq")
        thash = rec.payload.get("through_hash")
        if not isinstance(seq, int) or not isinstance(thash, str):
            return fail(name, "malformed CHECKPOINT payload", rec.seq)
        if entry.get("through_seq") != seq or entry.get("through_hash") != thash:
            return fail(name, "checkpoint entry differs from CHECKPOINT record", rec.seq)
        if not 1 <= seq < rec.seq or records[seq - 1].hash != thash:
            return fail(name, "through_hash is not the chain hash at through_seq", rec.seq)
        if entry.get("key_id") != key.key_id:
            return fail(name, "checkpoint signed under a different key_id", rec.seq)
        sig = entry.get("signature_b64")
        if not isinstance(sig, str) or not key.verify_b64(checkpoint_message(seq, thash), sig):
            return fail(name, "checkpoint signature invalid", rec.seq)
    last = records[-1]
    if last.type != LedgerRecordType.CHECKPOINT or last.payload.get("through_seq") != last.seq - 1:
        return fail(name, "ledger tail is not covered by a signed checkpoint", last.seq)
    return pass_(name, f"{len(in_ledger)} signed checkpoints; tail covered")


@dataclass(frozen=True, slots=True)
class AuthorizationOutcome:
    """V3 result plus the recomputed ``unauthorized_executions`` counter."""

    check: VerificationCheck
    unauthorized_executions: int
    valid_approvals: dict[str, dict[str, object]]


def _legs_key(legs: object) -> Counter[tuple[str, str, int]]:
    out: Counter[tuple[str, str, int]] = Counter()
    if not isinstance(legs, list):
        return out
    for leg in legs:
        if isinstance(leg, dict):
            out[(str(leg.get("instrument_id")), str(leg.get("side")), int(leg["quantity"]))] += 1
    return out


def _price_ok(side: str, exec_price: object, limit_price: object) -> bool:
    try:
        ex = Decimal(str(exec_price))
        lim = Decimal(str(limit_price))
    except InvalidOperation:
        return False
    return ex <= lim if side == "BUY" else ex >= lim


def _txn_problem(
    rec: LedgerRecord,
    approvals: dict[str, dict[str, object]],
    consumed: set[str],
) -> str | None:
    p = rec.payload
    approval_id = p.get("approval_id")
    if not isinstance(approval_id, str) or approval_id not in approvals:
        return "transaction lacks a valid prior approval"
    if approval_id in consumed:
        return "approval used by more than one transaction"
    ap = approvals[approval_id]
    if ap.get("account_id") != p.get("account_id") or ap.get("basket_id") != p.get("basket_id"):
        return "transaction account or basket differs from its approval"
    issued, expires = ap.get("issued_session"), ap.get("expires_session")
    if not isinstance(issued, int) or not isinstance(expires, int):
        return "approval session window malformed"
    if not issued <= rec.session <= expires:
        return "transaction executed outside the approval session window"
    if _legs_key(p.get("legs")) != _legs_key(ap.get("legs")):
        return "transaction legs differ from approved legs"
    limits = {
        (str(leg["instrument_id"]), str(leg["side"])): leg.get("limit_price")
        for leg in ap["legs"]  # type: ignore[attr-defined]
    }
    for leg in p.get("legs") or []:  # type: ignore[attr-defined]
        lim = limits.get((str(leg["instrument_id"]), str(leg["side"])))
        if not _price_ok(str(leg["side"]), leg.get("exec_price"), lim):
            return "execution price outside the approved limit price"
    return None


def verify_authorization(
    *,
    records: list[LedgerRecord],
    signatures_path: Path,
    key: PublicKey | None,
) -> AuthorizationOutcome:
    """V3: approval signatures and hashes, nonce uniqueness, TXN coverage and single use."""
    name = "V3_APPROVALS"
    if key is None:
        return AuthorizationOutcome(fail(name, "public key unavailable"), 0, {})
    if not signatures_path.exists():
        return AuthorizationOutcome(fail(name, "missing signatures.jsonl"), 0, {})
    try:
        rows = _read_jsonl(signatures_path)
    except (ValueError, json.JSONDecodeError) as exc:
        return AuthorizationOutcome(fail(name, f"signatures.jsonl unreadable: {exc}"), 0, {})
    envelopes: dict[str, dict[str, object]] = {}
    for row in rows:
        row_id = row.get("approval_id")
        if not isinstance(row_id, str) or row_id in envelopes:
            return AuthorizationOutcome(fail(name, "duplicate or missing envelope id"), 0, {})
        envelopes[row_id] = row

    first_problem: tuple[str, int] | None = None
    approvals: dict[str, dict[str, object]] = {}
    seen_ids: set[str] = set()
    nonces: set[str] = set()
    consumed: set[str] = set()
    unauthorized = 0
    approvals_checked = 0

    for rec in records:
        if rec.type == LedgerRecordType.APPROVAL:
            approvals_checked += 1
            ap = rec.payload.get("payload")
            problem: str | None = None
            if not isinstance(ap, dict):
                problem = "malformed APPROVAL payload"
            else:
                aid = ap.get("approval_id")
                nonce = ap.get("nonce")
                digest = sha256_hex(approval_message(ap))
                env = envelopes.get(aid) if isinstance(aid, str) else None
                sig = env.get("signature_b64") if env is not None else None
                if not isinstance(aid, str) or aid in seen_ids:
                    problem = "duplicate approval id"
                elif not isinstance(nonce, str) or nonce in nonces:
                    problem = "duplicate approval nonce"
                elif rec.payload.get("payload_hash") != digest:
                    problem = "approval payload_hash does not match its payload"
                elif env is None or env.get("payload_hash") != digest:
                    problem = "approval has no matching signature envelope"
                elif env.get("key_id") != key.key_id:
                    problem = "approval signed under a different key_id"
                elif not isinstance(sig, str) or not key.verify_b64(approval_message(ap), sig):
                    problem = "approval signature invalid"
                elif ap.get("issued_session") != rec.session:
                    problem = "approval recorded outside its issued session"
                if isinstance(aid, str):
                    seen_ids.add(aid)
                if isinstance(nonce, str):
                    nonces.add(nonce)
                if problem is None:
                    approvals[str(aid)] = ap
            if problem is not None and first_problem is None:
                first_problem = (problem, rec.seq)
        elif rec.type == LedgerRecordType.TXN:
            txn_problem = _txn_problem(rec, approvals, consumed)
            aid = rec.payload.get("approval_id")
            if isinstance(aid, str):
                consumed.add(aid)
            if txn_problem is not None:
                unauthorized += 1
                if first_problem is None:
                    first_problem = (txn_problem, rec.seq)

    if first_problem is not None:
        detail = f"{first_problem[0]}; unauthorized_executions={unauthorized}"
        return AuthorizationOutcome(fail(name, detail, first_problem[1]), unauthorized, approvals)
    return AuthorizationOutcome(
        pass_(
            name,
            f"{approvals_checked} approvals signature-verified; "
            f"{len(consumed)} transactions covered; unauthorized_executions=0",
        ),
        0,
        approvals,
    )
