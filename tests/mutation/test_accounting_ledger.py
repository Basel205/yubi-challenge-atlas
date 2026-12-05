"""Postings, identities I1 to I7, and the hash-chained ledger, called directly at their edges.

Written to kill mutants of ``accounting/`` and ``ledger/``: every posting's exact entries
(including a fee of 0 or 1 and a P&L of -1, 0 or 1), each identity broken by one paisa, a
ledger whose last line is torn in each of five ways (truncated) or whose middle line is
(rejected), resume truncation around SESSION_CLOSE and CHECKPOINT, the batch and single-record
writers agreeing hash for hash, and fsync calls per policy.
"""

import base64
import hashlib
import importlib
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from atlas.accounting.chart_of_accounts import is_debit_normal
from atlas.accounting.journal import credit_total, debit_total, trial_balance_pair
from atlas.accounting.nav import account_nav_paise, aggregate_trial_balance
from atlas.accounting.postings import (
    post_buy,
    post_coupon,
    post_default_write_down,
    post_deposit,
    post_mark,
    post_maturity,
    post_recovery_payment,
    post_sell,
    post_settlement,
    post_withdrawal,
)
from atlas.accounting.reconciliation import verify_account_identities
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.ledger_records import LedgerRecord, LedgerRecordType, Posting
from atlas.core.errors import InvariantViolation, LedgerCorrupt
from atlas.core.hashing import genesis_hash, sha256_hex
from atlas.crypto.keys import RunSigner
from atlas.domain.account import AccountState, Position, Receivable
from atlas.domain.valuation import ValuationSnapshot
from atlas.ledger.checkpoints import create_checkpoint, verify_checkpoint_entry
from atlas.ledger.reader import read_checkpoints, read_ledger, read_signatures
from atlas.ledger.records import build_ledger_record, compute_record_hash
from atlas.ledger.recovery import recover_torn_tail, truncate_to_last_session_close
from atlas.ledger.replay import replay_ledger
from atlas.ledger.writer import LedgerWriter, compute_evidence_hash

_base_state = importlib.import_module("tests.property.test_accounting_properties")._base_state
GEN = genesis_hash({"test": "mutation"})
SIGNER = RunSigner.from_test_seed(b"\x44" * 32)


def _entries(p: Posting | None) -> list[tuple[str, str, int]] | None:
    return None if p is None else [(e.name, e.side, e.amount_paise) for e in p.entries]


# Postings -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("posting", "expected"),
    [
        (post_deposit("C", 5), [("CASH", "DR", 5), ("CLIENT_CAPITAL", "CR", 5)]),
        (post_withdrawal("C", 5), [("CLIENT_CAPITAL", "DR", 5), ("CASH", "CR", 5)]),
        (post_settlement("C", 5), [("CASH", "DR", 5), ("RECEIVABLES", "CR", 5)]),
        (post_coupon("C", 5), [("CASH", "DR", 5), ("HOLDINGS_MV", "CR", 5)]),
        (
            post_buy("C", gross_paise=10, fee_paise=0),
            [("HOLDINGS_MV", "DR", 10), ("CASH", "CR", 10)],
        ),
        (
            post_buy("C", gross_paise=10, fee_paise=1),
            [("HOLDINGS_MV", "DR", 10), ("FEES_EXPENSE", "DR", 1), ("CASH", "CR", 11)],
        ),
        # Sell at carrying value with no costs: no P&L line.
        (
            post_sell(
                "C",
                gross_paise=10,
                fee_paise=0,
                penalty_paise=0,
                net_paise=10,
                carrying_sold_paise=10,
            ),
            [("RECEIVABLES", "DR", 10), ("HOLDINGS_MV", "CR", 10)],
        ),
        # Gain of 1, fee 1 and penalty 1.
        (
            post_sell(
                "C",
                gross_paise=11,
                fee_paise=1,
                penalty_paise=1,
                net_paise=9,
                carrying_sold_paise=10,
            ),
            [
                ("RECEIVABLES", "DR", 9),
                ("FEES_EXPENSE", "DR", 2),
                ("HOLDINGS_MV", "CR", 10),
                ("PNL", "CR", 1),
            ],
        ),
        # Loss of 1, penalty only.
        (
            post_sell(
                "C",
                gross_paise=9,
                fee_paise=0,
                penalty_paise=1,
                net_paise=8,
                carrying_sold_paise=10,
            ),
            [
                ("RECEIVABLES", "DR", 8),
                ("FEES_EXPENSE", "DR", 1),
                ("HOLDINGS_MV", "CR", 10),
                ("PNL", "DR", 1),
            ],
        ),
        # Fee only, of exactly 1.
        (
            post_sell(
                "C",
                gross_paise=10,
                fee_paise=1,
                penalty_paise=0,
                net_paise=9,
                carrying_sold_paise=10,
            ),
            [("RECEIVABLES", "DR", 9), ("FEES_EXPENSE", "DR", 1), ("HOLDINGS_MV", "CR", 10)],
        ),
        # Zero carrying value (a written-off holding) and net of 1: all P&L.
        (
            post_sell(
                "C", gross_paise=1, fee_paise=0, penalty_paise=0, net_paise=1, carrying_sold_paise=0
            ),
            [("RECEIVABLES", "DR", 1), ("PNL", "CR", 1)],
        ),
        # Nothing at all: a single zero CASH line keeps the posting non-empty.
        (
            post_sell(
                "C", gross_paise=0, fee_paise=0, penalty_paise=0, net_paise=0, carrying_sold_paise=0
            ),
            [("CASH", "DR", 0)],
        ),
        (
            post_maturity("C", amount_paise=10, carrying_paise=10),
            [("CASH", "DR", 10), ("HOLDINGS_MV", "CR", 10)],
        ),
        (
            post_maturity("C", amount_paise=11, carrying_paise=10),
            [("CASH", "DR", 11), ("HOLDINGS_MV", "CR", 10), ("PNL", "CR", 1)],
        ),
        (
            post_maturity("C", amount_paise=9, carrying_paise=10),
            [("CASH", "DR", 9), ("HOLDINGS_MV", "CR", 10), ("PNL", "DR", 1)],
        ),
        (
            post_maturity("C", amount_paise=1, carrying_paise=0),
            [("CASH", "DR", 1), ("PNL", "CR", 1)],
        ),
        (
            post_recovery_payment("C", amount_paise=10, carrying_paise=10),
            [("CASH", "DR", 10), ("HOLDINGS_MV", "CR", 10)],
        ),
        (
            post_recovery_payment("C", amount_paise=11, carrying_paise=10),
            [("CASH", "DR", 11), ("HOLDINGS_MV", "CR", 10), ("PNL", "CR", 1)],
        ),
        (
            post_recovery_payment("C", amount_paise=9, carrying_paise=10),
            [("CASH", "DR", 9), ("HOLDINGS_MV", "CR", 10), ("PNL", "DR", 1)],
        ),
        (
            post_recovery_payment("C", amount_paise=1, carrying_paise=0),
            [("CASH", "DR", 1), ("PNL", "CR", 1)],
        ),
        (post_default_write_down("C", 0), None),
        (post_default_write_down("C", 1), [("PNL", "DR", 1), ("HOLDINGS_MV", "CR", 1)]),
        (post_mark("C", 0), None),
        (post_mark("C", 1), [("HOLDINGS_MV", "DR", 1), ("PNL", "CR", 1)]),
        (post_mark("C", -1), [("PNL", "DR", 1), ("HOLDINGS_MV", "CR", 1)]),
    ],
)
def test_posting_entries_are_exact(
    posting: Posting | None, expected: list[tuple[str, str, int]] | None
) -> None:
    assert _entries(posting) == expected


