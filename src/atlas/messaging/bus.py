"""Synchronous deterministic in-process message bus (Sections 5.10, 8.10)."""

from atlas.contracts.base import Frozen
from atlas.contracts.ledger_records import IncidentPayload
from atlas.contracts.messages import AgentMessage, MessageType, Role
from atlas.core.errors import UnauthorizedMessage
from atlas.core.ids import message_id
from atlas.messaging.contracts import make_agent_message
from atlas.messaging.permissions import assert_authorized_message


class MessageBus:
    """Deterministic in-process synchronous bus recording traces and permission incidents."""

    def __init__(self) -> None:
        self._counters: dict[tuple[int, str], int] = {}
        self._messages: list[AgentMessage] = []
        self._incidents: list[IncidentPayload] = []

    def next_message_id(self, session: int, role: Role) -> str:
        """Assign deterministic MSG-{session:04d}-{role}-{n:05d} in publication order."""
        key = (session, str(role))
        seq = self._counters.get(key, 0) + 1
        self._counters[key] = seq
        return message_id(session, str(role), seq)

    def publish(
        self,
        *,
        session: int,
        sender_role: Role,
        msg_type: MessageType,
        payload: Frozen | dict[str, object],
        account_id: str | None = None,
        account_version: int | None = None,
        causation_id: str | None = None,
        trace: tuple[str, ...] = (),
    ) -> AgentMessage:
        """Validate sender permissions, record message, or record INCIDENT and raise."""
        mid = self.next_message_id(session, sender_role)
        msg = make_agent_message(
            message_id=mid,
            session=session,
            sender_role=sender_role,
            msg_type=msg_type,
            payload=payload,
            account_id=account_id,
            account_version=account_version,
            causation_id=causation_id,
            trace=trace,
        )
        try:
            assert_authorized_message(msg)
        except UnauthorizedMessage as exc:
            self._incidents.append(
                IncidentPayload(
                    kind="UNAUTHORIZED_MESSAGE",
                    account_id=account_id,
                    details=str(exc),
                )
            )
            raise
        self._messages.append(msg)
        return msg

    @property
    def messages(self) -> tuple[AgentMessage, ...]:
        """All authorized messages published on this bus in deterministic order."""
        return tuple(self._messages)

    @property
    def incidents(self) -> tuple[IncidentPayload, ...]:
        """All security/permission incidents captured during publication."""
        return tuple(self._incidents)

    def pop_incidents(self) -> list[IncidentPayload]:
        """Drain accumulated incidents for ledger commit."""
        out = list(self._incidents)
        self._incidents.clear()
        return out
