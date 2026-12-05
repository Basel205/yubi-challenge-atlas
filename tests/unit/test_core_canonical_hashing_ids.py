"""Unit tests for canonical JSON encoding, SHA-256 chaining, and deterministic IDs."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from atlas.contracts import Side, TradeLeg
from atlas.core import (
    PREFIX_APPROVAL,
    PREFIX_LEDGER,
    SAFE_INT_LIMIT,
    ContractViolation,
    account_id,
    approval_id,
    approval_nonce,
    basket_id,
    canonical_bytes,
    canonical_json,
    case_id,
    chain_hash,
    domain_hash,
    edge_account_id,
    event_id,
    genesis_hash,
    message_id,
    receivable_id,
    reservation_id,
    sha256_hex,
    snapshot_id,
)


@pytest.mark.unit
def test_canonical_json_encoding_and_2_pow_53_bounds() -> None:
    payload = {
        "b": Decimal("101.250000"),
        "a": date(2025, 4, 1),
        "c": True,
        "d": None,
        "e": SAFE_INT_LIMIT - 1,
        "f": -(SAFE_INT_LIMIT - 1),
        "currency": "₹",
    }
    encoded = canonical_json(payload)
    assert encoded == (
        '{"a":"2025-04-01","b":"101.250000","c":true,"currency":"₹",'
        '"d":null,"e":9007199254740991,"f":-9007199254740991}'
    )

    leg = TradeLeg(
        instrument_id="GSEC_2030",
        side=Side.BUY,
        quantity=10,
        limit_price=Decimal("100.5"),
    )
    assert canonical_json(leg) == (
        '{"instrument_id":"GSEC_2030","limit_price":"100.500000","quantity":10,"side":"BUY"}'
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    "bad_obj",
    [
        1.25,
        float("nan"),
        float("inf"),
        Decimal("NaN"),
        datetime(2025, 4, 1, 12, 0),
        {1, 2},
        {1: "non_string_key"},
        SAFE_INT_LIMIT,
        -SAFE_INT_LIMIT,
    ],
)
def test_canonical_bytes_rejects_forbidden_values(bad_obj: object) -> None:
    with pytest.raises(ContractViolation):
        canonical_bytes(bad_obj)


@pytest.mark.unit
def test_ledger_genesis_and_chain_hash_determinism() -> None:
    header = {"master_seed": 42, "schema_version": 1}
    h0 = genesis_hash(header)
    assert h0 == sha256_hex(PREFIX_LEDGER + b"GENESIS" + canonical_bytes(header))

    rec1 = {"seq": 1, "session": 0, "type": "SESSION_OPEN", "payload": {"snapshot_id": "M-0000"}}
    h1 = chain_hash(h0, rec1)
    assert h1 == sha256_hex(PREFIX_LEDGER + bytes.fromhex(h0) + canonical_bytes(rec1))
    assert h1 != h0
    assert domain_hash(PREFIX_APPROVAL, rec1) == sha256_hex(PREFIX_APPROVAL + canonical_bytes(rec1))

    with pytest.raises(ContractViolation):
        chain_hash("short_hex", rec1)
    with pytest.raises(ContractViolation):
        chain_hash("z" * 64, rec1)


@pytest.mark.unit
def test_deterministic_id_builders() -> None:
    assert account_id(1) == "C001"
    assert account_id(50) == "C050"
    assert account_id(1, total_accounts=5000) == "C0001"
    assert account_id(5000, total_accounts=5000) == "C5000"
    assert edge_account_id(8) == "EDGE08"
    assert basket_id(5, "C001", "REBAL", 2) == "B-0005-C001-REBAL-002"
    aid = approval_id(5, "C001", 1)
    assert aid == "A-0005-C001-001"
    nonce1 = approval_nonce(42, aid)
    nonce2 = approval_nonce(42, aid)
    assert len(nonce1) == 32
    assert nonce1 == nonce2
    assert nonce1 != approval_nonce(43, aid)
    assert reservation_id(5, "GSEC_2030", "BUY", "C001") == "R-0005-GSEC_2030-BUY-C001"
    assert snapshot_id(12) == "M-0012"
    assert case_id(12, "C001", 1) == "CASE-0012-C001-01"
    assert event_id(3, "RATING_CHANGED", 4) == "E-0003-RATING_CHANGED-004"
    assert receivable_id(3, "C001", 2) == "RCV-0003-C001-002"
    assert message_id(3, "GATE", 7) == "MSG-0003-GATE-00007"

    with pytest.raises(ContractViolation):
        account_id(0)
    with pytest.raises(ContractViolation):
        basket_id(-1, "C001", "REBAL", 1)
    with pytest.raises(ContractViolation):
        approval_id(0, "", 1)