def test_a_negative_write_down_is_no_posting() -> None:
    assert post_default_write_down("C", -1) is None


# Journal, NAV and chart of accounts -----------------------------------------------------

JOURNAL = {
    "CASH": 1,
    "HOLDINGS_MV": 10,
    "RECEIVABLES": 100,
    "FEES_EXPENSE": 1000,
    "CLIENT_CAPITAL": 10_000,
    "PNL": 100_000,
}


def test_trial_balance_sums_each_side() -> None:
    assert debit_total(JOURNAL) == 1111
    assert credit_total(JOURNAL) == 110_000
    assert trial_balance_pair(JOURNAL) == (1111, 110_000)
    assert trial_balance_pair({}) == (0, 0)


def test_chart_of_accounts_sides() -> None:
    assert [is_debit_normal(n) for n in ("CASH", "FEES_EXPENSE", "PNL", "CLIENT_CAPITAL")] == [
        True,
        True,
        False,
        False,
    ]
    with pytest.raises(KeyError):
        is_debit_normal("SUSPENSE")


def _state(cash: int = 7, carrying: int = 30, qty: int = 3, recv: int = 5) -> AccountState:
    st: AccountState = _base_state(1)
    st.cash_paise = cash
    st.positions = {"INS001": Position("INS001", qty, carrying, 0)}
    st.receivables = [Receivable("R1", "SALE", recv, 1, None)]
    nav = cash + carrying + recv
    st.journal = {
        "CASH": cash,
        "HOLDINGS_MV": carrying,
        "RECEIVABLES": recv,
        "FEES_EXPENSE": 2,
        "CLIENT_CAPITAL": nav + 2 - 4,
        "PNL": 4,
    }
    return st


def test_nav_and_aggregate_trial_balance() -> None:
    a = _state()
    b = _state(cash=1)
    b.account_id = "C000"
    assert account_nav_paise(a) == 42
    assert account_nav_paise(b) == 36
    assert aggregate_trial_balance([a, b]) == (44 + 38, 44 + 38)


def _identity(st: AccountState, valuation: ValuationSnapshot | None = None) -> str:
    try:
        verify_account_identities(st, valuation=valuation)
    except InvariantViolation as exc:
        return str(exc).split(" failed")[0]
    return "OK"


def _broken(mutate: Callable[[AccountState], None], **kw: int) -> str:
    st = _state(**kw)
    mutate(st)
    return _identity(st)


def test_a_consistent_state_passes_every_identity() -> None:
    assert _identity(_state()) == "OK"
    # Boundaries: zero cash, an empty position and a zero receivable are all legal.
    assert _identity(_state(cash=0, carrying=0, qty=0, recv=0)) == "OK"


