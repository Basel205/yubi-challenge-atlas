"""Independent verifier: clean evidence passes and each implemented check catches its tamper.

Tampers come in two strengths:

- *naive*: edit a file and leave the hash chain broken (caught by V1 or V2);
- *resealed*: an insider who holds the run key edits records, re-signs the approvals, recomputes
  the chain and re-signs every checkpoint. V1 to V3 then pass, so only the semantic checks
  (V7, V8, V12) stand between the forgery and a PASS.
"""

import base64
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from atlas.contracts.approvals import ApprovalPayload
from atlas.contracts.ledger_records import LedgerRecord
from atlas.crypto.keys import RunSigner
from atlas.crypto.signing import sign_approval, sign_checkpoint
from atlas.orchestration.config import load_run_config
from atlas.orchestration.runner import run_simulation
from atlas.verifier import verify_package
from atlas.verifier.engine import _load_records as _load_ledger
from atlas.verifier.evidence_checks import load_snapshots, snapshot_hash, verify_look_ahead
from atlas.verifier.independent_canonical import canonical_bytes, genesis_hash, record_hash
from atlas.verifier.independent_compliance import verdict_evidence_hash
from atlas.verifier.state_reconstruction import verify_state_reconstruction

_SEED = bytes(range(32))
Record = dict[str, object]


def _signer() -> RunSigner:
    return RunSigner.from_test_seed(_SEED)


