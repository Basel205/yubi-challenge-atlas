"""Provenance hashing for run manifests (Sections 11.1 and 12.5)."""

import subprocess
from collections.abc import Iterable, Sequence
from pathlib import Path

from atlas.contracts.clients import ClientProfile
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.rules import RuleSetDef
from atlas.core.calendar import BusinessCalendar
from atlas.core.hashing import canonical_hash, sha256_hex


def hash_file_bytes(path: Path) -> str:
    """Compute SHA-256 hex digest of a file's raw bytes."""
    return sha256_hex(path.read_bytes())


def hash_canonical_config(config_data: object) -> str:
    """Compute deterministic canonical hash of validated configuration data."""
    return canonical_hash(config_data)


def hash_instrument_book(book: InstrumentBook) -> str:
    """Compute canonical SHA-256 hash of an InstrumentBook."""
    return canonical_hash(book)


def hash_client_set(profiles: Sequence[ClientProfile]) -> str:
    """Compute canonical SHA-256 hash of sorted ClientProfiles."""
    ordered = sorted(profiles, key=lambda p: (p.client_id, p.profile_version))
    return canonical_hash(ordered)


def hash_calendar(calendar: BusinessCalendar) -> str:
    """Compute canonical SHA-256 hash of a BusinessCalendar."""
    return canonical_hash(
        {
            "start_date": calendar.start_date,
            "end_date": calendar.end_date,
            "holidays": sorted(calendar.holidays),
        }
    )


def hash_rulesets(rulesets: Iterable[RuleSetDef]) -> dict[str, str]:
    """Return mapping str(version) -> canonical ruleset_hash."""
    ordered = sorted(rulesets, key=lambda rs: rs.version)
    return {str(rs.version): rs.ruleset_hash() for rs in ordered}


def current_git_commit(repo_root: Path | None = None) -> str:
    """Return current HEAD commit SHA, or 'unknown' if git metadata is unavailable."""
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],  # noqa: S607
            cwd=str(repo_root) if repo_root is not None else None,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return proc.stdout.strip() or "unknown"