def test_each_identity_fails_on_a_one_paisa_error() -> None:
    def bump(name: str, by: int = 1) -> Callable[[AccountState], None]:
        return lambda st: st.journal.__setitem__(name, st.journal.get(name, 0) + by)

    # I1: one more paisa on the debit side only.
    assert _broken(bump("FEES_EXPENSE")) == "Identity I1"
    assert _broken(bump("PNL", -1)) == "Identity I1"

    def neg_cash(st: AccountState) -> None:
        st.cash_paise = -1
        st.journal["CASH"] = -1
        st.journal["CLIENT_CAPITAL"] -= 8

    assert _broken(neg_cash) == "Identity I4"

    def neg_qty(st: AccountState) -> None:
        st.positions["INS001"].quantity = -1

    assert _broken(neg_qty) == "Identity I5"

    def neg_recv(st: AccountState) -> None:
        st.receivables[0].amount_paise = -1
        st.journal["RECEIVABLES"] = -1
        st.journal["CLIENT_CAPITAL"] -= 6

    assert _broken(neg_recv) == "Identity I7"

    def carry(st: AccountState) -> None:
        st.positions["INS001"].carrying_value_paise += 1

    assert _broken(carry) == "Identity I6"

    def cash_drift(st: AccountState) -> None:
        st.cash_paise += 1

    assert _broken(cash_drift) == "Identity I2"

    def recv_drift(st: AccountState) -> None:
        st.receivables[0].amount_paise += 1

    assert _broken(recv_drift) == "Identity I2"

    # I3 (NAV == capital + PNL - fees) follows from I1 and I2, so no state reaches its check.


def _valuation(holdings: int) -> ValuationSnapshot:
    return ValuationSnapshot(
        account_id="C001",
        session=0,
        cash_paise=7,
        holdings_value_paise=holdings,
        receivables_paise=5,
        nav_paise=7 + holdings + 5,
        nav_upper_paise=7 + holdings + 5,
        liquid_paise=0,
        markdown_total_paise=0,
        valuation_uncertain=False,
        positions=(),
        missing_price_instruments=(),
        stale_instruments=(),
    )


def test_i2_uses_the_valuation_when_one_is_given() -> None:
    assert _identity(_state(), _valuation(30)) == "OK"
    assert _identity(_state(), _valuation(31)) == "Identity I2"


# Records and the reader -----------------------------------------------------------------


def _open(seq: int, prev: str, session: int = 0) -> LedgerRecord:
    return build_ledger_record(
        seq=seq,
        session=session,
        record_type=LedgerRecordType.SESSION_OPEN,
        payload={"date": "2025-04-01", "snapshot_id": f"M-{seq:04d}", "snapshot_hash": "a" * 64},
        prev_hash=prev,
    )


def _chain(n: int, prev: str = GEN) -> list[LedgerRecord]:
    out: list[LedgerRecord] = []
    for seq in range(1, n + 1):
        rec = _open(seq, prev)
        out.append(rec)
        prev = rec.hash
    return out


def _line(rec: LedgerRecord) -> bytes:
    return json.dumps(rec.model_dump(mode="json"), separators=(",", ":")).encode() + b"\n"


def _write(path: Path, recs: list[LedgerRecord], tail: bytes = b"") -> None:
    path.write_bytes(b"".join(_line(r) for r in recs) + tail)


def test_record_hash_needs_a_32_byte_hex_prev_hash() -> None:
    kw: dict[str, object] = {
        "seq": 1,
        "session": 0,
        "record_type": LedgerRecordType.SESSION_OPEN,
        "payload": {},
    }
    with pytest.raises(LedgerCorrupt, match="hex"):
        compute_record_hash(prev_hash="zz" * 32, **kw)  # type: ignore[arg-type]
    with pytest.raises(LedgerCorrupt, match="32 bytes"):
        compute_record_hash(prev_hash="ab" * 31, **kw)  # type: ignore[arg-type]
    assert len(compute_record_hash(prev_hash="ab" * 32, **kw)) == 64  # type: ignore[arg-type]


def test_typed_and_dict_payloads_seal_to_the_same_hash() -> None:
    payload, _ = create_checkpoint(signer=SIGNER, through_seq=1, through_hash="b" * 64)
    as_model = build_ledger_record(
        seq=2, session=0, record_type=LedgerRecordType.CHECKPOINT, payload=payload, prev_hash=GEN
    )
    as_dict = build_ledger_record(
        seq=2,
        session=0,
        record_type=LedgerRecordType.CHECKPOINT,
        payload={"through_seq": 1, "through_hash": "b" * 64},
        prev_hash=GEN,
    )
    assert as_model.hash == as_dict.hash != "0" * 64


def test_reader_accepts_a_clean_chain_and_empty_or_missing_files(tmp_path: Path) -> None:
    p = tmp_path / "ledger.jsonl"
    assert read_ledger(p) == []
    p.write_bytes(b"")
    assert read_ledger(p) == []
    recs = _chain(3)
    _write(p, recs)
    assert [r.hash for r in read_ledger(p, expected_genesis_hash=GEN)] == [r.hash for r in recs]
    # Without a genesis the first prev_hash is taken on trust.
    assert len(read_ledger(p)) == 3
    with pytest.raises(LedgerCorrupt, match="prev_hash"):
        read_ledger(p, expected_genesis_hash="c" * 64)


def test_reader_rejects_each_defect(tmp_path: Path) -> None:
    p = tmp_path / "ledger.jsonl"
    recs = _chain(3)
    _write(p, recs, tail=b"")
    p.write_bytes(p.read_bytes()[:-1])
    with pytest.raises(LedgerCorrupt, match="newline"):
        read_ledger(p)
    _write(p, [recs[0], recs[2]])
    with pytest.raises(LedgerCorrupt, match="Sequence gap"):
        read_ledger(p)
    forged = recs[1].model_copy(update={"session": 9})
    _write(p, [recs[0], forged, recs[2]])
    with pytest.raises(LedgerCorrupt, match="Hash mismatch"):
        read_ledger(p)
    other = _chain(2, prev="d" * 64)
    _write(p, [recs[0], other[1]])
    with pytest.raises(LedgerCorrupt, match="prev_hash"):
        read_ledger(p)
    p.write_bytes(_line(recs[0]) + b"{not json}\n")
    with pytest.raises(LedgerCorrupt, match="line 2"):
        read_ledger(p)


