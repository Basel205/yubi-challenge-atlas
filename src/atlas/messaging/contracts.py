"""Message construction helpers wrapping frozen AgentMessage contracts (5.10, 8.10)."""

from atlas.contracts.base import Frozen
from atlas.contracts.messages import AgentMessage, MessageType, Role


def make_agent_message(
    *,
    message_id: str,
    session: int,
    sender_role: Role,
    msg_type: MessageType,
    payload: Frozen | dict[str, object],
    account_id: str | None = None,
    account_version: int | None = None,
    causation_id: str | None = None,
    trace: tuple[str, ...] = (),
) -> AgentMessage:
    """Build and validate a typed AgentMessage contract."""
    payload_dict: dict[str, object]
    if isinstance(payload, Frozen):
        payload_dict = payload.model_dump(mode="json", by_alias=True)
    else:
        payload_dict = dict(payload)

    return AgentMessage(
        message_id=message_id,
        causation_id=causation_id,
        account_id=account_id,
        account_version=account_version,
        session=session,
        sender_role=sender_role,
        type=msg_type,
        schema_version=1,
        payload=payload_dict,
        trace=trace,
    )
