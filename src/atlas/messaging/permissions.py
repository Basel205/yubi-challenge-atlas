"""Role-based message permission enforcement (Sections 5.10, 8.10)."""

from atlas.contracts.messages import AgentMessage, validate_sender_permission


def assert_authorized_message(message: AgentMessage) -> None:
    """Validate sender role and TradeBasketProposed purpose, raising UnauthorizedMessage."""
    validate_sender_permission(message)
