"""Offline HTML report generated solely from an evidence package.

``report.html`` is one self-contained file: the page template (``report_template.html``) with the
data collected by :mod:`atlas.reporting.evidence_data` embedded as JSON. It loads no network
resource; a Content-Security-Policy in the page forbids it.
"""

import json
from importlib.resources import files
from pathlib import Path

from atlas.reporting.evidence_data import collect

_PLACEHOLDER = "/*__ATLAS_DATA__*/"


def render_report(results_dir: Path | str) -> str:
    """Return the report document for one evidence package."""
    data = collect(Path(results_dir))
    template = files("atlas.reporting").joinpath("report_template.html").read_text(encoding="utf-8")
    if template.count(_PLACEHOLDER) != 1:
        raise ValueError("report template must contain the data placeholder exactly once")
    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    # Inside <script>, "</script" closes the element and "<!--" can put the tokenizer in a state
    # where it does not. The JSON escape for "<" is the same string and leaves no "<" in it.
    payload = payload.replace("<", "\\u003c")
    return template.replace(_PLACEHOLDER, payload)


def write_report(results_dir: Path | str) -> Path:
    """Write ``report.html`` into the evidence package and return its path."""
    root = Path(results_dir)
    output = root / "report.html"
    output.write_text(render_report(root), encoding="utf-8")
    return output
