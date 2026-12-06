"""V5 (scoped): rebuild every account from ``initial_state.json`` and the ledger (Section 9.3).

The verifier owns the transition logic here: it is written from the record semantics in the
specification (Sections 5.5, 8.2 and 8.8), not imported from ``domain/`` or ``accounting/``,
and it reads raw record payloads. Starting from each client's opening state (whose hash must
equal ``initial_hashes``), it applies ``EVENT_APPLIED``, ``RULESET_ACTIVATED``,
``VALUATION``, ``SWEEP``, ``STATE_TRANSITION``, ``SETTLEMENT``, ``COUPON``, ``MATURITY``,
``RECOVERY_PAYMENT`` and ``TXN`` and compares:

* every recorded ``state_hash_after`` and ``version_after``, the ``RULESET_ACTIVATED`` hashes
  and every ``SESSION_CLOSE`` account hash;
* identities I1 to I7 on every rebuilt account at every ``SESSION_CLOSE`` (I2 against the
  journal, since the verifier does not re-price), and the close's system trial balance;
* each settlement against a receivable the account holds, for its exact amount; each sell
  against a position the account holds; each valuation's cash, receivables, set of positions
  and NAV against the rebuilt state;
* re-pricing: each valued position whose quote in that session's published snapshot is
  ``FRESH`` and priced in that session is re-valued from the rebuilt quantity and the dirty
  price with the verifier's own formula (``evidence_checks._value_paise``, the one V6 uses);
  its value and new carrying value must equal the recorded ones.

Taken from the records, not recomputed: positions valued from a stale, missing or invalid
quote (their markdown follows the configured data-quality policy, which the verifier does not
re-implement), ``TXN`` leg values (V6 re-derives them), recovery payments, and whether a
coupon or maturity was due in its session (the payment schedule). Coupon and maturity
amounts are recomputed: quantity equal to the rebuilt holding, times
``half_even(face * rate / frequency)``, plus face value at maturity.
"""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Context, Decimal
from typing import Any, cast

from atlas.contracts.ledger_records import LedgerRecord, LedgerRecordType
from atlas.verifier.evidence_checks import _value_paise
from atlas.verifier.independent_canonical import canonical_bytes
from atlas.verifier.results import VerificationCheck, fail, pass_

_STATE_PREFIX = b"ATLAS-STATE-v1\x00"
_DEBIT_NORMAL = ("CASH", "HOLDINGS_MV", "RECEIVABLES", "FEES_EXPENSE")
_CREDIT_NORMAL = ("CLIENT_CAPITAL", "PNL")
_BREACH = frozenset({"BREACH_DETECTED", "CURING", "INFEASIBLE", "ESCALATED"})
_RATIO_RULES = frozenset({"R11", "R12", "R13", "R14", "R15", "R17", "R18", "R20"})
_NAME = "V5_STATE_RECONSTRUCTION"


class _MismatchError(Exception):
    """A rebuilt account disagrees with the evidence."""


@dataclass
class _Account:
    account_id: str
    profile_version: int
    cash: int
    positions: dict[str, list[int]]  # instrument -> [quantity, carrying, acquired_session]
    journal: dict[str, int]
    version: int = 1
    receivables: dict[str, dict[str, Any]] = field(default_factory=dict)
    compliance_state: str = "COMPLIANT"
    breach_origin: str | None = None
    breach_since: int | None = None
    baselines: dict[str, int] = field(default_factory=dict)
    last_cure_attempt: int | None = None
    infeasible_streak: int = 0
    cum_cost: int = 0
    nav_sum: int = 0

    def state_hash(self) -> str:
        body = {
            "account_id": self.account_id,
            "version": self.version,
            "profile": [self.account_id, self.profile_version],
            "cash_paise": self.cash,
            "positions": [
                {
                    "instrument_id": iid,
                    "quantity": q,
                    "carrying_value_paise": c,
                    "acquired_session": s,
                }
                for iid, (q, c, s) in sorted(self.positions.items())
            ],
            "receivables": sorted(
                self.receivables.values(),
                key=lambda r: (r["due_session"], r["receivable_id"]),
            ),
            "journal": dict(sorted(self.journal.items())),
            "compliance_state": self.compliance_state,
            "breach_origin": self.breach_origin,
            "breach_since_session": self.breach_since,
            "grandfather_baseline": {k: str(v) for k, v in sorted(self.baselines.items())},
            "last_cure_attempt_session": self.last_cure_attempt,
            "infeasible_streak": self.infeasible_streak,
            "cum_cost_paise": self.cum_cost,
            "nav_sum_paise": self.nav_sum,
        }
        return hashlib.sha256(_STATE_PREFIX + canonical_bytes(body)).hexdigest()

    def post(self, postings: object) -> None:
        for posting in _list(postings):
            for e in _list(posting["entries"]):
                name, amount = str(e["name"]), int(e["amount_paise"])
                if name in _DEBIT_NORMAL:
                    sign = 1 if e["side"] == "DR" else -1
                elif name in _CREDIT_NORMAL:
                    sign = 1 if e["side"] == "CR" else -1
                else:
                    raise _MismatchError(f"unknown journal account {name!r}")
                self.journal[name] = self.journal.get(name, 0) + sign * amount