def test_sidecar_readers_skip_blank_lines_and_reject_bad_ones(tmp_path: Path) -> None:
    sp = tmp_path / "signatures.jsonl"
    cp = tmp_path / "checkpoints.jsonl"
    assert read_signatures(sp) == [] and read_checkpoints(cp) == []
    _, entry = create_checkpoint(signer=SIGNER, through_seq=4, through_hash="e" * 64)
    cp.write_text("\n" + entry.model_dump_json() + "\n  \n", encoding="utf-8")
    assert read_checkpoints(cp) == [entry]
    cp.write_text(entry.model_dump_json() + "\n{}\n", encoding="utf-8")
    with pytest.raises(LedgerCorrupt, match="line 2"):
        read_checkpoints(cp)
    sp.write_text("\n\n", encoding="utf-8")
    assert read_signatures(sp) == []
    sp.write_text("{}\n", encoding="utf-8")
    with pytest.raises(LedgerCorrupt, match="line 1"):
        read_signatures(sp)


def test_checkpoint_entry_verifies_only_with_its_own_key() -> None:
    _, entry = create_checkpoint(signer=SIGNER, through_seq=4, through_hash="e" * 64)
    assert verify_checkpoint_entry(SIGNER.verifier, entry)
    other = RunSigner.from_test_seed(b"\x55" * 32)
    assert not verify_checkpoint_entry(other.verifier, entry)
    moved = entry.model_copy(update={"through_seq": 5})
    assert not verify_checkpoint_entry(SIGNER.verifier, moved)
    relabelled = entry.model_copy(update={"key_id": other.key_id})
    assert not verify_checkpoint_entry(other.verifier, relabelled)
    sig = base64.b64decode(entry.signature_b64)
    assert len(sig) == 64


# Torn-tail recovery ---------------------------------------------------------------------


def _torn_tails(recs: list[LedgerRecord]) -> dict[str, bytes]:
    last = recs[-1]
    return {
        "no_newline": _line(last)[:-1],
        "bad_json": b"{broken\n",
        "seq": _line(last.model_copy(update={"seq": 9})),
        "prev_hash": _line(_open(len(recs), "f" * 64)),
        "hash": _line(last.model_copy(update={"hash": "0" * 64})),
    }


@pytest.mark.parametrize("kind", ["no_newline", "bad_json", "seq", "prev_hash", "hash"])
def test_a_torn_last_line_is_truncated_exactly(tmp_path: Path, kind: str) -> None:
    p = tmp_path / "ledger.jsonl"
    recs = _chain(3)
    good = b"".join(_line(r) for r in recs[:2])
    tail = _torn_tails(recs)[kind]
    p.write_bytes(good + tail)
    out = recover_torn_tail(p, expected_genesis_hash=GEN)
    assert [r.seq for r in out.valid_records] == [1, 2]
    assert (out.truncated_bytes, out.truncated_records) == (len(tail), 1)
    assert p.read_bytes() == good


@pytest.mark.parametrize("kind", ["bad_json", "seq", "prev_hash", "hash"])
def test_the_same_defect_mid_file_is_rejected(tmp_path: Path, kind: str) -> None:
    p = tmp_path / "ledger.jsonl"
    recs = _chain(3)
    bad = _torn_tails(recs)[kind] if kind != "prev_hash" else _line(_open(3, "f" * 64))
    if kind == "seq":
        bad = _line(recs[1].model_copy(update={"seq": 9}))
    if kind == "hash":
        bad = _line(recs[1].model_copy(update={"hash": "0" * 64}))
    if kind == "prev_hash":
        bad = _line(_open(2, "f" * 64))
    before = _line(recs[0]) + bad + _line(recs[2])
    p.write_bytes(before)
    with pytest.raises(LedgerCorrupt):
        recover_torn_tail(p, expected_genesis_hash=GEN)
    assert p.read_bytes() == before


def test_missing_newline_mid_file_is_rejected(tmp_path: Path) -> None:
    p = tmp_path / "ledger.jsonl"
    # splitlines only yields a newline-less line at the end, so build it with a lone CR.
    recs = _chain(2)
    p.write_bytes(_line(recs[0])[:-1] + b"\r" + _line(recs[1]))
    with pytest.raises(LedgerCorrupt, match="Non-terminal"):
        recover_torn_tail(p)


def test_a_clean_ledger_is_left_alone(tmp_path: Path) -> None:
    p = tmp_path / "ledger.jsonl"
    assert recover_torn_tail(p).valid_records == []
    p.write_bytes(b"")
    assert recover_torn_tail(p).truncated_records == 0
    _write(p, _chain(2))
    out = recover_torn_tail(p, expected_genesis_hash=GEN)
    assert (len(out.valid_records), out.truncated_bytes, out.truncated_records) == (2, 0, 0)


# Writer ---------------------------------------------------------------------------------


def _writer(tmp_path: Path, policy: str = "none", genesis: str | None = GEN) -> LedgerWriter:
    return LedgerWriter(
        ledger_path=tmp_path / "ledger.jsonl",
        signatures_path=tmp_path / "signatures.jsonl",
        checkpoints_path=tmp_path / "checkpoints.jsonl",
        genesis=genesis,
        fsync_policy=policy,  # type: ignore[arg-type]
    )


_OPEN: dict[str, object] = {
    "date": "2025-04-01",
    "snapshot_id": "M-0000",
    "snapshot_hash": "a" * 64,
}
_INC: dict[str, object] = {"kind": "TEST", "account_id": None, "details": "x"}


