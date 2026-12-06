"""Tamper demonstration: forge an evidence package thirteen ways and show the verifier catch each.

``atlas tamper-demo`` runs a short simulation signed with a fixed demonstration key, verifies the
clean package, then applies each tamper below to a fresh copy and verifies again. Two attackers:

- *outsider*: can edit files but does not hold the run key. Edits break the hash chain (V1), or
  a re-chained ledger no longer matches the signed checkpoints (V2), or an unchained file no
  longer matches its recomputation (V10, V12).
- *insider*: holds the run key, so can re-sign approvals, recompute the chain and re-sign every
  checkpoint. V1 to V3 then pass; the semantic checks (V3 replay, V5, V7, V8) must catch it.

A tamper counts as caught only if the check it targets fails and the package as a whole fails.
Nothing here is used by a run; it only edits copies of a package it made itself.
"""

import base64
import json
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from atlas.contracts.approvals import ApprovalPayload
from atlas.crypto.keys import RunSigner
from atlas.crypto.signing import sign_approval, sign_checkpoint
from atlas.orchestration.config import load_run_config
from atlas.orchestration.runner import run_simulation
from atlas.verifier import verify_package
from atlas.verifier.independent_canonical import canonical_bytes, genesis_hash, record_hash
from atlas.verifier.independent_compliance import verdict_evidence_hash

Record = dict[str, object]
_DEMO_SEED = bytes(range(32))  # demonstration key only; real runs use a fresh key


@dataclass(frozen=True, slots=True)
class Tamper:
    """One forgery and the check expected to catch it."""

    name: str
    attacker: str  # "outsider" or "insider"
    description: str
    expect: str  # check id such as "V2", or "ANY" for fail-closed cases
    apply: Callable[[Path], None]


@dataclass(frozen=True, slots=True)
class Outcome:
    """What the verifier said about one tampered copy."""

    tamper: Tamper
    package_status: str
    failed_checks: tuple[str, ...]

    @property
    def caught(self) -> bool:
        if self.package_status != "FAIL":
            return False
        return self.tamper.expect == "ANY" or self.tamper.expect in self.failed_checks


def _records(d: Path) -> list[Record]:
    lines = (d / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _write_records(d: Path, records: list[Record]) -> None:
    (d / "ledger.jsonl").write_bytes(b"".join(canonical_bytes(r) + b"\n" for r in records))


def _payload(rec: Record) -> dict[str, object]:
    p = rec["payload"]
    if not isinstance(p, dict):
        raise TypeError("record payload is not an object")
    return p


def _first(records: list[Record], pred: Callable[[Record], bool]) -> int:
    return next(i for i, r in enumerate(records) if pred(r))


def _reseal(d: Path, records: list[Record], signer: RunSigner) -> None:
    """Re-sign approvals, recompute the chain and re-sign checkpoints with ``signer``."""
    envelopes: list[bytes] = []
    checkpoints: list[bytes] = []
    prev = genesis_hash()
    for i, rec in enumerate(records, start=1):
        rec["seq"] = i
        rec["prev_hash"] = prev
        payload = _payload(rec)
        if rec["type"] == "APPROVAL":
            env = sign_approval(signer, ApprovalPayload.model_validate(payload["payload"]))
            payload["payload_hash"] = env.payload_hash
            envelopes.append(canonical_bytes(env) + b"\n")
        if rec["type"] == "CHECKPOINT":
            through = i - 1
            through_hash = str(records[through - 1]["hash"])
            payload["through_seq"] = through
            payload["through_hash"] = through_hash
            row = {
                "through_seq": through,
                "through_hash": through_hash,
                "key_id": signer.key_id,
                "signature_b64": sign_checkpoint(signer, through, through_hash),
            }
            checkpoints.append(canonical_bytes(row) + b"\n")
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


def _insider(d: Path, edit: Callable[[list[Record]], None]) -> None:
    records = _records(d)
    edit(records)
    _reseal(d, records, RunSigner.from_test_seed(_DEMO_SEED))


# Outsider tampers -------------------------------------------------------------------------


def _edit_trade(d: Path) -> None:
    records = _records(d)
    i = _first(records, lambda r: r["type"] == "TXN")
    legs = _payload(records[i]).get("legs")
    if isinstance(legs, list) and legs and isinstance(legs[0], dict):
        legs[0]["quantity"] = int(str(legs[0]["quantity"])) + 1
    else:
        _payload(records[i])["basket_id"] = "B-FORGED"
    _write_records(d, records)


def _rechain_without_key(d: Path) -> None:
    records = _records(d)
    i = _first(records, lambda r: r["type"] == "VALUATION")
    _payload(records[i])["nav_paise"] = int(str(_payload(records[i])["nav_paise"])) + 100_000
    _reseal(d, records, RunSigner.from_test_seed(bytes(32)))  # a key the run never used


def _flip_signature_bit(d: Path) -> None:
    path = d / "signatures.jsonl"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]
    sig = bytearray(base64.b64decode(rows[0]["signature_b64"]))
    sig[5] ^= 1
    rows[0]["signature_b64"] = base64.b64encode(bytes(sig)).decode("ascii")
    path.write_bytes(b"".join(canonical_bytes(r) + b"\n" for r in rows))


