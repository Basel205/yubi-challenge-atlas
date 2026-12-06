"""V4 (binding), V9 (liquidity), V10 (market and rules consistency) and V11 (look-ahead).

These checks read the ledger, ``market_snapshots.jsonl`` and ``rules.json`` only. Hashes are
recomputed with the verifier's own canonical JSON (``independent_canonical``). Any malformed or
missing evidence fails the check (fail closed).

Scope, stated exactly:

- **V4** For every ``TXN``: the approval names the same account and basket; its legs equal the
  allocated basket of the ``VERDICT`` for that basket in instrument, side and quantity, and its
  limit price is never looser than the basket's (the gate binds the approval to its modelled
  execution price, which is at least as good); ``account_version`` equals the account's version
  rebuilt from the ``version_after`` fields of earlier records (accounts start at version 1;
  a ruleset activation that changes an account's grandfather baselines adds one);
  ``version_after`` is ``account_version + 1``; ``ruleset_hash`` is the hash of the ruleset
  active in that session; ``market_snapshot_id`` is that session's ``SESSION_OPEN`` snapshot.
- **V9** Every clearing is recomputed with the spec 8.4 algorithm (pro rata, lot rounding,
  cursor rotation, minimum-ticket zeroing; the whole-position sell exemption needs holdings, so
  below the ticket both a zero and the recomputed quantity are accepted); one clearing per
  (instrument, side, session); capacity equals the snapshot quote's; cursors chain; every
  executed leg was cleared and its quantity is at most its allocation.
- **V10** Every snapshot's hash recomputes and equals the ``SESSION_OPEN`` record of its session,
  one snapshot per session; every ruleset in ``rules.json`` hashes to its recorded hash, which
  equals the ``RUN_HEADER`` hashes; every activated ruleset hash is one of them. Quote prices
  are not compared with the hidden market path.
- **V11** Every applied event was available by its session; every quote's price and rating
  were published by the snapshot's session; every proposal and approval is based on its own
  session's snapshot and no later account version than the one rebuilt at that point.
"""

import json
from collections import defaultdict
from decimal import ROUND_HALF_EVEN, Context, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from atlas.contracts.ledger_records import LedgerRecord, LedgerRecordType
from atlas.verifier.independent_canonical import canonical_bytes, sha256_hex
from atlas.verifier.results import VerificationCheck, fail, pass_

INITIAL_ACCOUNT_VERSION = 1
_EVIDENCE_ERRORS = (KeyError, TypeError, ValueError, InvalidOperation)