def _list(value: object) -> list[Any]:
    if not isinstance(value, list):
        raise TypeError("expected a list in the evidence")
    return value


def _opening(client: Mapping[str, Any]) -> _Account:
    cash = int(client["initial_cash_paise"])
    return _Account(
        account_id=str(client["client_id"]),
        profile_version=int(client["profile_version"]),
        cash=cash,
        positions={str(iid): [int(q), 0, 0] for iid, q in client["initial_holdings"]},
        journal={"CASH": cash, "CLIENT_CAPITAL": cash} if cash > 0 else {},
    )


def _half_even_div(num: int, den: int) -> int:
    q, r = divmod(num, den)
    if 2 * r > den or (2 * r == den and q % 2 == 1):
        q += 1
    return q


def _expect(acct: _Account, p: Mapping[str, Any], what: str) -> None:
    recorded = p.get("state_hash_after")
    if recorded is not None and acct.state_hash() != recorded:
        raise _MismatchError(
            f"{acct.account_id} state hash after {what} differs from the rebuilt state"
        )
    version = p.get("version_after")
    if version is not None and int(version) != acct.version:
        raise _MismatchError(
            f"{acct.account_id} version after {what} is {version}, rebuilt {acct.version}"
        )


def _event(acct: _Account, p: Mapping[str, Any]) -> None:
    ev = p["event"]
    kind, body = str(ev["type"]), ev["payload"]
    applied = p.get("applied_paise")
    if kind == "CLIENT_DEPOSIT":
        amount = int(applied) if applied is not None else int(body["amount_paise"])
        sign = 1
    elif kind == "CLIENT_WITHDRAWAL":
        amount = int(applied) if applied is not None else min(acct.cash, int(body["amount_paise"]))
        if amount > acct.cash:
            raise _MismatchError(
                f"{acct.account_id} withdrawal of {amount} exceeds cash {acct.cash}"
            )
        sign = -1
    elif kind == "PROFILE_UPDATED":
        acct.profile_version = int(body["profile_version"])
        acct.version += 1
        return
    elif kind == "SETTLEMENT_DELAYED":
        flt, extra = str(body["receivable_filter"]), int(body["extra_sessions"])
        for r in acct.receivables.values():
            if flt in ("ALL", r["kind"], r["receivable_id"], r["instrument_id"]):
                r["due_session"] += extra
        return
    else:
        return
    acct.cash += sign * amount
    acct.journal["CASH"] = acct.journal.get("CASH", 0) + sign * amount
    acct.journal["CLIENT_CAPITAL"] = acct.journal.get("CLIENT_CAPITAL", 0) + sign * amount
    acct.version += 1


def _raw_violation(r: Mapping[str, Any]) -> int | None:
    """A result's raw violation for baseline decay; None leaves the baseline unchanged."""
    rule, status = str(r["rule_id"]), str(r["status"])
    measure = None if r.get("measure") is None else int(r["measure"])
    limit = None if r.get("limit") is None else int(r["limit"])
    if status == "UNKNOWN":
        return None
    if rule in _RATIO_RULES or rule == "R16":
        if measure is None or limit is None:
            return None
        return max(0, measure - limit) if rule != "R16" else max(0, limit - measure)
    if str(r["reason_code"]).endswith(".PASS"):
        return 0
    return measure