def _edit_market_quote(d: Path) -> None:
    path = d / "market_snapshots.jsonl"
    snaps = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]
    snaps[1]["quotes"][0]["clean_price"] = "1.000000"
    text = "".join(json.dumps(s, sort_keys=True, separators=(",", ":")) + "\n" for s in snaps)
    path.write_text(text, encoding="utf-8")


def _loosen_rule(d: Path) -> None:
    path = d / "rules.json"
    rules = json.loads(path.read_text(encoding="utf-8"))
    first = sorted(rules["versions"])[0]
    rules["versions"][first]["globals"]["at_risk_bps"] += 1
    path.write_text(json.dumps(rules), encoding="utf-8")


def _understate_breaches(d: Path) -> None:
    path = d / "summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["counters"]["passive_breach_sessions"] = max(
        0, summary["counters"]["passive_breach_sessions"] - 1
    )
    path.write_text(json.dumps(summary), encoding="utf-8")


def _delete_public_key(d: Path) -> None:
    (d / "public_key.pem").unlink()


# Insider tampers (hold the run key) --------------------------------------------------------


def _forge_unsuitable_approval(d: Path) -> None:
    def edit(records: list[Record]) -> None:
        for v, rec in enumerate(records):
            if rec["type"] != "VERDICT":
                continue
            verdict = _payload(rec)["verdict"]
            if not isinstance(verdict, dict) or verdict["cure_mode"]:
                continue
            basket = verdict["basket_id"]
            a = next(
                (
                    k
                    for k in range(v + 1, len(records))
                    if records[k]["type"] == "APPROVAL"
                    and isinstance(_payload(records[k])["payload"], dict)
                    and _payload(records[k])["payload"]["basket_id"] == basket  # type: ignore[index]
                ),
                None,
            )
            comp = next((c for c in verdict["after"] if c["rule_id"] == "R14"), None)
            if a is None or comp is None:
                continue
            comp["status"] = "BREACH"
            comp["measure"] = str(int(comp["limit"]) + 10)
            comp["violation"] = "10"
            verdict["evidence_hash"] = verdict_evidence_hash(verdict)
            approval = _payload(records[a])["payload"]
            if isinstance(approval, dict):
                approval["evidence_hash"] = verdict["evidence_hash"]
            return
        raise LookupError("no executed normal-mode basket to forge")

    _insider(d, edit)


def _hide_a_breach(d: Path) -> None:
    def edit(records: list[Record]) -> None:
        s = _first(
            records,
            lambda r: (
                r["type"] == "SWEEP" and bool(_payload(r)["failing"] or _payload(r)["unknown"])
            ),
        )
        _payload(records[s])["state"] = "COMPLIANT"

    _insider(d, edit)


def _replay_a_trade(d: Path) -> None:
    def edit(records: list[Record]) -> None:
        i = _first(records, lambda r: r["type"] == "TXN")
        records.insert(i + 1, json.loads(json.dumps(records[i])))

    _insider(d, edit)


def _execute_without_approval(d: Path) -> None:
    def edit(records: list[Record]) -> None:
        i = _first(records, lambda r: r["type"] == "TXN")
        _payload(records[i])["approval_id"] = "A-9999-FORGED-001"

    _insider(d, edit)


def _skim_a_settlement(d: Path) -> None:
    def edit(records: list[Record]) -> None:
        del records[_first(records, lambda r: r["type"] == "SETTLEMENT")]

    _insider(d, edit)


def _invent_cash(d: Path) -> None:
    def edit(records: list[Record]) -> None:
        p = _payload(records[_first(records, lambda r: r["type"] == "VALUATION")])
        for key in ("cash_paise", "nav_paise"):
            value = p[key]
            assert isinstance(value, int)
            p[key] = value + 10_000_000

    _insider(d, edit)


