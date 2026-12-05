"""Persistent fairness rotation cursors per (instrument_id, side) (Section 8.4)."""

from atlas.contracts.enums import Side


class FairnessCursorMap:
    """Tracks the last allocated account_id cursor per (instrument_id, Side)."""

    def __init__(self, initial: dict[tuple[str, Side], str] | None = None) -> None:
        self._cursors: dict[tuple[str, Side], str] = dict(initial) if initial else {}

    def get(self, instrument_id: str, side: Side) -> str:
        """Return persisted cursor account_id (empty string if never allocated)."""
        return self._cursors.get((instrument_id, side), "")

    def set(self, instrument_id: str, side: Side, cursor_after: str) -> None:
        """Persist updated cursor_after account_id."""
        self._cursors[(instrument_id, side)] = cursor_after

    def snapshot(self) -> dict[str, str]:
        """Serialize deterministic string-keyed cursor map for state persistence."""
        return {
            f"{iid}|{side.value}": cur
            for (iid, side), cur in sorted(self._cursors.items(), key=lambda x: (x[0][0], x[0][1]))
        }