def test_batch_and_single_appends_seal_the_same_chain(tmp_path: Path) -> None:
    a = _writer(tmp_path / "a")
    b = _writer(tmp_path / "b")
    single = [
        a.append_record(session=0, record_type=LedgerRecordType.SESSION_OPEN, payload=_OPEN),
        a.append_record(session=0, record_type=LedgerRecordType.INCIDENT, payload=_INC),
        a.append_record(session=1, record_type=LedgerRecordType.INCIDENT, payload=_INC),
    ]
    batch = b.append_batch(
        [
            (0, LedgerRecordType.SESSION_OPEN, _OPEN),
            (0, LedgerRecordType.INCIDENT, _INC),
            (1, LedgerRecordType.INCIDENT, _INC),
        ]
    )
    assert [r.hash for r in single] == [r.hash for r in batch]
    assert [r.seq for r in batch] == [1, 2, 3]
    assert (a.next_seq, a.last_hash) == (b.next_seq, b.last_hash) == (4, batch[-1].hash)
    assert a.records_in_session == b.records_in_session == 3
    assert (tmp_path / "a" / "ledger.jsonl").read_bytes() == (
        tmp_path / "b" / "ledger.jsonl"
    ).read_bytes()
    assert b.append_batch([]) == []
    assert b.next_seq == 4


def test_session_open_restarts_the_session_counter(tmp_path: Path) -> None:
    w = _writer(tmp_path)
    w.append_record(session=0, record_type=LedgerRecordType.INCIDENT, payload=_INC)
    w.append_record(session=0, record_type=LedgerRecordType.INCIDENT, payload=_INC)
    assert w.records_in_session == 2
    w.append_record(session=1, record_type=LedgerRecordType.SESSION_OPEN, payload=_OPEN)
    assert w.records_in_session == 1
    w.append_batch(
        [(1, LedgerRecordType.INCIDENT, _INC), (2, LedgerRecordType.SESSION_OPEN, _OPEN)]
    )
    assert w.records_in_session == 1
    w.append_batch([(2, LedgerRecordType.INCIDENT, _INC)])
    assert w.records_in_session == 2
    w.reset_session_counter()
    assert w.records_in_session == 0


def test_a_reopened_writer_continues_the_chain(tmp_path: Path) -> None:
    w = _writer(tmp_path)
    r1 = w.append_record(session=0, record_type=LedgerRecordType.SESSION_OPEN, payload=_OPEN)
    w2 = _writer(tmp_path)
    assert (w2.next_seq, w2.last_hash) == (2, r1.hash)
    w2.append_record(session=0, record_type=LedgerRecordType.INCIDENT, payload=_INC)
    assert [r.seq for r in read_ledger(tmp_path / "ledger.jsonl", expected_genesis_hash=GEN)] == [
        1,
        2,
    ]
    # A writer without an explicit genesis uses the ATLAS genesis and does not check seq 1.
    fresh = _writer(tmp_path / "fresh", genesis=None)
    assert fresh.last_hash == genesis_hash({"system": "ATLAS"})
    assert _writer(tmp_path, genesis=None).next_seq == 3


def test_a_reopened_writer_records_the_torn_tail(tmp_path: Path) -> None:
    w = _writer(tmp_path)
    w.append_record(session=3, record_type=LedgerRecordType.SESSION_OPEN, payload=_OPEN)
    with (tmp_path / "ledger.jsonl").open("ab") as fh:
        fh.write(b'{"seq":2')
    w2 = _writer(tmp_path)
    recs = read_ledger(tmp_path / "ledger.jsonl", expected_genesis_hash=GEN)
    assert [r.type for r in recs] == [LedgerRecordType.SESSION_OPEN, LedgerRecordType.WAL_RECOVERY]
    assert recs[1].session == 3
    assert recs[1].payload == {"truncated_bytes": 8, "truncated_records": 1}
    assert w2.next_seq == 3


def test_checkpoint_covers_the_last_record_and_needs_one(tmp_path: Path) -> None:
    w = _writer(tmp_path)
    with pytest.raises(LedgerCorrupt):
        w.write_checkpoint(signer=SIGNER, session=0)
    r1 = w.append_record(session=0, record_type=LedgerRecordType.SESSION_OPEN, payload=_OPEN)
    ck = w.write_checkpoint(signer=SIGNER, session=0)
    assert ck.seq == 2
    assert ck.payload == {"through_seq": 1, "through_hash": r1.hash}
    (entry,) = read_checkpoints(tmp_path / "checkpoints.jsonl")
    assert (entry.through_seq, entry.through_hash) == (1, r1.hash)
    assert verify_checkpoint_entry(SIGNER.verifier, entry)


def test_evidence_hash_binds_both_sidecars(tmp_path: Path) -> None:
    w = _writer(tmp_path)
    w.append_record(session=0, record_type=LedgerRecordType.SESSION_OPEN, payload=_OPEN)
    sp, cp = tmp_path / "signatures.jsonl", tmp_path / "checkpoints.jsonl"
    assert sp.exists() and sp.read_bytes() == b""
    expect = sha256_hex(
        bytes.fromhex(w.last_hash) + hashlib.sha256(b"").digest() + hashlib.sha256(b"").digest()
    )
    assert w.evidence_hash() == expect
    w.write_checkpoint(signer=SIGNER, session=0)
    ck_bytes = cp.read_bytes()
    with_ck = sha256_hex(
        bytes.fromhex(w.last_hash)
        + hashlib.sha256(b"").digest()
        + hashlib.sha256(ck_bytes).digest()
    )
    assert w.evidence_hash() == with_ck
    missing = compute_evidence_hash(
        logical_ledger_hash=w.last_hash,
        signatures_path=tmp_path / "nope1",
        checkpoints_path=tmp_path / "nope2",
    )
    empty = hashlib.sha256(b"").digest()
    assert missing == sha256_hex(bytes.fromhex(w.last_hash) + empty + empty)


