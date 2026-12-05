"""WS-D integration checks for deterministic parallel decisions and bus permissions."""

from pathlib import Path

import pytest

from atlas.contracts.ledger_records import ProposalPayload
from atlas.contracts.messages import MessageType, Role, TargetPortfolioProposedPayload
from atlas.core.errors import UnauthorizedMessage
from atlas.crypto.keys import RunSigner
from atlas.ledger.reader import read_ledger
from atlas.messaging.bus import MessageBus
from atlas.orchestration.config import load_run_config
from atlas.orchestration.runner import run_simulation


@pytest.mark.integration
def test_message_bus_rejects_unauthorized_sender() -> None:
    """ORCHESTRATOR cannot publish a domain message (Sections 5.10 and 8.10)."""
    bus = MessageBus()
    with pytest.raises(UnauthorizedMessage):
        bus.publish(
            session=0,
            sender_role=Role.ORCHESTRATOR,
            msg_type=MessageType.TARGET_PORTFOLIO_PROPOSED,
            payload=TargetPortfolioProposedPayload(
                weights_bps={"CASH": 10_000},
                objective="test",
                solver_status="TEST",
                trigger_codes=(),
            ),
        )
    assert bus.incidents[0].kind == "UNAUTHORIZED_MESSAGE"


@pytest.mark.integration
def test_worker_count_keeps_one_basket_and_logical_hash(tmp_path: Path) -> None:
    """Workers 1 and 2 produce the same ledger and at most one selected basket/account/session."""
    one = load_run_config(overrides={"num_sessions": 1, "workers": 1})
    two = load_run_config(overrides={"num_sessions": 1, "workers": 2})
    signer_seed = bytes(range(32))
    one_result = run_simulation(
        one, output_dir=tmp_path / "one", signer=RunSigner.from_test_seed(signer_seed)
    )
    two_result = run_simulation(
        two, output_dir=tmp_path / "two", signer=RunSigner.from_test_seed(signer_seed)
    )

    assert one_result.manifest.status == "OK"
    assert two_result.manifest.status == "OK"
    assert one_result.logical_ledger_hash == two_result.logical_ledger_hash

    records = read_ledger(tmp_path / "one" / "ledger.jsonl")
    selected: set[tuple[int, str]] = set()
    for record in records:
        if record.type.value != "PROPOSAL":
            continue
        payload = record.typed_payload()
        assert isinstance(payload, ProposalPayload)
        if not payload.selected:
            continue
        key = (record.session, payload.basket.account_id)
        assert key not in selected
        selected.add(key)
