"""In-process deterministic message bus, permissions, and typed contracts (5.10, 8.10)."""

from atlas.messaging.bus import MessageBus
from atlas.messaging.contracts import make_agent_message
from atlas.messaging.permissions import assert_authorized_message

__all__ = [
    "MessageBus",
    "assert_authorized_message",
    "make_agent_message",
]