def _obj(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise TypeError("expected a JSON object")
    return value


def _list(value: object) -> list[Any]:
    if not isinstance(value, list):
        raise TypeError("expected a JSON array")
    return value


def load_snapshots(path: Path) -> list[dict[str, Any]]:
    """Read ``market_snapshots.jsonl``; raises ``ValueError`` if missing or malformed."""
    if not path.exists():
        raise ValueError("missing market_snapshots.jsonl")
    return [
        _obj(json.loads(line)) for line in path.read_text(encoding="utf-8").splitlines() if line
    ]


def snapshot_hash(snapshot: dict[str, Any]) -> str:
    """Recompute a snapshot hash from its public payload (spec 5.6)."""
    body = {k: snapshot[k] for k in ("snapshot_id", "session", "date", "quotes")}
    return sha256_hex(canonical_bytes(body))


def _session_snapshot_ids(records: list[LedgerRecord]) -> dict[int, str]:
    return {
        r.session: str(r.payload["snapshot_id"])
        for r in records
        if r.type == LedgerRecordType.SESSION_OPEN
    }


def _limit_not_looser(side: str, approved: object, basket: object) -> bool:
    a, b = Decimal(str(approved)), Decimal(str(basket))
    return a <= b if side == "BUY" else a >= b


def _legs(legs: object) -> list[tuple[str, str, int]]:
    return sorted(
        (str(_obj(x)["instrument_id"]), str(_obj(x)["side"]), int(_obj(x)["quantity"]))
        for x in _list(legs)
    )


def _active_hash_by_session(
    records: list[LedgerRecord], rules_obj: dict[str, Any]
) -> tuple[str, dict[int, str]]:
    """The first ruleset's hash and the hash activated at each session that changes it."""
    versions = _obj(rules_obj["versions"])
    hashes = _obj(rules_obj["hashes"])
    first = min(versions, key=lambda v: int(_obj(versions[v])["effective_session"]))
    changes = {
        r.session: str(r.payload["ruleset_hash"])
        for r in records
        if r.type == LedgerRecordType.RULESET_ACTIVATED
    }
    return str(hashes[first]), changes


def verify_binding(*, records: list[LedgerRecord], rules_obj: dict[str, Any]) -> VerificationCheck:
    """V4: every executed approval is bound to its basket, account version, ruleset, snapshot."""
    name = "V4_BINDING"
    try:
        return _binding(records, rules_obj, name)
    except _EVIDENCE_ERRORS as exc:
        return fail(name, f"malformed evidence: {exc}")


def _binding(
    records: list[LedgerRecord], rules_obj: dict[str, Any], name: str
) -> VerificationCheck:
    snap_ids = _session_snapshot_ids(records)
    active, changes = _active_hash_by_session(records, rules_obj)
    versions: dict[str, int] = {}
    approvals: dict[str, dict[str, Any]] = {}
    allocated: dict[str, dict[str, Any]] = {}
    txns = 0
    for r in records:
        p = r.payload
        if r.type == LedgerRecordType.RULESET_ACTIVATED:
            active = changes[r.session]
        elif r.type == LedgerRecordType.APPROVAL:
            ap = _obj(p["payload"])
            approvals[str(ap["approval_id"])] = ap
        elif r.type == LedgerRecordType.VERDICT:
            basket = _obj(p["allocated_basket"])
            allocated[str(basket["basket_id"])] = basket
        elif r.type == LedgerRecordType.TXN:
            txns += 1
            acct = str(p["account_id"])
            found = approvals.get(str(p["approval_id"]))
            if found is None:
                return fail(name, "TXN references no earlier APPROVAL record", r.seq)
            ap = found
            if ap["account_id"] != acct or ap["basket_id"] != p["basket_id"]:
                return fail(name, "approval is for another account or basket", r.seq)
            bound = allocated.get(str(p["basket_id"]))
            if bound is None:
                return fail(name, "executed basket has no VERDICT", r.seq)
            basket = bound
            if _legs(ap["legs"]) != _legs(basket["legs"]):
                return fail(name, "approval legs differ from the allocated basket", r.seq)
            limits = {
                (str(x["instrument_id"]), str(x["side"])): x["limit_price"] for x in basket["legs"]
            }
            for leg in _list(ap["legs"]):
                key = (str(leg["instrument_id"]), str(leg["side"]))
                if not _limit_not_looser(key[1], leg["limit_price"], limits[key]):
                    return fail(name, "approved limit price looser than the basket's", r.seq)
            expected = versions.get(acct, INITIAL_ACCOUNT_VERSION)
            if int(ap["account_version"]) != expected:
                return fail(
                    name,
                    f"approval account_version {ap['account_version']} but account at {expected}",
                    r.seq,
                )
            if _int(p["version_after"]) != expected + 1:
                return fail(name, "TXN version_after is not account_version + 1", r.seq)
            if ap["ruleset_hash"] != active:
                return fail(name, "approval ruleset_hash is not the active ruleset", r.seq)
            if ap["market_snapshot_id"] != snap_ids.get(r.session):
                return fail(name, "approval snapshot is not this session's snapshot", r.seq)
        _track_version(versions, r)
    if txns == 0:
        return pass_(name, "no TXN records")
    return pass_(name, f"{txns} executions bound to basket, account version, ruleset, snapshot")


def _track_version(versions: dict[str, int], record: LedgerRecord) -> None:
    """Advance an account's version as the run does (spec 5.11).

    Records with ``version_after`` set it (market-wide events carry no account). A
    ``RULESET_ACTIVATED`` record raises the version by one for every account whose grandfather
    baselines it changes, and records no ``version_after``.
    """
    payload = record.payload
    if record.type == LedgerRecordType.RULESET_ACTIVATED:
        changed = {str(_obj(c)["account_id"]) for c in _list(payload["baseline_changes"])}
        for acct in changed:
            versions[acct] = versions.get(acct, INITIAL_ACCOUNT_VERSION) + 1
        return
    if payload.get("account_id") is not None and "version_after" in payload:
        versions[str(payload["account_id"])] = _int(payload["version_after"])


def _int(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError("expected an integer")
    return value


_CTX = Context(prec=40, rounding=ROUND_HALF_EVEN)
_PER_100_FACE = frozenset({"GSEC", "TBILL", "CORP_BOND", "NCD", "FD"})


def _value_paise(inst: dict[str, Any], qty: int, price: Decimal) -> int:
    """Position value in paise, one half-even rounding (spec 3.2)."""
    if str(inst["asset_class"]) in _PER_100_FACE:
        exact = _CTX.divide(
            _CTX.multiply(Decimal(qty * _int(inst["face_value_paise"])), price), 100
        )
    else:
        exact = _CTX.multiply(Decimal(qty), price)
    return int(exact.to_integral_value(rounding=ROUND_HALF_EVEN))


def _pro_rata(
    demand: dict[str, int], capacity: int, lot: int, cursor_before: str
) -> tuple[dict[str, int], str]:
    """Spec 8.4 steps 1 to 3, keyed by account id: pro rata, lot rounding, cursor rotation."""
    total = sum(demand.values())
    if total <= capacity:
        return dict(demand), cursor_before
    alloc = {a: ((q * capacity // total) // lot) * lot for a, q in demand.items()}
    leftover = capacity - sum(alloc.values())
    ids = sorted(demand)
    start = next((i for i, a in enumerate(ids) if cursor_before and a > cursor_before), 0)
    rotated = ids[start:] + ids[:start]
    last = cursor_before
    while leftover >= lot:
        given = False
        for a in rotated:
            if leftover < lot:
                break
            if alloc[a] + lot <= demand[a]:
                alloc[a] += lot
                leftover -= lot
                last = a
                given = True
        if not given:
            break
    return alloc, last


def _session_capacity(quote: dict[str, Any] | None, side: str) -> int:
    """Capacity the clearing may use: zero unless the quote is ACTIVE, FRESH and priced."""
    if (
        quote is None
        or quote["status"] != "ACTIVE"
        or quote["price_state"] != "FRESH"
        or quote["dirty_price"] is None
        or Decimal(str(quote["dirty_price"])) <= 0
    ):
        return 0
    return _int(quote[f"capacity_{side.lower()}_units"])


def verify_liquidity(
    *,
    records: list[LedgerRecord],
    snapshots: list[dict[str, Any]],
    instruments: dict[str, dict[str, Any]],
) -> VerificationCheck:
    """V9: every clearing recomputed; executions stay within their allocations."""
    name = "V9_LIQUIDITY"
    try:
        return _liquidity(records, snapshots, instruments, name)
    except _EVIDENCE_ERRORS as exc:
        return fail(name, f"malformed evidence: {exc}")


def _check_clearing(
    p: dict[str, Any], quote: dict[str, Any] | None, inst: dict[str, Any], cursor: str
) -> str | None:
    """Return why a LIQUIDITY_CLEARED payload differs from its recomputation, or None."""
    side = str(p["side"])
    cap = _int(p["session_capacity_units"])
    if cap != _session_capacity(quote, side):
        return "clearing capacity differs from the snapshot quote"
    if p["cursor_before"] != cursor:
        return "cursor_before is not the previous cursor_after"
    demands = _list(p["demands"])
    allocations = _list(p["allocations"])
    by_acct = {str(d["account_id"]): _int(d["requested"]) for d in demands}
    if len(by_acct) != len(demands) or [str(a["basket_id"]) for a in allocations] != [
        str(d["basket_id"]) for d in demands
    ]:
        return "allocations do not match the demands one to one"
    got = {str(a["account_id"]): _int(a["allocated"]) for a in allocations}
    if cap <= 0:
        expected, cursor_after = dict.fromkeys(by_acct, 0), cursor
    else:
        expected, cursor_after = _pro_rata(by_acct, cap, max(1, _int(inst["lot_size"])), cursor)
    if sum(got.values()) > cap:
        return f"allocated {sum(got.values())} exceeds capacity {cap}"
    if p["cursor_after"] != cursor_after:
        return "cursor_after differs from the recomputed rotation"
    mult = 10_000 + _int(quote["half_spread_bps"]) * (1 if side == "BUY" else -1) if quote else 0
    for acct, qty in expected.items():
        if got[acct] == qty:
            continue
        # Step 4 may zero an allocation below the minimum ticket (a whole-position sell exit is
        # exempt, which needs holdings, so both outcomes are accepted below the ticket).
        if got[acct] != 0 or quote is None:
            return f"allocation for {acct} differs from the recomputed {qty}"
        price = _CTX.quantize(
            _CTX.divide(_CTX.multiply(Decimal(str(quote["dirty_price"])), mult), 10_000),
            Decimal("0.000001"),
        )
        if _value_paise(inst, qty, price) >= _int(inst["min_ticket_paise"]):
            return f"allocation for {acct} zeroed although above the minimum ticket"
    return None


def _liquidity(
    records: list[LedgerRecord],
    snapshots: list[dict[str, Any]],
    instruments: dict[str, dict[str, Any]],
    name: str,
) -> VerificationCheck:
    quotes: dict[tuple[int, str], dict[str, Any]] = {
        (_int(snap["session"]), str(q["instrument_id"])): _obj(q)
        for snap in snapshots
        for q in _list(snap["quotes"])
    }
    cursors: dict[tuple[str, str], str] = {}
    seen: set[tuple[int, str, str]] = set()
    alloc: dict[tuple[str, str, str], int] = {}
    clearings = 0
    for r in records:
        p = r.payload
        if r.type == LedgerRecordType.LIQUIDITY_CLEARED:
            clearings += 1
            iid, side = str(p["instrument_id"]), str(p["side"])
            if (r.session, iid, side) in seen:
                return fail(name, "second clearing for the same instrument, side, session", r.seq)
            seen.add((r.session, iid, side))
            problem = _check_clearing(
                p, quotes.get((r.session, iid)), instruments[iid], cursors.get((iid, side), "")
            )
            if problem is not None:
                return fail(name, problem, r.seq)
            cursors[(iid, side)] = str(p["cursor_after"])
            for a in _list(p["allocations"]):
                alloc[(str(a["basket_id"]), iid, side)] = _int(a["allocated"])
        elif r.type == LedgerRecordType.TXN:
            for leg in _list(p["legs"]):
                k = (str(p["basket_id"]), str(leg["instrument_id"]), str(leg["side"]))
                if k not in alloc:
                    return fail(name, "executed leg was never cleared", r.seq)
                if _int(leg["quantity"]) > alloc[k]:
                    return fail(name, "executed quantity exceeds its allocation", r.seq)
    return pass_(
        name,
        f"{clearings} clearings recomputed (pro rata, lots, cursor, minimum ticket); "
        "executions within allocations",
    )


def verify_market_consistency(
    *,
    records: list[LedgerRecord],
    snapshots: list[dict[str, Any]],
    rules_obj: dict[str, Any],
) -> VerificationCheck:
    """V10: snapshot hashes and ruleset hashes recompute and match the ledger."""
    name = "V10_MARKET_CONSISTENCY"
    try:
        return _market(records, snapshots, rules_obj, name)
    except _EVIDENCE_ERRORS as exc:
        return fail(name, f"malformed evidence: {exc}")


def _market(
    records: list[LedgerRecord],
    snapshots: list[dict[str, Any]],
    rules_obj: dict[str, Any],
    name: str,
) -> VerificationCheck:
    by_session: dict[int, dict[str, Any]] = {}
    for snap in snapshots:
        s = _int(snap["session"])
        if s in by_session:
            return fail(name, f"two snapshots for session {s}")
        if snapshot_hash(snap) != snap["snapshot_hash"]:
            return fail(name, f"snapshot {snap['snapshot_id']} hash does not recompute")
        by_session[s] = snap
    opens = [r for r in records if r.type == LedgerRecordType.SESSION_OPEN]
    for r in opens:
        published = by_session.get(r.session)
        if published is None:
            return fail(name, "SESSION_OPEN without a published snapshot", r.seq)
        snap = published
        if (
            r.payload["snapshot_id"] != snap["snapshot_id"]
            or r.payload["snapshot_hash"] != snap["snapshot_hash"]
            or r.payload["date"] != snap["date"]
        ):
            return fail(name, "SESSION_OPEN differs from the published snapshot", r.seq)
    if len(opens) != len(by_session):
        return fail(name, f"{len(by_session)} snapshots but {len(opens)} SESSION_OPEN records")
    versions, hashes = _obj(rules_obj["versions"]), _obj(rules_obj["hashes"])
    if set(versions) != set(hashes):
        return fail(name, "rules.json versions and hashes differ")
    for ver, body in versions.items():
        if sha256_hex(canonical_bytes(body)) != hashes[ver]:
            return fail(name, f"ruleset version {ver} does not hash to its recorded hash")
    header = next(r for r in records if r.type == LedgerRecordType.RUN_HEADER)
    if header.payload["ruleset_hashes"] != hashes:
        return fail(name, "RUN_HEADER ruleset hashes differ from rules.json", header.seq)
    for r in records:
        if r.type == LedgerRecordType.RULESET_ACTIVATED and (
            r.payload["ruleset_hash"] not in hashes.values()
        ):
            return fail(name, "activated ruleset is not in rules.json", r.seq)
    return pass_(name, f"{len(opens)} snapshots and {len(hashes)} rulesets recompute and match")


def verify_look_ahead(
    *, records: list[LedgerRecord], snapshots: list[dict[str, Any]]
) -> VerificationCheck:
    """V11: no decision uses a fact published after its session."""
    name = "V11_LOOK_AHEAD"
    try:
        return _look_ahead(records, snapshots, name)
    except _EVIDENCE_ERRORS as exc:
        return fail(name, f"malformed evidence: {exc}")


def _look_ahead(
    records: list[LedgerRecord], snapshots: list[dict[str, Any]], name: str
) -> VerificationCheck:
    for snap in snapshots:
        s = _int(snap["session"])
        for q in _list(snap["quotes"]):
            if _int(q["price_as_of_session"]) > s or _int(q["rating_available_session"]) > s:
                return fail(name, f"snapshot {snap['snapshot_id']} shows a fact published after it")
    snap_ids = _session_snapshot_ids(records)
    versions: dict[str, int] = defaultdict(lambda: INITIAL_ACCOUNT_VERSION)
    checked = 0
    for r in records:
        p = r.payload
        if r.type == LedgerRecordType.EVENT_APPLIED:
            if _int(_obj(p["event"])["available_session"]) > r.session:
                return fail(name, "event applied before it was available", r.seq)
            checked += 1
        elif r.type == LedgerRecordType.PROPOSAL:
            basket = _obj(p["basket"])
            if basket["based_on_snapshot_id"] != snap_ids.get(r.session):
                return fail(name, "proposal based on another session's snapshot", r.seq)
            if _int(basket["based_on_account_version"]) > versions[str(basket["account_id"])]:
                return fail(name, "proposal based on a future account version", r.seq)
            checked += 1
        elif r.type == LedgerRecordType.APPROVAL:
            ap = _obj(p["payload"])
            if _int(ap["issued_session"]) != r.session:
                return fail(name, "approval issued_session differs from its record", r.seq)
            if ap["market_snapshot_id"] != snap_ids.get(r.session):
                return fail(name, "approval bound to another session's snapshot", r.seq)
            checked += 1
        _track_version(versions, r)
    return pass_(
        name, f"{len(snapshots)} snapshots and {checked} decision records use no later fact"
    )


def verify_accounting(
    *, records: list[LedgerRecord], instruments: dict[str, dict[str, Any]]
) -> VerificationCheck:
    """V6 (scoped): every posting balances and ``TXN``/``SETTLEMENT`` postings re-derive.

    Checked: I1 for every posting (debits equal credits); each ``TXN`` leg's gross value
    recomputed from quantity and execution price, ``net = gross + fee`` for buys and
    ``net = gross - fee - penalty`` for sells; the ``TXN`` postings re-derived from the legs
    (holdings debit equals buy gross, cash credit equals buy net, receivables debit equals sell
    net, fees debit equals all fees and penalties, and the P&L equals sell gross minus the
    carrying value credited to holdings); every settlement posts its amount once per
    receivable; I7 on the journal (receivables never negative). I2 to I6 need the rebuilt
    positions and cash and are checked by V5 (``state_reconstruction``). Not checked: the fee
    schedule.
    """
    name = "V6_ACCOUNTING"
    try:
        return _accounting(records, instruments, name)
    except _EVIDENCE_ERRORS as exc:
        return fail(name, f"malformed evidence: {exc}")


def _entry_totals(postings: object, account_id: object) -> dict[tuple[str, str], int] | None:
    """Sum posting entries by (name, side); None if any posting is unbalanced or foreign."""
    totals: dict[tuple[str, str], int] = defaultdict(int)
    for posting in _list(postings):
        if posting["account_id"] != account_id:
            return None
        signed = 0
        for e in _list(posting["entries"]):
            amount = _int(e["amount_paise"])
            if amount < 0 or e["side"] not in ("DR", "CR"):
                return None
            signed += amount if e["side"] == "DR" else -amount
            totals[(str(e["name"]), str(e["side"]))] += amount
        if signed != 0:
            return None
    return totals


def _txn_problem(p: dict[str, Any], instruments: dict[str, dict[str, Any]]) -> str | None:
    buy_gross = buy_net = sell_gross = sell_net = costs = 0
    for leg in _list(p["legs"]):
        qty, gross = _int(leg["quantity"]), _int(leg["gross_paise"])
        fee, pen, net = _int(leg["fee_paise"]), _int(leg["penalty_paise"]), _int(leg["net_paise"])
        inst = instruments[str(leg["instrument_id"])]
        if _value_paise(inst, qty, Decimal(str(leg["exec_price"]))) != gross:
            return "leg gross differs from quantity times execution price"
        if leg["side"] == "BUY":
            if pen != 0 or net != gross + fee:
                return "buy leg net is not gross plus fee"
            buy_gross, buy_net = buy_gross + gross, buy_net + net
        else:
            if net != gross - fee - pen:
                return "sell leg net is not gross minus fee and penalty"
            sell_gross, sell_net = sell_gross + gross, sell_net + net
        costs += fee + pen
    totals = _entry_totals(p["postings"], p["account_id"])
    if totals is None:
        return "unbalanced or foreign posting"
    carrying = totals.pop(("HOLDINGS_MV", "CR"), 0)
    pnl = totals.pop(("PNL", "CR"), 0) - totals.pop(("PNL", "DR"), 0)
    expected = {
        ("HOLDINGS_MV", "DR"): buy_gross,
        ("CASH", "CR"): buy_net,
        ("RECEIVABLES", "DR"): sell_net,
        ("FEES_EXPENSE", "DR"): costs,
    }
    if {k: v for k, v in totals.items() if v} != {k: v for k, v in expected.items() if v}:
        return "TXN postings differ from the postings re-derived from its legs"
    if pnl != sell_gross - carrying:
        return "TXN P&L is not sell gross minus carrying value"
    return None


def _accounting(
    records: list[LedgerRecord], instruments: dict[str, dict[str, Any]], name: str
) -> VerificationCheck:
    receivables: dict[str, int] = defaultdict(int)
    settled: set[str] = set()
    posted = 0
    for r in records:
        p = r.payload
        if "postings" not in p:
            continue
        posted += 1
        totals = _entry_totals(p["postings"], p.get("account_id"))
        if totals is None:
            return fail(name, "unbalanced or foreign posting (I1)", r.seq)
        if r.type == LedgerRecordType.TXN:
            problem = _txn_problem(p, instruments)
            if problem is not None:
                return fail(name, problem, r.seq)
        elif r.type == LedgerRecordType.SETTLEMENT:
            rid, amount = str(p["receivable_id"]), _int(p["amount_paise"])
            if rid in settled:
                return fail(name, f"receivable {rid} settled twice", r.seq)
            settled.add(rid)
            if dict(totals) != {("CASH", "DR"): amount, ("RECEIVABLES", "CR"): amount}:
                return fail(name, "settlement postings differ from its amount", r.seq)
        acct = str(p["account_id"])
        receivables[acct] += totals.get(("RECEIVABLES", "DR"), 0)
        receivables[acct] -= totals.get(("RECEIVABLES", "CR"), 0)
        if receivables[acct] < 0:
            return fail(name, "receivables negative on the journal (I7)", r.seq)
    return pass_(
        name,
        f"{posted} posted records balance; TXN and settlement postings re-derived; "
        "I2 to I6 checked on the rebuilt state by V5",
    )