@pytest.mark.parametrize(
    ("policy", "single", "batch", "checkpoint"),
    [("every_record", 1, 2, 2), ("per_batch", 0, 1, 2), ("none", 0, 0, 0)],
)
def test_fsync_calls_follow_the_policy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    policy: str,
    single: int,
    batch: int,
    checkpoint: int,
) -> None:
    calls: list[int] = []
    monkeypatch.setattr("atlas.ledger.writer.os.fsync", lambda fd: calls.append(fd))
    w = _writer(tmp_path, policy)
    w.append_record(session=0, record_type=LedgerRecordType.SESSION_OPEN, payload=_OPEN)
    assert len(calls) == single
    calls.clear()
    w.append_batch([(0, LedgerRecordType.INCIDENT, _INC), (0, LedgerRecordType.INCIDENT, _INC)])
    assert len(calls) == batch
    calls.clear()
    w.write_checkpoint(signer=SIGNER, session=0)
    assert len(calls) == checkpoint
    calls.clear()
    w.append_record(session=0, record_type=LedgerRecordType.INCIDENT, payload=_INC, fsync=True)
    assert len(calls) == 1
    calls.clear()
    w.append_record(session=0, record_type=LedgerRecordType.INCIDENT, payload=_INC, fsync=False)
    assert calls == []


# Resume truncation ----------------------------------------------------------------------


def _close(w: LedgerWriter, session: int) -> LedgerRecord:
    return w.append_record(
        session=session,
        record_type=LedgerRecordType.SESSION_CLOSE,
        payload={
            "account_hashes": {},
            "trial_balance": {"debits": "0", "credits": "0"},
            "records_in_session": 1,
        },
    )


def _header(w: LedgerWriter) -> LedgerRecord:
    return w.append_record(
        session=0,
        record_type=LedgerRecordType.RUN_HEADER,
        payload={
            "schema_version": 1,
            "master_seed": 1,
            "config_hash": "c",
            "ruleset_hashes": {"RS": "h"},
            "instrument_book_hash": "i",
            "client_set_hash": "k",
            "calendar_hash": "d",
            "fsync_policy": "none",
            "num_sessions": 3,
        },
    )


def test_resume_keeps_through_the_last_close_and_its_checkpoint(tmp_path: Path) -> None:
    w = _writer(tmp_path)
    _header(w)
    w.append_record(session=0, record_type=LedgerRecordType.SESSION_OPEN, payload=_OPEN)
    _close(w, 0)
    w.write_checkpoint(signer=SIGNER, session=0)
    w.append_record(session=1, record_type=LedgerRecordType.SESSION_OPEN, payload=_OPEN)
    w.write_checkpoint(signer=SIGNER, session=1)
    lp, cp = tmp_path / "ledger.jsonl", tmp_path / "checkpoints.jsonl"
    retained, done = truncate_to_last_session_close(
        lp, checkpoints_path=cp, expected_genesis_hash=GEN
    )
    assert done == 1
    assert [r.seq for r in retained] == [1, 2, 3, 4]
    assert len(read_ledger(lp, expected_genesis_hash=GEN)) == 4
    # The checkpoint through seq 3 is kept (3 <= 4); the one through seq 5 is dropped.
    assert [e.through_seq for e in read_checkpoints(cp)] == [3]


def test_resume_without_a_trailing_checkpoint_cuts_at_the_close(tmp_path: Path) -> None:
    w = _writer(tmp_path)
    _header(w)
    _close(w, 0)
    _close(w, 1)
    w.append_record(session=2, record_type=LedgerRecordType.SESSION_OPEN, payload=_OPEN)
    retained, done = truncate_to_last_session_close(
        tmp_path / "ledger.jsonl", expected_genesis_hash=GEN
    )
    assert (done, [r.seq for r in retained]) == (2, [1, 2, 3])


def test_resume_before_any_close_keeps_only_the_header(tmp_path: Path) -> None:
    w = _writer(tmp_path)
    _header(w)
    w.append_record(session=0, record_type=LedgerRecordType.SESSION_OPEN, payload=_OPEN)
    retained, done = truncate_to_last_session_close(
        tmp_path / "ledger.jsonl", expected_genesis_hash=GEN
    )
    assert (done, [r.type for r in retained]) == (0, [LedgerRecordType.RUN_HEADER])
    w2 = _writer(tmp_path / "b")
    w2.append_record(session=0, record_type=LedgerRecordType.SESSION_OPEN, payload=_OPEN)
    sp = tmp_path / "b" / "signatures.jsonl"
    sp.write_text('{"approval_id": "A-1"}\n', encoding="utf-8")
    cp = tmp_path / "b" / "checkpoints.jsonl"
    cp.write_text('{"through_seq": 1}\n', encoding="utf-8")
    retained, done = truncate_to_last_session_close(
        tmp_path / "b" / "ledger.jsonl", signatures_path=sp, checkpoints_path=cp
    )
    assert (retained, done) == ([], 0)
    assert (tmp_path / "b" / "ledger.jsonl").read_bytes() == b""
    assert sp.read_text(encoding="utf-8") == ""
    assert cp.read_text(encoding="utf-8") == ""
    assert truncate_to_last_session_close(tmp_path / "none.jsonl") == ([], 0)


# Replay ---------------------------------------------------------------------------------