def _sweep(acct: _Account, p: Mapping[str, Any], session: int) -> None:
    was, state = acct.compliance_state in _BREACH, str(p["state"])
    now = state in _BREACH
    acct.compliance_state = state
    acct.breach_origin = None if p.get("origin") is None else str(p["origin"])
    if now and not was:
        acct.breach_since, acct.infeasible_streak = session, 0
    elif now:
        acct.infeasible_streak = (
            0 if acct.last_cure_attempt == session - 1 else acct.infeasible_streak + 1
        )
    else:
        acct.breach_since = acct.last_cure_attempt = None
        acct.infeasible_streak = 0
    if acct.baselines:
        results = {f"{r['rule_id']}|{r['key']}": r for r in _list(p["results"])}
        for key, old in list(acct.baselines.items()):
            res = results.get(key)
            raw = 0 if res is None else _raw_violation(res)
            if raw is None:
                continue
            new = min(old, raw)
            if new <= 0:
                del acct.baselines[key]
            else:
                acct.baselines[key] = new


def _transition(acct: _Account, p: Mapping[str, Any], session: int) -> None:
    to = str(p["to"])
    acct.compliance_state = to
    acct.breach_origin = None if p.get("origin") is None else str(p["origin"])
    if to == "INFEASIBLE" and acct.breach_since is None:
        acct.breach_since = session
    elif to in ("COMPLIANT", "AT_RISK"):
        acct.breach_since = acct.last_cure_attempt = None
        acct.infeasible_streak = 0


@dataclass(slots=True)
class _Pricing:
    """Published quotes by session and instrument, and what re-pricing covered."""

    quotes: dict[int, dict[str, Mapping[str, Any]]]
    instruments: Mapping[str, Mapping[str, Any]]
    repriced: int = 0
    from_record: int = 0

    def reprice(self, acct: _Account, session: int, entries: list[Any]) -> bool:
        """Re-value what a fresh quote allows; True if every position was re-valued."""
        before = self.from_record
        quotes = self.quotes.get(session, {})
        for entry in entries:
            iid = str(entry["instrument_id"])
            quote = quotes.get(iid)
            if (
                quote is None
                or quote.get("price_state") != "FRESH"
                or quote.get("dirty_price") is None
                or int(quote["price_as_of_session"]) != session
            ):
                self.from_record += 1
                continue
            qty = max(0, acct.positions[iid][0])
            value = _value_paise(
                dict(self.instruments[iid]), qty, Decimal(str(quote["dirty_price"]))
            )
            if (int(entry["value_paise"]), int(entry["carrying_value_paise_after"])) != (
                value,
                value,
            ):
                raise _MismatchError(
                    f"{acct.account_id} values {iid} at {entry['value_paise']}, but {qty} units "
                    f"at the published price are worth {value}"
                )
            self.repriced += 1
        return self.from_record == before


def _valuation(
    acct: _Account, p: Mapping[str, Any], session: int, pricing: _Pricing | None
) -> None:
    cash, recv = int(p["cash_paise"]), int(p["receivables_paise"])
    if cash != acct.cash:
        raise _MismatchError(
            f"{acct.account_id} valuation cash {cash} but rebuilt cash {acct.cash}"
        )
    held = sum(int(r["amount_paise"]) for r in acct.receivables.values())
    if recv != held:
        raise _MismatchError(f"{acct.account_id} valuation receivables {recv} but rebuilt {held}")
    if int(p["nav_paise"]) != cash + int(p["holdings_value_paise"]) + recv:
        raise _MismatchError(
            f"{acct.account_id} valuation NAV is not cash + holdings + receivables"
        )
    entries = _list(p["positions"])
    valued = {str(e["instrument_id"]) for e in entries}
    if valued != set(acct.positions) or len(valued) != len(entries):
        raise _MismatchError(
            f"{acct.account_id} valuation covers {sorted(valued)}, "
            f"but the rebuilt holdings are {sorted(acct.positions)}"
        )
    if int(p["holdings_value_paise"]) != sum(int(e["value_paise"]) for e in entries):
        raise _MismatchError(f"{acct.account_id} holdings value is not the sum of its positions")
    if (
        pricing is not None
        and pricing.reprice(acct, session, entries)
        and (int(p["markdown_total_paise"]) != 0 or p["valuation_uncertain"] is not False)
    ):
        raise _MismatchError(
            f"{acct.account_id} valuation reports a markdown or uncertainty, "
            "but every position was priced from a fresh quote"
        )
    for entry in entries:
        acct.positions[str(entry["instrument_id"])][1] = int(entry["carrying_value_paise_after"])
    if p.get("mark_posting") is not None:
        acct.post([p["mark_posting"]])
    acct.nav_sum += int(p["nav_paise"])


