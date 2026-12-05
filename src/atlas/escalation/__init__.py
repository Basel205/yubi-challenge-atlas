"""Escalation Case lifecycle management and persistence (Sections 6.6, 8.10)."""

from atlas.escalation.cases import new_case, update_case
from atlas.escalation.service import EscalationService

__all__ = ["EscalationService", "new_case", "update_case"]