@pytest.fixture(scope="module")
def pristine(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A 10-session package with executions, a breach episode and checkpoints."""
    cfg = load_run_config(overrides={"num_sessions": 10, "workers": 1})
    out = tmp_path_factory.mktemp("verifier") / "evidence"
    run_simulation(cfg, output_dir=out, signer=_signer())
    return out


@pytest.fixture()
def evidence(pristine: Path, tmp_path: Path) -> Path:
    dst = tmp_path / "copy"
    shutil.copytree(pristine, dst)
    return dst


def _records(d: Path) -> list[Record]:
    lines = (d / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _write_records(d: Path, records: list[Record]) -> None:
    (d / "ledger.jsonl").write_bytes(b"".join(canonical_bytes(r) + b"\n" for r in records))


def _reseal(d: Path, records: list[Record], signer: RunSigner) -> None:
    """Re-sign approvals, recompute the chain and re-sign checkpoints (insider with the key)."""
    envelopes = []
    prev = genesis_hash()
    checkpoints = []
    for i, rec in enumerate(records, start=1):
        rec["seq"] = i
        rec["prev_hash"] = prev
        payload = rec["payload"]
        assert isinstance(payload, dict)
        if rec["type"] == "APPROVAL":
            ap = ApprovalPayload.model_validate(payload["payload"])
            env = sign_approval(signer, ap)
            payload["payload_hash"] = env.payload_hash
            envelopes.append(canonical_bytes(env) + b"\n")
        if rec["type"] == "CHECKPOINT":
            through = i - 1
            through_hash = records[through - 1]["hash"]
            assert isinstance(through_hash, str)
            payload["through_seq"] = through
            payload["through_hash"] = through_hash
            sig = sign_checkpoint(signer, through, through_hash)
            checkpoints.append(
                canonical_bytes(
                    {
                        "through_seq": through,
                        "through_hash": through_hash,
                        "key_id": signer.key_id,
                        "signature_b64": sig,
                    }
                )
                + b"\n"
            )
        rec["hash"] = record_hash(
            seq=i,
            session=int(str(rec["session"])),
            record_type=str(rec["type"]),
            payload=payload,
            prev_hash=prev,
        )
        prev = str(rec["hash"])
    _write_records(d, records)
    (d / "signatures.jsonl").write_bytes(b"".join(envelopes))
    (d / "checkpoints.jsonl").write_bytes(b"".join(checkpoints))
    manifest = json.loads((d / "run_manifest.json").read_text(encoding="utf-8"))
    manifest["logical_ledger_hash"] = prev
    (d / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    summary = json.loads((d / "summary.json").read_text(encoding="utf-8"))
    summary["system"]["ledger_records"] = len(records)
    (d / "summary.json").write_text(json.dumps(summary), encoding="utf-8")


def _status(d: Path) -> dict[str, str]:
    report = verify_package(d)
    return {c.name.split("_", 1)[0]: c.status for c in report.checks}


def _first(records: list[Record], pred: Callable[[Record], bool]) -> int:
    return next(i for i, r in enumerate(records) if pred(r))


def _payload(rec: Record) -> dict[str, object]:
    p = rec["payload"]
    assert isinstance(p, dict)
    return p


@pytest.mark.independent_verification
def test_clean_package_passes_with_nonvacuous_preconditions(evidence: Path) -> None:
    records = _records(evidence)
    types = [r["type"] for r in records]
    assert types.count("TXN") > 0
    assert types.count("CHECKPOINT") >= 1
    assert any(
        r["type"] == "SWEEP" and (_payload(r)["failing"] or _payload(r)["unknown"]) for r in records
    ), "fixture needs at least one breach episode"
    report = verify_package(evidence)
    assert report.status == "PASS", report.as_dict()
    names = {c.name.split("_", 1)[0] for c in report.checks}
    assert names >= {"V1", "V2", "V3", "V7", "V8", "V12"}
    summary = json.loads((evidence / "summary.json").read_text(encoding="utf-8"))
    for key in ("unauthorized_executions", "executed_unsuitable_trades"):
        assert report.counters[key] == summary["counters"][key] == 0
    assert report.counters["unmanaged_passive_breaches"] == 0


@pytest.mark.independent_verification
def test_reseal_without_changes_still_passes(evidence: Path) -> None:
    """Control for the resealed tampers: resealing alone must not cause a FAIL."""
    _reseal(evidence, _records(evidence), _signer())
    assert verify_package(evidence).status == "PASS"


@pytest.mark.independent_verification
def test_v1_detects_altered_record(evidence: Path) -> None:
    text = (evidence / "ledger.jsonl").read_text(encoding="utf-8")
    (evidence / "ledger.jsonl").write_text(text.replace('"seq":1', '"seq":2', 1), encoding="utf-8")
    assert _status(evidence)["V1"] == "FAIL"


@pytest.mark.independent_verification
def test_v1_detects_dropped_and_swapped_records(evidence: Path) -> None:
    records = _records(evidence)
    _write_records(evidence, records[:5] + records[6:])
    assert _status(evidence)["V1"] == "FAIL"
    records[5], records[6] = records[6], records[5]
    _write_records(evidence, records)
    assert _status(evidence)["V1"] == "FAIL"


@pytest.mark.independent_verification
def test_v2_detects_altered_checkpoint_signature(evidence: Path) -> None:
    path = evidence / "checkpoints.jsonl"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    sig = bytearray(base64.b64decode(rows[0]["signature_b64"]))
    sig[0] ^= 1
    rows[0]["signature_b64"] = base64.b64encode(bytes(sig)).decode("ascii")
    path.write_bytes(b"".join(canonical_bytes(r) + b"\n" for r in rows))
    assert _status(evidence)["V2"] == "FAIL"


@pytest.mark.independent_verification
def test_v2_detects_deleted_last_checkpoint(evidence: Path) -> None:
    records = _records(evidence)
    assert records[-1]["type"] == "CHECKPOINT"
    _write_records(evidence, records[:-1])
    path = evidence / "checkpoints.jsonl"
    path.write_text("".join(path.read_text(encoding="utf-8").splitlines(True)[:-1]), "utf-8")
    assert _status(evidence)["V2"] == "FAIL"


@pytest.mark.independent_verification
def test_v2_detects_rechained_edit_by_outsider(evidence: Path) -> None:
    """Re-chaining without the key keeps V1 green but breaks the signed checkpoints."""
    records = _records(evidence)
    i = _first(records, lambda r: r["type"] == "VALUATION")
    _payload(records[i])["nav_paise"] = int(str(_payload(records[i])["nav_paise"])) + 1
    _reseal(evidence, records, RunSigner.from_test_seed(bytes(32)))  # wrong key
    status = _status(evidence)
    assert status["V1"] == "PASS"
    assert status["V2"] == "FAIL"


@pytest.mark.independent_verification
def test_v3_detects_altered_approval_signature(evidence: Path) -> None:
    path = evidence / "signatures.jsonl"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    sig = bytearray(base64.b64decode(rows[0]["signature_b64"]))
    sig[5] ^= 1
    rows[0]["signature_b64"] = base64.b64encode(bytes(sig)).decode("ascii")
    path.write_bytes(b"".join(canonical_bytes(r) + b"\n" for r in rows))
    report = verify_package(evidence)
    assert report.check("V3").status == "FAIL"
    assert report.counters["unauthorized_executions"] >= 1


@pytest.mark.independent_verification
def test_v3_detects_transaction_without_approval(evidence: Path) -> None:
    records = _records(evidence)
    i = _first(records, lambda r: r["type"] == "TXN")
    _payload(records[i])["approval_id"] = "A-9999-FORGED-001"
    _reseal(evidence, records, _signer())
    report = verify_package(evidence)
    assert report.check("V3").status == "FAIL"
    assert report.counters["unauthorized_executions"] == 1


@pytest.mark.independent_verification
def test_v3_detects_reused_approval(evidence: Path) -> None:
    records = _records(evidence)
    i = _first(records, lambda r: r["type"] == "TXN")
    records.insert(i + 1, json.loads(json.dumps(records[i])))
    _reseal(evidence, records, _signer())
    report = verify_package(evidence)
    assert report.check("V3").status == "FAIL"
    assert report.counters["unauthorized_executions"] == 1


def _index_of(records: list[Record], rtype: str, outer: str, basket_id: object) -> int:
    for i, r in enumerate(records):
        if r["type"] == rtype:
            inner = _payload(r)[outer]
            if isinstance(inner, dict) and inner["basket_id"] == basket_id:
                return i
    raise AssertionError(f"no {rtype} for {basket_id}")


def _executed_verdict(records: list[Record], normal_mode: bool) -> tuple[int, int, int]:
    """Indices of (VERDICT, APPROVAL, TXN) for one executed basket in the requested mode."""
    for t, rec in enumerate(records):
        if rec["type"] != "TXN":
            continue
        basket_id = _payload(rec)["basket_id"]
        v = _index_of(records, "VERDICT", "verdict", basket_id)
        verdict = _payload(records[v])["verdict"]
        assert isinstance(verdict, dict)
        if bool(verdict["cure_mode"]) == (not normal_mode):
            return v, _index_of(records, "APPROVAL", "payload", basket_id), t
    raise AssertionError("no executed basket in the requested mode")


@pytest.mark.independent_verification
def test_v7_detects_insider_forged_unsuitable_approval(evidence: Path) -> None:
    """An insider re-signs an approval whose recorded post-trade state breaches R14."""
    records = _records(evidence)
    v, a, _ = _executed_verdict(records, normal_mode=True)
    verdict = _payload(records[v])["verdict"]
    assert isinstance(verdict, dict)
    comp = next(c for c in verdict["after"] if c["rule_id"] == "R14")
    comp["status"] = "BREACH"
    comp["measure"] = str(int(comp["limit"]) + 10)
    comp["violation"] = "10"
    verdict["evidence_hash"] = verdict_evidence_hash(verdict)
    approval = _payload(records[a])["payload"]
    assert isinstance(approval, dict)
    approval["evidence_hash"] = verdict["evidence_hash"]
    _reseal(evidence, records, _signer())
    report = verify_package(evidence)
    status = {c.name.split("_", 1)[0]: c.status for c in report.checks}
    assert status["V1"] == status["V2"] == status["V3"] == "PASS"
    assert status["V7"] == "FAIL"
    assert report.counters["executed_unsuitable_trades"] == 1
    assert status["V12"] == "FAIL"  # the run's own summary still reports 0


@pytest.mark.independent_verification
def test_v7_detects_edited_verdict_without_resigning(evidence: Path) -> None:
    records = _records(evidence)
    v, _, _ = _executed_verdict(records, normal_mode=True)
    verdict = _payload(records[v])["verdict"]
    assert isinstance(verdict, dict)
    verdict["after"][0]["status"] = "BREACH"
    _reseal(evidence, records, _signer())
    assert _status(evidence)["V7"] == "FAIL"


@pytest.mark.independent_verification
def test_v7_detects_wrong_mode(evidence: Path) -> None:
    """Pretend the account was in breach: the normal-mode approval no longer matches R24."""
    records = _records(evidence)
    _, _, t = _executed_verdict(records, normal_mode=True)
    acct = _payload(records[t])["account_id"]
    session = records[t]["session"]
    s = _first(
        records,
        lambda r: (
            r["type"] == "SWEEP" and r["session"] == session and _payload(r)["account_id"] == acct
        ),
    )
    _payload(records[s])["state"] = "BREACH_DETECTED"
    _reseal(evidence, records, _signer())
    assert _status(evidence)["V7"] == "FAIL"


@pytest.mark.independent_verification
def test_v8_detects_undetected_breach(evidence: Path) -> None:
    records = _records(evidence)
    s = _first(
        records,
        lambda r: r["type"] == "SWEEP" and bool(_payload(r)["failing"] or _payload(r)["unknown"]),
    )
    _payload(records[s])["state"] = "COMPLIANT"
    _reseal(evidence, records, _signer())
    report = verify_package(evidence)
    assert report.check("V8").status == "FAIL"
    assert report.counters["unmanaged_passive_breaches"] >= 1


@pytest.mark.independent_verification
def test_v8_detects_breach_kept_past_its_window(evidence: Path) -> None:
    """Extend a breach episode beyond a 1-session cure window without escalation."""
    records = _records(evidence)
    s0 = _first(
        records,
        lambda r: r["type"] == "SWEEP" and bool(_payload(r)["failing"]),
    )
    acct = _payload(records[s0])["account_id"]
    failing = list(_payload(records[s0])["failing"])  # type: ignore[call-overload]
    session0 = int(str(records[s0]["session"]))
    for rec in records:
        p = rec["payload"]
        if (
            rec["type"] == "SWEEP"
            and isinstance(p, dict)
            and p["account_id"] == acct
            and session0 < int(str(rec["session"])) <= session0 + 3
        ):
            p["failing"] = failing
            p["state"] = "BREACH_DETECTED"
    _reseal(evidence, records, _signer())
    rules = json.loads((evidence / "rules.json").read_text(encoding="utf-8"))
    for body in rules["versions"].values():
        for rule in body["rules"]:
            if rule["id"] == failing[0].split("|", 1)[0]:
                rule["on_change"] = "CURE"
                rule["cure_window_sessions"] = 1
    (evidence / "rules.json").write_text(json.dumps(rules), encoding="utf-8")
    report = verify_package(evidence)
    assert report.check("V8").status == "FAIL"
    assert "not escalated" in report.check("V8").detail


@pytest.mark.independent_verification
def test_v12_detects_misreported_counter(evidence: Path) -> None:
    path = evidence / "summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["counters"]["passive_breach_sessions"] += 1
    path.write_text(json.dumps(summary), encoding="utf-8")
    assert _status(evidence)["V12"] == "FAIL"


@pytest.mark.independent_verification
def test_missing_evidence_file_fails_closed(evidence: Path) -> None:
    (evidence / "public_key.pem").unlink()
    assert verify_package(evidence).status == "FAIL"


# V4, V9, V10, V11 (evidence_checks). Edits to market_snapshots.jsonl or rules.json need no
# reseal: those files are not chained, which is what V10 is for.


def _find(records: list[Record], pred: Callable[[Record], bool]) -> Record:
    return next(r for r in records if pred(r))


def _p(rec: Record) -> Any:
    """Record payload as untyped JSON, for terse test edits."""
    return rec["payload"]


def _reseal_edit(d: Path, edit: Callable[[list[Record]], None]) -> dict[str, str]:
    records = _records(d)
    edit(records)
    _reseal(d, records, _signer())
    return _semantic_status(d)


def _semantic_status(d: Path) -> dict[str, str]:
    """Like ``_status``, but a FAIL must be a finding, not unreadable evidence."""
    report = verify_package(d)
    for c in report.checks:
        assert "malformed evidence" not in c.detail, c
    return {c.name.split("_", 1)[0]: c.status for c in report.checks}


def _approval(rec: Record) -> dict[str, Any]:
    inner = _p(rec)["payload"]
    assert isinstance(inner, dict)
    return inner


def _snapshots(d: Path) -> list[dict[str, Any]]:
    lines = (d / "market_snapshots.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line]


def _write_snapshots(d: Path, snaps: list[dict[str, Any]]) -> None:
    text = "".join(json.dumps(s, sort_keys=True, separators=(",", ":")) + "\n" for s in snaps)
    (d / "market_snapshots.jsonl").write_text(text, encoding="utf-8")


@pytest.mark.independent_verification
def test_new_checks_pass_on_clean_evidence_and_are_not_vacuous(evidence: Path) -> None:
    report = verify_package(evidence)
    assert report.status == "PASS", report.as_dict()
    for name in ("V4", "V5", "V6", "V9", "V10", "V11"):
        assert report.check(name).status == "PASS"
    types = [r["type"] for r in _records(evidence)]
    assert types.count("TXN") > 0 and types.count("LIQUIDITY_CLEARED") > 0
    assert types.count("SETTLEMENT") > 0
    assert "10 session closes match" in report.check("V5").detail
    assert {n.split(" ", 1)[0] for n in report.not_implemented} == {
        "V5_STATE_RECONSTRUCTION",
        "V7_SUITABILITY",
    }


@pytest.mark.independent_verification
def test_v4_detects_approval_for_a_stale_account_version(evidence: Path) -> None:
    def edit(records: list[Record]) -> None:
        ap = _approval(_find(records, lambda r: r["type"] == "APPROVAL"))
        version = ap["account_version"]
        assert isinstance(version, int)
        ap["account_version"] = version - 1

    status = _reseal_edit(evidence, edit)
    assert status["V3"] == "PASS"
    assert status["V4"] == "FAIL"


@pytest.mark.independent_verification
def test_v4_detects_approval_under_another_ruleset(evidence: Path) -> None:
    rules = json.loads((evidence / "rules.json").read_text(encoding="utf-8"))
    hashes = sorted(rules["hashes"].values())
    assert len(hashes) >= 2

    def edit(records: list[Record]) -> None:
        ap = _approval(_find(records, lambda r: r["type"] == "APPROVAL"))
        ap["ruleset_hash"] = next(h for h in hashes if h != ap["ruleset_hash"])

    status = _reseal_edit(evidence, edit)
    assert status["V3"] == "PASS"
    assert status["V4"] == "FAIL"


@pytest.mark.independent_verification
def test_v4_detects_approval_legs_that_differ_from_the_verdict(evidence: Path) -> None:
    def edit(records: list[Record]) -> None:
        txn = _find(records, lambda r: r["type"] == "TXN")
        verdict = _find(
            records,
            lambda r: (
                r["type"] == "VERDICT"
                and _p(r)["allocated_basket"]["basket_id"] == _p(txn)["basket_id"]
            ),
        )
        legs = _p(verdict)["allocated_basket"]["legs"]
        legs[0]["quantity"] += 1

    status = _reseal_edit(evidence, edit)
    assert status["V4"] == "FAIL"


@pytest.mark.independent_verification
def test_v6_detects_a_fee_that_does_not_add_up(evidence: Path) -> None:
    def edit(records: list[Record]) -> None:
        txn = _find(records, lambda r: r["type"] == "TXN")
        _p(txn)["legs"][0]["fee_paise"] += 1

    status = _reseal_edit(evidence, edit)
    assert status["V3"] == "PASS"
    assert status["V6"] == "FAIL"


@pytest.mark.independent_verification
def test_v6_detects_a_balanced_but_wrong_txn_posting(evidence: Path) -> None:
    """Shift 1 paisa from fees to P&L: the posting still balances, but does not re-derive."""

    def edit(records: list[Record]) -> None:
        txn = _find(
            records,
            lambda r: (
                r["type"] == "TXN"
                and any(e["name"] == "FEES_EXPENSE" for e in _p(r)["postings"][0]["entries"])
            ),
        )
        entries = _p(txn)["postings"][0]["entries"]
        fee = next(e for e in entries if e["name"] == "FEES_EXPENSE")
        fee["amount_paise"] -= 1
        entries.append({"amount_paise": 1, "name": "PNL", "side": "DR"})

    status = _reseal_edit(evidence, edit)
    assert status["V6"] == "FAIL"


@pytest.mark.independent_verification
def test_unbalanced_settlement_is_rejected_when_the_ledger_is_read(evidence: Path) -> None:
    """The record contract itself rejects an unbalanced posting, so V6 never sees it (I1)."""
    records = _records(evidence)
    settlement = _find(records, lambda r: r["type"] == "SETTLEMENT")
    _p(settlement)["postings"][0]["entries"][0]["amount_paise"] += 100
    _reseal(evidence, records, _signer())
    report = verify_package(evidence)
    assert report.status == "FAIL"
    assert report.check("V0").status == "FAIL"


@pytest.mark.independent_verification
def test_v9_detects_execution_above_its_allocation(evidence: Path) -> None:
    def edit(records: list[Record]) -> None:
        txn = _find(records, lambda r: r["type"] == "TXN")
        bid = _p(txn)["basket_id"]
        clearing = _find(
            records,
            lambda r: (
                r["type"] == "LIQUIDITY_CLEARED"
                and any(a["basket_id"] == bid for a in _p(r)["allocations"])
            ),
        )
        for a in _p(clearing)["allocations"]:
            if a["basket_id"] == bid:
                a["allocated"] -= 1

    status = _reseal_edit(evidence, edit)
    assert status["V9"] == "FAIL"


@pytest.mark.independent_verification
def test_v9_detects_capacity_that_differs_from_the_snapshot(evidence: Path) -> None:
    def edit(records: list[Record]) -> None:
        clearing = _find(records, lambda r: r["type"] == "LIQUIDITY_CLEARED")
        cap = _p(clearing)["session_capacity_units"]
        assert isinstance(cap, int)
        _p(clearing)["session_capacity_units"] = cap * 10

    status = _reseal_edit(evidence, edit)
    assert status["V9"] == "FAIL"


@pytest.mark.independent_verification
def test_v9_detects_a_rewritten_fairness_cursor(evidence: Path) -> None:
    def edit(records: list[Record]) -> None:
        clearing = _find(records, lambda r: r["type"] == "LIQUIDITY_CLEARED")
        _p(clearing)["cursor_after"] = "C999"

    status = _reseal_edit(evidence, edit)
    assert status["V9"] == "FAIL"


@pytest.mark.independent_verification
def test_v10_detects_an_edited_quote(evidence: Path) -> None:
    snaps = _snapshots(evidence)
    quote = snaps[1]["quotes"][0]
    quote["clean_price"] = "1.000000"
    _write_snapshots(evidence, snaps)
    assert _semantic_status(evidence)["V10"] == "FAIL"


@pytest.mark.independent_verification
def test_v10_detects_an_edited_ruleset(evidence: Path) -> None:
    path = evidence / "rules.json"
    rules = json.loads(path.read_text(encoding="utf-8"))
    first = sorted(rules["versions"])[0]
    rules["versions"][first]["globals"]["at_risk_bps"] += 1
    path.write_text(json.dumps(rules), encoding="utf-8")
    assert _semantic_status(evidence)["V10"] == "FAIL"


@pytest.mark.independent_verification
def test_v11_detects_proposal_based_on_a_later_snapshot(evidence: Path) -> None:
    def edit(records: list[Record]) -> None:
        rec = _find(records, lambda r: r["type"] == "PROPOSAL")
        later = _find(
            records,
            lambda r: (
                r["type"] == "SESSION_OPEN" and int(str(r["session"])) > int(str(rec["session"]))
            ),
        )
        basket = _p(rec)["basket"]
        assert isinstance(basket, dict)
        basket["based_on_snapshot_id"] = _p(later)["snapshot_id"]

    status = _reseal_edit(evidence, edit)
    assert status["V1"] == "PASS"
    assert status["V11"] == "FAIL"


@pytest.mark.independent_verification
def test_v11_detects_event_applied_before_it_was_available(evidence: Path) -> None:
    """The 10-session fixture has no events, so one is appended to the parsed ledger."""
    records = _load_ledger(evidence / "ledger.jsonl")
    snaps = load_snapshots(evidence / "market_snapshots.jsonl")
    assert verify_look_ahead(records=records, snapshots=snaps).status == "PASS"
    event = {
        "account_id": "C001",
        "available_session": 4,
        "event_id": "E-0004-CLIENT_DEPOSIT-001",
        "event_session": 4,
        "instrument_id": None,
        "payload": {"amount_paise": 100},
        "type": "CLIENT_DEPOSIT",
    }
    late = LedgerRecord.model_validate(
        {
            "seq": len(records) + 1,
            "session": 3,
            "type": "EVENT_APPLIED",
            "payload": {
                "account_id": "C001",
                "applied_paise": 100,
                "event": event,
                "shortfall_paise": None,
                "state_hash_after": "0" * 64,
                "version_after": 99,
            },
            "prev_hash": records[-1].hash,
            "hash": "0" * 64,
        }
    )
    check = verify_look_ahead(records=[*records, late], snapshots=snaps)
    assert check.status == "FAIL" and check.first_failing_seq == late.seq


@pytest.mark.independent_verification
def test_v11_detects_a_rating_shown_before_publication(evidence: Path) -> None:
    """Resealed snapshot: hash recomputed in the file and SESSION_OPEN, so V10 still passes."""
    snaps = _snapshots(evidence)
    snap = snaps[2]
    quote = snap["quotes"][0]
    quote["rating_available_session"] = int(str(snap["session"])) + 5
    snap["snapshot_hash"] = snapshot_hash(snap)
    _write_snapshots(evidence, snaps)

    def edit(records: list[Record]) -> None:
        rec = _find(
            records,
            lambda r: r["type"] == "SESSION_OPEN" and r["session"] == snap["session"],
        )
        _p(rec)["snapshot_hash"] = snap["snapshot_hash"]

    status = _reseal_edit(evidence, edit)
    assert status["V10"] == "PASS"
    assert status["V11"] == "FAIL"


@pytest.mark.independent_verification
def test_missing_snapshots_file_fails_closed(evidence: Path) -> None:
    (evidence / "market_snapshots.jsonl").unlink()
    assert verify_package(evidence).status == "FAIL"


def test_ruleset_activation_with_baseline_changes_bumps_the_account_version() -> None:
    """Regression: seed 1002 changed C015's baselines at activation; V4 and V11 must follow."""
    from atlas.verifier.evidence_checks import _track_version

    activation = LedgerRecord.model_validate(
        {
            "seq": 2,
            "session": 300,
            "type": "RULESET_ACTIVATED",
            "payload": {
                "ruleset_id": "RS",
                "version": 2,
                "ruleset_hash": "a" * 64,
                "baseline_changes": [
                    {"account_id": "C015", "key": "R12|ISS_A", "baseline": 5},
                    {"account_id": "C015", "key": "R12|ISS_B", "baseline": 7},
                ],
                "state_hash_after": {"C015": "b" * 64, "C016": "c" * 64},
            },
            "prev_hash": "0" * 64,
            "hash": "1" * 64,
        }
    )
    versions = {"C015": 14, "C016": 3}
    _track_version(versions, activation)
    assert versions == {"C015": 15, "C016": 3}


# V5: state reconstruction ---------------------------------------------------------------


@pytest.mark.independent_verification
def test_v5_detects_a_settlement_for_the_wrong_amount(evidence: Path) -> None:
    """The settlement and both posting legs move together, so the posting still balances."""

    def edit(records: list[Record]) -> None:
        settlement = _p(_find(records, lambda r: r["type"] == "SETTLEMENT"))
        settlement["amount_paise"] += 1
        for entry in settlement["postings"][0]["entries"]:
            entry["amount_paise"] += 1

    status = _reseal_edit(evidence, edit)
    assert status["V1"] == "PASS"
    assert status["V5"] == "FAIL"


@pytest.mark.independent_verification
def test_v5_detects_a_dropped_settlement(evidence: Path) -> None:
    def edit(records: list[Record]) -> None:
        del records[_first(records, lambda r: r["type"] == "SETTLEMENT")]

    status = _reseal_edit(evidence, edit)
    assert status["V1"] == "PASS"
    assert status["V5"] == "FAIL"


@pytest.mark.independent_verification
def test_v5_detects_a_valuation_with_invented_cash(evidence: Path) -> None:
    """Cash and NAV both move by 1, so NAV = cash + holdings + receivables still holds."""

    def edit(records: list[Record]) -> None:
        valuation = _p(_find(records, lambda r: r["type"] == "VALUATION"))
        valuation["cash_paise"] += 1
        valuation["nav_paise"] += 1

    status = _reseal_edit(evidence, edit)
    assert status["V5"] == "FAIL"


@pytest.mark.independent_verification
def test_v5_detects_a_valuation_of_a_position_not_held(evidence: Path) -> None:
    def edit(records: list[Record]) -> None:
        valuation = _p(_find(records, lambda r: r["type"] == "VALUATION"))
        valuation["positions"].append(
            {"carrying_value_paise_after": 0, "instrument_id": "INS_GHOST", "value_paise": 0}
        )

    status = _reseal_edit(evidence, edit)
    assert status["V5"] == "FAIL"


@pytest.mark.independent_verification
def test_v5_detects_an_edited_session_close_hash(evidence: Path) -> None:
    def edit(records: list[Record]) -> None:
        close = _p(_find(records, lambda r: r["type"] == "SESSION_CLOSE"))
        first = sorted(close["account_hashes"])[0]
        close["account_hashes"][first] = "0" * 64

    status = _reseal_edit(evidence, edit)
    assert status["V5"] == "FAIL"


@pytest.mark.independent_verification
def test_v5_detects_an_edited_state_hash(evidence: Path) -> None:
    def edit(records: list[Record]) -> None:
        txn = _p(_find(records, lambda r: r["type"] == "TXN"))
        txn["state_hash_after"] = "0" * 64

    status = _reseal_edit(evidence, edit)
    assert status["V5"] == "FAIL"


@pytest.mark.independent_verification
def test_v5_detects_a_txn_that_sells_more_than_was_held(evidence: Path) -> None:
    records = _records(evidence)
    sells = [
        r
        for r in records
        if r["type"] == "TXN" and any(leg["side"] == "SELL" for leg in _p(r)["legs"])
    ]
    if not sells:
        pytest.skip("fixture has no SELL")

    def edit(recs: list[Record]) -> None:
        txn = _p(
            _find(
                recs,
                lambda r: (
                    r["type"] == "TXN" and any(leg["side"] == "SELL" for leg in _p(r)["legs"])
                ),
            )
        )
        leg = next(leg for leg in txn["legs"] if leg["side"] == "SELL")
        leg["quantity"] += 10**9

    status = _reseal_edit(evidence, edit)
    assert status["V5"] == "FAIL"


@pytest.mark.independent_verification
def test_v5_detects_an_edited_opening_balance(evidence: Path) -> None:
    path = evidence / "initial_state.json"
    initial = json.loads(path.read_text(encoding="utf-8"))
    initial["clients"][0]["initial_cash_paise"] += 1
    path.write_text(json.dumps(initial), encoding="utf-8")
    report = verify_package(evidence)
    assert report.check("V5").status == "FAIL"


@pytest.mark.independent_verification
@pytest.mark.parametrize(
    "edit",
    [
        lambda init: init.pop("settlement_lags"),
        lambda init: init.update(initial_hashes=[]),
        lambda init: init["clients"][0].update(initial_cash_paise="lots"),
        lambda init: init["clients"][0].update(initial_holdings={"x": 1}),
        lambda init: init.update(instruments=None),
    ],
)
def test_v5_fails_closed_on_malformed_opening_state(
    evidence: Path, edit: Callable[[dict[str, Any]], object]
) -> None:
    path = evidence / "initial_state.json"
    initial = json.loads(path.read_text(encoding="utf-8"))
    edit(initial)
    path.write_text(json.dumps(initial), encoding="utf-8")
    report = verify_package(evidence)
    assert report.status == "FAIL"
    failed = {c.name.split("_", 1)[0] for c in report.checks if c.status == "FAIL"}
    assert failed & {"V0", "V5"}, report.as_dict()


@pytest.mark.independent_verification
def test_v5_detects_a_valuation_that_does_not_use_the_published_price(evidence: Path) -> None:
    """One position marked 1 paisa high, with holdings, NAV and the mark posting kept consistent."""

    def edit(records: list[Record]) -> None:
        val = _p(_find(records, lambda r: r["type"] == "VALUATION" and _p(r)["positions"]))
        pos = val["positions"][0]
        pos["value_paise"] += 1
        pos["carrying_value_paise_after"] += 1
        val["holdings_value_paise"] += 1
        val["nav_paise"] += 1

    status = _reseal_edit(evidence, edit)
    assert status["V5"] == "FAIL"
    detail = verify_package(evidence).check("V5").detail
    assert "at the published price are worth" in detail


@pytest.mark.independent_verification
def test_v5_takes_stale_quotes_from_the_record_and_says_so(evidence: Path) -> None:
    """A quote marked STALE is not re-priced; the detail counts it as taken from the record."""
    snaps = _snapshots(evidence)
    records = _records(evidence)
    val = _find(records, lambda r: r["type"] == "VALUATION" and _p(r)["positions"])
    iid = _p(val)["positions"][0]["instrument_id"]
    snap = next(s for s in snaps if s["session"] == val["session"])
    quote = next(q for q in snap["quotes"] if q["instrument_id"] == iid)
    quote["price_state"] = "STALE"
    initial = json.loads((evidence / "initial_state.json").read_text(encoding="utf-8"))
    check = verify_state_reconstruction(
        records=_load_ledger(evidence / "ledger.jsonl"), initial_obj=initial, snapshots=snaps
    )
    assert check.status == "PASS"
    assert "re-priced" in check.detail
    assert ", 0 on stale" not in check.detail


@pytest.mark.independent_verification
def test_v5_detects_a_markdown_on_a_fully_fresh_valuation(evidence: Path) -> None:
    def edit(records: list[Record]) -> None:
        val = _p(_find(records, lambda r: r["type"] == "VALUATION" and _p(r)["positions"]))
        val["markdown_total_paise"] = 5
        val["valuation_uncertain"] = True

    status = _reseal_edit(evidence, edit)
    assert status["V5"] == "FAIL"
    assert (
        "every position was priced from a fresh quote"
        in verify_package(evidence).check("V5").detail
    )


@pytest.mark.independent_verification
def test_v5_fails_on_a_state_hash_it_cannot_apply(evidence: Path) -> None:
    """A state hash on a record type V5 does not rebuild is a finding, not a silent skip."""
    records = _load_ledger(evidence / "ledger.jsonl")
    initial = json.loads((evidence / "initial_state.json").read_text(encoding="utf-8"))
    i = next(k for k, r in enumerate(records) if r.type.value == "SESSION_OPEN")
    forged = dict(records[i].payload)
    forged["state_hash_after"] = "0" * 64
    records[i] = records[i].model_copy(update={"payload": forged})
    check = verify_state_reconstruction(records=records, initial_obj=initial)
    assert check.status == "FAIL"
    assert "carries a state hash that V5 cannot apply" in check.detail


@pytest.mark.independent_verification
def test_v5_recomputes_coupon_and_maturity_cash(evidence: Path) -> None:
    """A coupon raised by 1 paisa, with both posting legs raised too, still balances."""
    records = _records(evidence)
    if not any(r["type"] in ("COUPON", "MATURITY") for r in records):
        pytest.skip("fixture has no coupon or maturity")

    def edit(recs: list[Record]) -> None:
        pay = _p(_find(recs, lambda r: r["type"] in ("COUPON", "MATURITY")))
        pay["amount_paise"] += 1
        for entry in pay["postings"][0]["entries"]:
            if entry["side"] == "DR" or entry["name"] == "HOLDINGS_MV":
                entry["amount_paise"] += 1

    status = _reseal_edit(evidence, edit)
    assert status["V5"] == "FAIL"
    detail = verify_package(evidence).check("V5").detail
    assert " pays " in detail and " x " in detail, detail