TAMPERS: tuple[Tamper, ...] = (
    Tamper("edit-trade", "outsider", "change a trade's quantity in the ledger", "V1", _edit_trade),
    Tamper(
        "rechain-without-key",
        "outsider",
        "raise one NAV, recompute every hash, re-sign checkpoints with another key",
        "V2",
        _rechain_without_key,
    ),
    Tamper(
        "flip-signature-bit",
        "outsider",
        "flip one bit of an approval signature",
        "V3",
        _flip_signature_bit,
    ),
    Tamper(
        "edit-market-quote",
        "outsider",
        "rewrite a published price in the market snapshots",
        "V10",
        _edit_market_quote,
    ),
    Tamper(
        "loosen-a-rule",
        "outsider",
        "relax a threshold in the published ruleset",
        "V10",
        _loosen_rule,
    ),
    Tamper(
        "understate-breaches",
        "outsider",
        "report one breach session fewer in summary.json",
        "V12",
        _understate_breaches,
    ),
    Tamper(
        "delete-public-key",
        "outsider",
        "remove the public key so nothing can be checked",
        "ANY",
        _delete_public_key,
    ),
    Tamper(
        "execute-without-approval",
        "insider",
        "point a trade at an approval that was never issued, then reseal",
        "V3",
        _execute_without_approval,
    ),
    Tamper(
        "replay-a-trade",
        "insider",
        "execute the same approved basket twice, then reseal",
        "V3",
        _replay_a_trade,
    ),
    Tamper(
        "forge-unsuitable-approval",
        "insider",
        "approve a basket whose post-trade state breaches R14, re-signed with the run key",
        "V7",
        _forge_unsuitable_approval,
    ),
    Tamper(
        "hide-a-breach",
        "insider",
        "mark a breached account-session COMPLIANT, then reseal",
        "V8",
        _hide_a_breach,
    ),
    Tamper(
        "skim-a-settlement",
        "insider",
        "delete a sale's cash settlement (its postings vanish with it), then reseal",
        "V5",
        _skim_a_settlement,
    ),
    Tamper(
        "invent-cash",
        "insider",
        "add 1 lakh rupees to one valuation's cash and NAV, then reseal",
        "V5",
        _invent_cash,
    ),
)


def _failed(d: Path) -> tuple[str, tuple[str, ...]]:
    report = verify_package(d)
    failed = tuple(c.name.split("_", 1)[0] for c in report.checks if c.status == "FAIL")
    return report.status, failed


def run_demo(
    work: Path, *, sessions: int = 10, echo: Callable[[str], None] | None = None
) -> tuple[str, list[Outcome]]:
    """Build a demonstration package in ``work`` and verify it clean and under every tamper."""
    say = echo or (lambda _line: None)
    clean = work / "clean"
    cfg = load_run_config(overrides={"num_sessions": sessions, "workers": 1})
    say(f"Running a {sessions}-session simulation signed with the demonstration key ...")
    run_simulation(cfg, output_dir=clean, signer=RunSigner.from_test_seed(_DEMO_SEED))
    clean_status, clean_failed = _failed(clean)
    say(
        f"Clean package: {clean_status}" + (f" ({', '.join(clean_failed)})" if clean_failed else "")
    )
    outcomes: list[Outcome] = []
    for tamper in TAMPERS:
        copy = work / tamper.name
        shutil.copytree(clean, copy, ignore=shutil.ignore_patterns("verification_report.json"))
        tamper.apply(copy)
        status, failed = _failed(copy)
        outcome = Outcome(tamper, status, failed)
        outcomes.append(outcome)
        verdict = "caught" if outcome.caught else "MISSED"
        say(
            f"  {tamper.attacker:<8} {tamper.name:<26} {verdict:<7} "
            f"failed: {', '.join(failed) or 'none'}"
        )
    return clean_status, outcomes


def main(sessions: int = 10, keep: Path | None = None, echo: Callable[[str], None] = print) -> int:
    """Run the demonstration; return 0 only if the clean package passes and every tamper fails."""
    work = keep if keep is not None else Path(tempfile.mkdtemp(prefix="atlas-tamper-"))
    work.mkdir(parents=True, exist_ok=True)
    try:
        clean_status, outcomes = run_demo(work, sessions=sessions, echo=echo)
    finally:
        if keep is None:
            shutil.rmtree(work, ignore_errors=True)
    caught = sum(o.caught for o in outcomes)
    echo(f"{caught} of {len(outcomes)} tampers caught; clean package {clean_status}.")
    return 0 if clean_status == "PASS" and caught == len(outcomes) else 1