def test_replay_of_an_empty_ledger_returns_the_genesis(tmp_path: Path) -> None:
    st = _base_state(1)
    out = replay_ledger(
        initial_accounts={"C001": st},
        profiles_by_account={},
        book=InstrumentBook(instruments={}),
        settlement_lags={},
        ledger_path=tmp_path / "missing.jsonl",
        expected_genesis_hash=GEN,
    )
    assert out.logical_ledger_hash == GEN and out.records == ()
    assert out.accounts["C001"] is not st
    assert out.accounts["C001"].state_hash() == st.state_hash()


def test_replay_rejects_a_session_close_hash_that_does_not_match(tmp_path: Path) -> None:
    st = _base_state(1)
    w = _writer(tmp_path)
    w.append_record(
        session=0,
        record_type=LedgerRecordType.SESSION_CLOSE,
        payload={
            "account_hashes": {"C001": st.state_hash()},
            "trial_balance": {"debits": "1", "credits": "1"},
            "records_in_session": 1,
        },
    )
    book = InstrumentBook(instruments={})
    kw: dict[str, object] = {
        "profiles_by_account": {},
        "book": book,
        "settlement_lags": {},
        "ledger_path": tmp_path / "ledger.jsonl",
        "expected_genesis_hash": GEN,
    }
    ok = replay_ledger(initial_accounts={"C001": st}, **kw)  # type: ignore[arg-type]
    assert ok.logical_ledger_hash == w.last_hash
    other = _base_state(2)
    with pytest.raises(InvariantViolation, match="state_hash mismatch"):
        replay_ledger(initial_accounts={"C001": other}, **kw)  # type: ignore[arg-type]


# Second pass: edges the first mutation run showed untested ------------------------------


@pytest.mark.parametrize(
    ("posting", "expected"),
    [
        # A carrying value of exactly 1 is still credited out of HOLDINGS_MV.
        (
            post_sell(
                "C", gross_paise=1, fee_paise=0, penalty_paise=0, net_paise=1, carrying_sold_paise=1
            ),
            [("RECEIVABLES", "DR", 1), ("HOLDINGS_MV", "CR", 1)],
        ),
        (
            post_maturity("C", amount_paise=1, carrying_paise=1),
            [("CASH", "DR", 1), ("HOLDINGS_MV", "CR", 1)],
        ),
        (
            post_recovery_payment("C", amount_paise=1, carrying_paise=1),
            [("CASH", "DR", 1), ("HOLDINGS_MV", "CR", 1)],
        ),
    ],
)
def test_a_carrying_value_of_one_paisa_is_posted(
    posting: Posting, expected: list[tuple[str, str, int]]
) -> None:
    assert _entries(posting) == expected


def test_missing_journal_lines_read_as_zero() -> None:
    # No CASH line and zero cash: consistent.
    st = _state(cash=0)
    del st.journal["CASH"]
    assert _identity(st) == "OK"
    # Funded by P&L alone, with no CLIENT_CAPITAL line.
    st = _state()
    st.journal = {"CASH": 7, "HOLDINGS_MV": 30, "RECEIVABLES": 5, "PNL": 42}
    assert _identity(st) == "OK"


def test_checkpoint_entries_start_at_seq_one(tmp_path: Path) -> None:
    _, entry = create_checkpoint(signer=SIGNER, through_seq=1, through_hash="e" * 64)
    cp = tmp_path / "checkpoints.jsonl"
    cp.write_text(entry.model_dump_json().replace('"through_seq":1', '"through_seq":0') + "\n")
    with pytest.raises(LedgerCorrupt):
        read_checkpoints(cp)


def test_missing_or_empty_ledger_recovers_to_nothing(tmp_path: Path) -> None:
    p = tmp_path / "ledger.jsonl"
    for _ in range(2):
        out = recover_torn_tail(p)
        assert (out.valid_records, out.truncated_bytes, out.truncated_records) == ([], 0, 0)
        p.write_bytes(b"")


def _raw(recs: list[LedgerRecord], path: Path) -> None:
    _write(path, recs)


def _rec(seq: int, prev: str, rtype: LedgerRecordType, payload: dict[str, object]) -> LedgerRecord:
    return build_ledger_record(
        seq=seq, session=0, record_type=rtype, payload=payload, prev_hash=prev
    )


_CLOSE: dict[str, object] = {
    "account_hashes": {},
    "trial_balance": {"debits": "0", "credits": "0"},
    "records_in_session": 1,
}


def _ledger(tmp_path: Path, kinds: list[str]) -> Path:
    """A chain of CLOSE / CKPT / OPEN records in the given order (no RUN_HEADER)."""
    recs: list[LedgerRecord] = []
    prev = GEN
    for seq, kind in enumerate(kinds, start=1):
        if kind == "CLOSE":
            rec = _rec(seq, prev, LedgerRecordType.SESSION_CLOSE, _CLOSE)
        elif kind == "CKPT":
            rec = _rec(
                seq, prev, LedgerRecordType.CHECKPOINT, {"through_seq": 1, "through_hash": prev}
            )
        else:
            rec = _rec(seq, prev, LedgerRecordType.SESSION_OPEN, _OPEN)
        recs.append(rec)
        prev = rec.hash
    p = tmp_path / "ledger.jsonl"
    _raw(recs, p)
    return p


