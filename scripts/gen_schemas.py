"""Generate deterministic JSON Schemas for ATLAS contracts and ruleset policies."""

import argparse
import json
from pathlib import Path
from typing import Final

from pydantic import BaseModel

from atlas.contracts import (
    AgentMessage,
    ApprovalPayload,
    BasketVerdict,
    Case,
    ClientProfile,
    ClientResultFile,
    ComplianceEventRow,
    Event,
    Instrument,
    InstrumentBook,
    LedgerRecord,
    RuleResult,
    RuleSetDef,
    RunManifest,
    SignatureEnvelope,
    StateEvaluation,
    SummaryFile,
    TradeBasket,
    TradeHistoryRow,
)
from atlas.domain import AgentView, InstrumentQuote, MarketSnapshot, ValuationSnapshot

ROOT_DIR: Final[Path] = Path(__file__).resolve().parent.parent
SCHEMAS_DIR: Final[Path] = ROOT_DIR / "schemas"
POLICIES_DIR: Final[Path] = ROOT_DIR / "policies"

SCHEMA_TARGETS: Final[tuple[tuple[Path, type[BaseModel]], ...]] = (
    (SCHEMAS_DIR / "instrument.schema.json", Instrument),
    (SCHEMAS_DIR / "instrument_book.schema.json", InstrumentBook),
    (SCHEMAS_DIR / "client_profile.schema.json", ClientProfile),
    (SCHEMAS_DIR / "event.schema.json", Event),
    (SCHEMAS_DIR / "trade_basket.schema.json", TradeBasket),
    (SCHEMAS_DIR / "rule_result.schema.json", RuleResult),
    (SCHEMAS_DIR / "basket_verdict.schema.json", BasketVerdict),
    (SCHEMAS_DIR / "state_evaluation.schema.json", StateEvaluation),
    (SCHEMAS_DIR / "case.schema.json", Case),
    (SCHEMAS_DIR / "approval_payload.schema.json", ApprovalPayload),
    (SCHEMAS_DIR / "signature_envelope.schema.json", SignatureEnvelope),
    (SCHEMAS_DIR / "agent_message.schema.json", AgentMessage),
    (SCHEMAS_DIR / "ledger_record.schema.json", LedgerRecord),
    (SCHEMAS_DIR / "instrument_quote.schema.json", InstrumentQuote),
    (SCHEMAS_DIR / "market_snapshot.schema.json", MarketSnapshot),
    (SCHEMAS_DIR / "agent_view.schema.json", AgentView),
    (SCHEMAS_DIR / "valuation_snapshot.schema.json", ValuationSnapshot),
    (SCHEMAS_DIR / "rule_set_def.schema.json", RuleSetDef),
    (SCHEMAS_DIR / "run_manifest.schema.json", RunManifest),
    (SCHEMAS_DIR / "summary_file.schema.json", SummaryFile),
    (SCHEMAS_DIR / "client_result_file.schema.json", ClientResultFile),
    (SCHEMAS_DIR / "trade_history_row.schema.json", TradeHistoryRow),
    (SCHEMAS_DIR / "compliance_event_row.schema.json", ComplianceEventRow),
    (POLICIES_DIR / "rule_schema.json", RuleSetDef),
)


def render_schema(model: type[BaseModel]) -> str:
    """Render a deterministic, pretty-printed JSON Schema string for a Pydantic model."""
    schema = model.model_json_schema(mode="validation")
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Generate or verify JSON Schema files under schemas/ and policies/rule_schema.json."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify committed schemas match generated output without modifying files.",
    )
    args = parser.parse_args(argv)

    SCHEMAS_DIR.mkdir(parents=True, exist_ok=True)
    POLICIES_DIR.mkdir(parents=True, exist_ok=True)
    drifted: list[str] = []

    for target, model in SCHEMA_TARGETS:
        rendered = render_schema(model)
        if args.check:
            if not target.exists() or target.read_text(encoding="utf-8") != rendered:
                drifted.append(str(target.relative_to(ROOT_DIR)))
        else:
            target.write_text(rendered, encoding="utf-8", newline="\n")

    if drifted:
        print(f"Schema mismatch for: {', '.join(drifted)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
