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

import pytest

from atlas.contracts.approvals import ApprovalPayload
from atlas.crypto.keys import RunSigner
from atlas.crypto.signing import sign_approval, sign_checkpoint
from atlas.orchestration.config import load_run_config
from atlas.orchestration.runner import run_simulation
from atlas.verifier import verify_package
from atlas.verifier.independent_canonical import canonical_bytes, genesis_hash, record_hash
from atlas.verifier.independent_compliance import verdict_evidence_hash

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
