"""Client profile generation, edge fixtures, validation, and event generation."""

from atlas.clients.archetypes import (
    ARCHETYPE_BY_NAME,
    ARCHETYPES,
    BARBELL_OOS_ARCHETYPE,
    CVAR_LIMIT_BY_TIER,
    ArchetypeSpec,
)
from atlas.clients.edge_cases import build_edge_clients
from atlas.clients.event_generator import generate_client_events
from atlas.clients.generator import generate_clients
from atlas.clients.profile_validation import ProfileValidationIssue, validate_client_profile

__all__ = [
    "ARCHETYPES",
    "ARCHETYPE_BY_NAME",
    "BARBELL_OOS_ARCHETYPE",
    "CVAR_LIMIT_BY_TIER",
    "ArchetypeSpec",
    "ProfileValidationIssue",
    "build_edge_clients",
    "generate_client_events",
    "generate_clients",
    "validate_client_profile",
]