def _settlement(acct: _Account, p: Mapping[str, Any]) -> None:
    rid, amount = str(p["receivable_id"]), int(p["amount_paise"])
    held = acct.receivables.pop(rid, None)
    if held is None:
        raise _MismatchError(f"{acct.account_id} settles receivable {rid}, which it does not hold")
    if int(held["amount_paise"]) != amount:
        raise _MismatchError(
            f"{acct.account_id} settles {rid} for {amount}, not its {held['amount_paise']}"
        )
    acct.cash += amount
    acct.post(p["postings"])
    acct.version += 1


_CTX = Context(prec=40, rounding=ROUND_HALF_EVEN)


def _coupon_per_unit(inst: Mapping[str, Any]) -> int:
    """half_even(face * rate / frequency); 0 without a rate or a frequency (spec 5.3)."""
    rate, freq = inst.get("coupon_rate"), int(inst.get("coupon_frequency") or 0)
    if rate is None or freq == 0:
        return 0
    exact = _CTX.divide(
        _CTX.multiply(Decimal(int(inst["face_value_paise"])), Decimal(str(rate))), freq
    )
    return int(exact.to_integral_value(rounding=ROUND_HALF_EVEN))


def _check_corporate_amount(
    acct: _Account, p: Mapping[str, Any], kind: LedgerRecordType, inst: Mapping[str, Any]
) -> None:
    """A coupon or maturity pays on the rebuilt holding at the instrument's own terms."""
    iid = str(p["instrument_id"])
    held = acct.positions.get(iid)
    qty = int(p["quantity"])
    if held is None or held[0] <= 0 or held[0] != qty:
        raise _MismatchError(
            f"{acct.account_id} {kind.value} on {qty} units of {iid}, "
            f"but holds {held[0] if held else 0}"
        )
    unit = _coupon_per_unit(inst)
    if kind == LedgerRecordType.MATURITY:
        unit += int(inst["face_value_paise"])
    if int(p["amount_paise"]) != unit * qty:
        raise _MismatchError(
            f"{acct.account_id} {kind.value} on {iid} pays {p['amount_paise']}, not {qty} x {unit}"
        )


def _corporate_cash(
    acct: _Account,
    p: Mapping[str, Any],
    kind: LedgerRecordType,
    instruments: Mapping[str, Mapping[str, Any]],
    counts: list[int],
) -> None:
    iid = str(p["instrument_id"])
    if kind in (LedgerRecordType.COUPON, LedgerRecordType.MATURITY):
        _check_corporate_amount(acct, p, kind, instruments[iid])
        counts[0] += 1
    acct.cash += int(p["amount_paise"])
    if kind == LedgerRecordType.COUPON:
        if iid in acct.positions:
            pos = acct.positions[iid]
            pos[1] = max(0, pos[1] - int(p["amount_paise"]))
    else:
        acct.positions.pop(iid, None)
    acct.post(p["postings"])
    acct.version += 1