@pytest.mark.parametrize(
    ("kinds", "kept", "done"),
    [
        (["OPEN", "CLOSE"], 2, 1),  # ends on a close
        (["OPEN", "CLOSE", "CKPT"], 3, 1),  # ends on a close and its checkpoint
        (["CLOSE", "OPEN"], 1, 1),  # the close is the first record
        (["CLOSE", "CKPT", "OPEN"], 2, 1),
        (["CKPT", "OPEN"], 0, 0),  # no close and no RUN_HEADER
        (["OPEN", "OPEN"], 0, 0),
    ],
)
def test_resume_cut_points(tmp_path: Path, kinds: list[str], kept: int, done: int) -> None:
    p = _ledger(tmp_path, kinds)
    retained, n = truncate_to_last_session_close(p, expected_genesis_hash=GEN)
    assert (len(retained), n) == (kept, done)
    assert len(read_ledger(p, expected_genesis_hash=GEN)) == kept


def test_resume_tolerates_absent_sidecars_and_blank_lines(tmp_path: Path) -> None:
    p = _ledger(tmp_path, ["OPEN", "CLOSE", "OPEN"])
    retained, _ = truncate_to_last_session_close(
        p,
        signatures_path=tmp_path / "absent_sigs.jsonl",
        checkpoints_path=tmp_path / "absent_ckpts.jsonl",
    )
    assert len(retained) == 2
    assert not (tmp_path / "absent_sigs.jsonl").exists()
    cp = tmp_path / "checkpoints.jsonl"
    sp = tmp_path / "signatures.jsonl"
    # A checkpoint through exactly the last kept seq is kept; blank lines are dropped.
    cp.write_text('{"through_seq": 2}\n\n{"through_seq": 3}\n', encoding="utf-8")
    sp.write_text('\n{"approval_id": "A-GONE"}\n', encoding="utf-8")
    truncate_to_last_session_close(p, signatures_path=sp, checkpoints_path=cp)
    assert cp.read_text(encoding="utf-8") == '{"through_seq": 2}\n'
    assert sp.read_text(encoding="utf-8") == ""


def test_resume_keeps_signatures_of_retained_approvals_only(tmp_path: Path) -> None:
    from atlas.contracts.approvals import SignatureEnvelope
    from atlas.contracts.ledger_records import ApprovalRecordPayload

    approved = importlib.import_module("tests.invariants.test_toctou_and_r05")._setup_fixture()[5]
    w = _writer(tmp_path)
    w.append_record(
        session=0,
        record_type=LedgerRecordType.APPROVAL,
        payload=ApprovalRecordPayload(
            payload=approved.payload, payload_hash=approved.envelope.payload_hash
        ),
    )
    w.append_signature(approved.envelope)
    _close(w, 0)
    other = SignatureEnvelope(
        approval_id="A-LATER", payload_hash="p", signature_b64="s", key_id="k"
    )
    w.append_signature(other)
    w.append_record(session=1, record_type=LedgerRecordType.SESSION_OPEN, payload=_OPEN)
    sp = tmp_path / "signatures.jsonl"
    assert [e.approval_id for e in read_signatures(sp)] == [
        approved.envelope.approval_id,
        "A-LATER",
    ]
    truncate_to_last_session_close(tmp_path / "ledger.jsonl", signatures_path=sp)
    assert read_signatures(sp) == [approved.envelope]
    assert sp.read_text(encoding="utf-8").endswith("}\n")


def test_wal_recovery_takes_the_session_of_the_last_good_record(tmp_path: Path) -> None:
    w = _writer(tmp_path)
    w.append_record(session=0, record_type=LedgerRecordType.SESSION_OPEN, payload=_OPEN)
    w.append_record(session=4, record_type=LedgerRecordType.INCIDENT, payload=_INC)
    with (tmp_path / "ledger.jsonl").open("ab") as fh:
        fh.write(b"{")
    _writer(tmp_path)
    recs = read_ledger(tmp_path / "ledger.jsonl", expected_genesis_hash=GEN)
    assert (recs[-1].type, recs[-1].session) == (LedgerRecordType.WAL_RECOVERY, 4)


def test_wal_recovery_of_a_ledger_with_no_good_record_is_session_zero(tmp_path: Path) -> None:
    (tmp_path / "ledger.jsonl").write_bytes(b'{"seq":1')
    w = _writer(tmp_path)
    (rec,) = read_ledger(tmp_path / "ledger.jsonl", expected_genesis_hash=GEN)
    assert (rec.seq, rec.session, rec.type) == (1, 0, LedgerRecordType.WAL_RECOVERY)
    assert w.next_seq == 2


def test_replay_skips_records_for_unknown_accounts_and_returns_the_last_hash(
    tmp_path: Path,
) -> None:
    from atlas.contracts.events import Event, EventType

    st = _base_state(1)
    ev = Event(
        event_id="E-0000-CLIENT_DEPOSIT-001",
        type=EventType.CLIENT_DEPOSIT,
        event_session=0,
        available_session=0,
        account_id="C999",
        instrument_id=None,
        payload={"amount_paise": 5},
    )
    w = _writer(tmp_path)
    w.append_record(
        session=0,
        record_type=LedgerRecordType.EVENT_APPLIED,
        payload={
            "event": ev.model_dump(mode="json"),
            "account_id": "C999",
            "version_after": 2,
            "state_hash_after": "0" * 64,
            "applied_paise": 5,
        },
    )
    last = w.append_record(session=0, record_type=LedgerRecordType.INCIDENT, payload=_INC)
    out = replay_ledger(
        initial_accounts={"C001": st},
        profiles_by_account={},
        book=InstrumentBook(instruments={}),
        settlement_lags={},
        ledger_path=tmp_path / "ledger.jsonl",
        expected_genesis_hash=GEN,
    )
    assert out.logical_ledger_hash == last.hash
    assert set(out.accounts) == {"C001"}
    assert out.accounts["C001"].state_hash() == st.state_hash()
