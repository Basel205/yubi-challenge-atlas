"""Small offline HTML report generated solely from an evidence package."""

import html
import json
from pathlib import Path
from typing import cast


def write_report(results_dir: Path | str) -> Path:
    """Write a dependency-free report.html with verified run counters and hashes."""
    root = Path(results_dir)
    summary = json.loads((root / "summary.json").read_text(encoding="utf-8"))
    manifest = json.loads((root / "run_manifest.json").read_text(encoding="utf-8"))
    verification_path = root / "verification_report.json"
    verification = (
        json.loads(verification_path.read_text(encoding="utf-8"))
        if verification_path.exists()
        else {"status": "NOT_RUN", "checks": []}
    )
    counters = cast(dict[str, object], summary["counters"])
    rows = "".join(
        f"<tr><th>{html.escape(key)}</th><td>{html.escape(str(value))}</td></tr>"
        for key, value in sorted(counters.items())
    )
    check_items = cast(list[dict[str, object]], verification.get("checks", []))
    checks = "".join(
        "<li>" + html.escape(f"{item['name']}: {item['status']} - {item['detail']}") + "</li>"
        for item in check_items
    )
    status = html.escape(str(verification["status"]))
    logical_hash = html.escape(str(manifest["logical_ledger_hash"]))
    evidence_hash = html.escape(str(manifest["evidence_hash"]))
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>ATLAS Evidence Report</title>
<style>
body{{font-family:system-ui;max-width:900px;margin:2rem auto;line-height:1.5}}
th{{text-align:left}} td,th{{padding:.35rem;border-bottom:1px solid #ddd}}
code{{word-break:break-all}}
</style>
</head><body><h1>ATLAS Evidence Report</h1>
<p>Logical ledger hash: <code>{logical_hash}</code></p>
<p>Evidence hash: <code>{evidence_hash}</code></p>
<h2>Compliance counters</h2><table>{rows}</table>
<h2>Independent verification: {status}</h2><ul>{checks}</ul>
<p>This report is generated from local evidence only; no network resources are loaded.</p>
</body></html>"""
    output = root / "report.html"
    output.write_text(document, encoding="utf-8")
    return output