def _txn(acct: _Account, p: Mapping[str, Any], session: int, lag_of: Mapping[str, int]) -> None:
    counter = 1
    for leg in _list(p["legs"]):
        iid, qty = str(leg["instrument_id"]), int(leg["quantity"])
        gross, fee, pen = int(leg["gross_paise"]), int(leg["fee_paise"]), int(leg["penalty_paise"])
        if leg["side"] == "BUY":
            acct.cash -= gross + fee
            pos = acct.positions.get(iid)
            if pos is None:
                acct.positions[iid] = [qty, gross, session]
            else:
                pos[0] += qty
                pos[1] += gross
        else:
            pos = acct.positions.get(iid)
            if pos is None or qty > pos[0]:
                held = 0 if pos is None else pos[0]
                raise _MismatchError(f"{acct.account_id} sells {qty} of {iid} but holds {held}")
            if qty == pos[0]:
                del acct.positions[iid]
            else:
                sold = _half_even_div(pos[1] * qty, pos[0])
                pos[0] -= qty
                pos[1] -= sold
            rid = f"RCV-{session:04d}-{acct.account_id}-{counter:03d}"
            counter += 1
            acct.receivables[rid] = {
                "receivable_id": rid,
                "kind": "SALE_PROCEEDS",
                "amount_paise": int(leg["net_paise"]),
                "due_session": session + lag_of.get(iid, 1),
                "instrument_id": iid,
            }
        acct.cum_cost += fee + pen
    acct.post(p["postings"])
    if acct.compliance_state in _BREACH:
        acct.last_cure_attempt = session
    acct.version += 1


def _identities(acct: _Account) -> str | None:
    j = acct.journal
    debits = sum(j.get(n, 0) for n in _DEBIT_NORMAL)
    credits = sum(j.get(n, 0) for n in _CREDIT_NORMAL)
    recv = sum(int(r["amount_paise"]) for r in acct.receivables.values())
    carrying = sum(c for _q, c, _s in acct.positions.values())
    checks = (
        ("I1", debits == credits),
        ("I2", j.get("CASH", 0) == acct.cash and j.get("RECEIVABLES", 0) == recv),
        ("I3", acct.cash + carrying + recv == credits - j.get("FEES_EXPENSE", 0)),
        ("I4", acct.cash >= 0),
        ("I5", all(q >= 0 for q, _c, _s in acct.positions.values())),
        ("I6", carrying == j.get("HOLDINGS_MV", 0)),
        ("I7", all(int(r["amount_paise"]) >= 0 for r in acct.receivables.values())),
    )
    failed = [name for name, ok in checks if not ok]
    return f"identity {failed[0]} fails for {acct.account_id}" if failed else None


def verify_state_reconstruction(
    *,
    records: list[LedgerRecord],
    initial_obj: object,
    snapshots: list[dict[str, Any]] | None = None,
) -> VerificationCheck:
    """V5 (scoped), see the module docstring. Without ``snapshots`` nothing is re-priced."""
    at: list[int] = []
    try:
        pricing = None
        if snapshots is not None:
            if not isinstance(initial_obj, dict):
                raise TypeError("initial_state.json is not an object")
            pricing = _Pricing(
                quotes={
                    int(s["session"]): {str(q["instrument_id"]): q for q in s["quotes"]}
                    for s in snapshots
                },
                instruments=dict(initial_obj["instruments"]["instruments"]),
            )
        return _reconstruct(records, initial_obj, at, pricing)
    except _MismatchError as exc:
        return fail(_NAME, str(exc), at[-1] if at else None)
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError, IndexError) as exc:
        return fail(_NAME, f"malformed evidence: {exc!r}", at[-1] if at else None)


_ACCOUNT_RECORDS = frozenset(
    {
        LedgerRecordType.EVENT_APPLIED,
        LedgerRecordType.VALUATION,
        LedgerRecordType.SWEEP,
        LedgerRecordType.STATE_TRANSITION,
        LedgerRecordType.SETTLEMENT,
        LedgerRecordType.COUPON,
        LedgerRecordType.MATURITY,
        LedgerRecordType.RECOVERY_PAYMENT,
        LedgerRecordType.TXN,
    }
)


