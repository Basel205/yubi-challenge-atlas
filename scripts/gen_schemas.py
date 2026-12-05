"""Generate deterministic JSON Schemas for complete Section 5 contracts.

Defers policies/rule_schema.json and contracts/files.py schemas until their
underlying specifications are confirmed (see docs/SPEC_GAPS.md).
"""

import argparse
import json
from pathlib import Path
from typing import Final

from pydantic import BaseModel

from atlas.contracts import (
    AgentMessage,
    ApprovalPayload,
    BasketVerdict,
    ClientProfile,
    Event,
    Instrument,
    InstrumentBook,
    LedgerRecord,
    RuleResult,
    SignatureEnvelope,
    TradeBasket,
)
from atlas.domain import InstrumentQuote, MarketSnapshot

ROOT_DIR: Final[Path] = Path(__file__).resolve().parent.parent
SCHEMAS_DIR: Final[Path] = ROOT_DIR / "schemas"

SCHEMA_TARGETS: Final[tuple[tuple[str, type[BaseModel]], ...]] = (
    ("instrument.schema.json", Instrument),
    ("instrument_book.schema.json", InstrumentBook),
    ("client_profile.schema.json", ClientProfile),
    ("event.schema.json", Event),
    ("trade_basket.schema.json", TradeBasket),
    ("rule_result.schema.json", RuleResult),
    ("basket_verdict.schema.json", BasketVerdict),
    ("approval_payload.schema.json", ApprovalPayload),
    ("signature_envelope.schema.json", SignatureEnvelope),
    ("agent_message.schema.json", AgentMessage),
    ("ledger_record.schema.json", LedgerRecord),
    ("instrument_quote.schema.json", InstrumentQuote),
    ("market_snapshot.schema.json", MarketSnapshot),
)


def render_schema(model: type[BaseModel]) -> str:
    """Render a deterministic, pretty-printed JSON Schema string for a Pydantic model."""
    schema = model.model_json_schema(mode="validation")
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Generate or verify JSON Schema files under schemas/."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify committed schemas match generated output without modifying files.",
    )
    args = parser.parse_args(argv)

    SCHEMAS_DIR.mkdir(parents=True, exist_ok=True)
    drifted: list[str] = []

    for filename, model in SCHEMA_TARGETS:
        target = SCHEMAS_DIR / filename
        rendered = render_schema(model)
        if args.check:
            if not target.exists() or target.read_text(encoding="utf-8") != rendered:
                drifted.append(filename)
        else:
            target.write_text(rendered, encoding="utf-8", newline="\n")

    if drifted:
        print(f"Schema mismatch for: {', '.join(drifted)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
