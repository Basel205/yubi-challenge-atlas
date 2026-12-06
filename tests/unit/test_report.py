"""report.html: self-contained, offline, built only from the evidence package, and consistent."""

import json
import re
from pathlib import Path

import pytest

from atlas.crypto.keys import RunSigner
from atlas.orchestration.config import load_run_config
from atlas.orchestration.runner import run_simulation
from atlas.reporting import write_report
from atlas.reporting.evidence_data import collect
from atlas.reporting.html import render_report
from atlas.verifier import verify_package

_MAX_BYTES = 15 * 1024 * 1024


@pytest.fixture(scope="module")
def package(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cfg = load_run_config(overrides={"num_sessions": 12, "workers": 1})
    out = tmp_path_factory.mktemp("report") / "evidence"
    run_simulation(cfg, output_dir=out, signer=RunSigner.from_test_seed(bytes(range(32))))
    verify_package(out)
    write_report(out)
    return out


def _embedded(doc: str) -> dict[str, object]:
    m = re.search(r'<script type="application/json" id="atlas-data">(.*?)</script>', doc, re.S)
    assert m is not None
    data = json.loads(m.group(1))
    assert isinstance(data, dict)
    return data


def test_report_is_self_contained_and_offline(package: Path) -> None:
    doc = (package / "report.html").read_text(encoding="utf-8")
    assert len(doc.encode("utf-8")) < _MAX_BYTES
    assert "default-src 'none'" in doc
    # No external resource of any kind: no src/href to a URL, no fetch, no imports.
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", doc, re.I)
    assert not re.search(r"\bfetch\(|XMLHttpRequest|import\(|@import|url\(\s*['\"]?http", doc)
    for section in ('id="overview"', 'id="clients"', 'id="verification"', 'id="provenance"'):
        assert section in doc


def test_embedded_data_matches_the_package(package: Path) -> None:
    data = _embedded((package / "report.html").read_text(encoding="utf-8"))
    manifest = json.loads((package / "run_manifest.json").read_text(encoding="utf-8"))
    report = json.loads((package / "verification_report.json").read_text(encoding="utf-8"))
    run = data["run"]
    assert isinstance(run, dict)
    assert run["logical_hash"] == manifest["logical_ledger_hash"]
    assert run["sessions"] == 12
    verification = data["verification"]
    assert isinstance(verification, dict)
    assert verification["status"] == report["status"] == "PASS"
    assert len(verification["checks"]) == len(report["checks"]) > 0


def test_numbers_reconcile_with_production_outputs(package: Path) -> None:
    data = collect(package)
    results = {
        c["client_id"]: c
        for c in json.loads((package / "client_results.json").read_text(encoding="utf-8"))
    }
    summary = json.loads((package / "summary.json").read_text(encoding="utf-8"))
    clients = data["clients"]
    assert {c["id"] for c in clients} == set(results)
    for c in clients:
        res = results[c["id"]]
        # Breach sessions recomputed from the ledger's sweeps agree with the run's own count.
        assert c["breach"] == res["breach_sessions"], c["id"]
        assert c["nav1"] == round(res["final_nav_paise"] / 100), c["id"]
    total = sum(c["breach"] for c in clients)
    assert total == sum(data["breached"])
    assert total == summary["counters"]["passive_breach_sessions"]
    assert data["total_nav"][-1] == sum(c["nav1"] for c in clients)
    assert data["trades_total"] == sum(c["trades"] for c in clients)
    for pct in data["invested_pct"]:
        assert pct is None or 0 <= pct <= 100.5


def test_script_text_cannot_close_the_data_block(package: Path, tmp_path: Path) -> None:
    """Script-closing or comment-opening text in evidence must not escape the data block."""
    import shutil

    copy = tmp_path / "copy"
    shutil.copytree(package, copy)
    initial = json.loads((copy / "initial_state.json").read_text(encoding="utf-8"))
    hostile = "<!--<script></script><script>alert(1)</script>"
    initial["clients"][0]["notes"] = hostile
    (copy / "initial_state.json").write_text(json.dumps(initial), encoding="utf-8")
    doc = render_report(copy)
    assert doc.count("</script>") == 2  # the data block's and the page script's
    block = doc.split('id="atlas-data">', 1)[1].split("</script>", 1)[0]
    assert "<" not in block
    data = _embedded(doc)
    detail = data["detail"]
    assert isinstance(detail, dict)
    first = initial["clients"][0]["client_id"]
    assert detail[first]["notes"] == hostile


def test_missing_verification_report_is_shown_as_not_run(package: Path, tmp_path: Path) -> None:
    import shutil

    copy = tmp_path / "copy"
    shutil.copytree(package, copy)
    (copy / "verification_report.json").unlink()
    data = _embedded(render_report(copy))
    verification = data["verification"]
    assert isinstance(verification, dict)
    assert verification["status"] == "NOT_RUN"
    assert verification["checks"] == []


def test_session_replay_uses_only_embedded_data(package: Path) -> None:
    doc = (package / "report.html").read_text(encoding="utf-8")
    for control in ('id="play"', 'id="scrub"', 'id="readout"', "prefers-reduced-motion"):
        assert control in doc
    data = _embedded(doc)
    # The replay counts trades per session from the embedded per-client trades: together they
    # must account for every trade in the package.
    detail = data["detail"]
    assert isinstance(detail, dict)
    sessions = data["run"]["sessions"]  # type: ignore[index]
    per_session = [0] * sessions
    for d in detail.values():
        for t in d["trades"]:
            per_session[t[0]] += 1
    assert sum(per_session) == data["trades_total"]