def _reconstruct(
    records: list[LedgerRecord], initial_obj: object, at: list[int], pricing: _Pricing | None
) -> VerificationCheck:
    if not isinstance(initial_obj, dict):
        raise TypeError("initial_state.json is not an object")
    accounts = {str(c["client_id"]): _opening(c) for c in initial_obj["clients"]}
    for cid, expected in dict(initial_obj["initial_hashes"]).items():
        if accounts[str(cid)].state_hash() != expected:
            raise _MismatchError(f"{cid} opening state differs from its initial hash")
    if set(dict(initial_obj["initial_hashes"])) != set(accounts):
        raise _MismatchError("initial hashes do not cover exactly the clients")
    lags = {str(k): int(v) for k, v in dict(initial_obj["settlement_lags"]).items()}
    classes = {
        str(k): str(v["asset_class"])
        for k, v in dict(initial_obj["instruments"]["instruments"]).items()
    }
    lag_of = {iid: lags.get(cls, 1) for iid, cls in classes.items()}
    book = {str(k): dict(v) for k, v in dict(initial_obj["instruments"]["instruments"]).items()}
    cash_checked = [0]

    hashes = closes = 0
    for rec in records:
        at.append(rec.seq)
        p, kind = rec.payload, rec.type
        if kind == LedgerRecordType.RULESET_ACTIVATED:
            changes = _list(p["baseline_changes"])
            after = cast("dict[str, str]", p["state_hash_after"])
            for cid in sorted(accounts):
                mine = [c for c in changes if c["account_id"] == cid]
                if not mine and cid not in after:
                    continue
                acct = accounts[cid]
                acct.baselines = {str(c["key"]): int(c["baseline"]) for c in mine}
                if mine:
                    acct.version += 1
                if cid in after:
                    _expect(acct, {"state_hash_after": after[cid]}, "the ruleset activation")
                    hashes += 1
            continue
        if kind == LedgerRecordType.SESSION_CLOSE:
            recorded = cast("dict[str, str]", p["account_hashes"])
            if set(recorded) != set(accounts):
                raise _MismatchError("session close does not hash exactly the clients")
            debits = credits = 0
            for cid in sorted(accounts):
                acct = accounts[cid]
                if acct.state_hash() != recorded[cid]:
                    raise _MismatchError(f"{cid} session close hash differs from the rebuilt state")
                problem = _identities(acct)
                if problem is not None:
                    raise _MismatchError(problem)
                debits += sum(acct.journal.get(n, 0) for n in _DEBIT_NORMAL)
                credits += sum(acct.journal.get(n, 0) for n in _CREDIT_NORMAL)
            tb = cast("dict[str, int]", p["trial_balance"])
            if (int(tb["debits"]), int(tb["credits"])) != (debits, credits):
                raise _MismatchError(
                    "session close trial balance differs from the rebuilt journals"
                )
            closes += 1
            continue
        cid = p.get("account_id")
        if kind not in _ACCOUNT_RECORDS or cid is None:
            if p.get("state_hash_after") is not None:
                raise _MismatchError(f"{kind.value} carries a state hash that V5 cannot apply")
            continue
        if str(cid) not in accounts:
            raise _MismatchError(f"record for unknown account {cid}")
        acct = accounts[str(cid)]
        if kind == LedgerRecordType.EVENT_APPLIED:
            _event(acct, p)
        elif kind == LedgerRecordType.VALUATION:
            _valuation(acct, p, rec.session, pricing)
        elif kind == LedgerRecordType.SWEEP:
            _sweep(acct, p, rec.session)
        elif kind == LedgerRecordType.STATE_TRANSITION:
            _transition(acct, p, rec.session)
        elif kind == LedgerRecordType.SETTLEMENT:
            _settlement(acct, p)
        elif kind == LedgerRecordType.TXN:
            _txn(acct, p, rec.session, lag_of)
        else:
            _corporate_cash(acct, p, kind, book, cash_checked)
        if p.get("state_hash_after") is not None:
            hashes += 1
        _expect(acct, p, kind.value)
    at.clear()
    if closes == 0:
        return fail(_NAME, "no session close to compare against")
    priced = (
        f"; {pricing.repriced} position valuations re-priced from fresh quotes, "
        f"{pricing.from_record} on stale or missing quotes taken from the records"
        if pricing is not None
        else ""
    )
    return pass_(
        _NAME,
        f"{len(accounts)} accounts rebuilt from initial_state.json; {hashes} state hashes and "
        f"{closes} session closes match; I1 to I7 and the trial balance hold at every close"
        + priced
        + f"; {cash_checked[0]} coupon and maturity payments recomputed",
    )
