"""Deterministic identifier builders (Sections 3.6, 5.4, 8.10, and 19.1)."""

from atlas.core.canonical import canonical_bytes
from atlas.core.errors import ContractViolation
from atlas.core.hashing import sha256_hex


def _require_non_neg_int(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ContractViolation(f"{name} must be a non-negative int, got {value!r}")
    return value


def _require_pos_int(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ContractViolation(f"{name} must be a positive int, got {value!r}")
    return value


def _require_non_empty_str(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractViolation(f"{name} must be a non-empty string, got {value!r}")
    return value


def account_id(index: int, total_accounts: int = 50) -> str:
    """Format generated client account ID with width max(3, digits(total_accounts))."""
    idx = _require_pos_int(index, "index")
    total = _require_pos_int(total_accounts, "total_accounts")
    width = max(3, len(str(total)))
    return f"C{idx:0{width}d}"


def edge_account_id(index: int) -> str:
    """Format edge-case fixture account ID: EDGE01..EDGE08 (Section 3.6)."""
    idx = _require_pos_int(index, "index")
    return f"EDGE{idx:02d}"


def basket_id(session: int, acct_id: str, agent_id: str, n: int) -> str:
    """Format basket ID: B-{session:04d}-{account}-{agent}-{n:03d} (Section 3.6)."""
    sess = _require_non_neg_int(session, "session")
    acct = _require_non_empty_str(acct_id, "acct_id")
    agent = _require_non_empty_str(agent_id, "agent_id")
    seq = _require_pos_int(n, "n")
    return f"B-{sess:04d}-{acct}-{agent}-{seq:03d}"


def approval_id(session: int, acct_id: str, n: int) -> str:
    """Format gate approval ID: A-{session:04d}-{account}-{n:03d} (Section 3.6)."""
    sess = _require_non_neg_int(session, "session")
    acct = _require_non_empty_str(acct_id, "acct_id")
    seq = _require_pos_int(n, "n")
    return f"A-{sess:04d}-{acct}-{seq:03d}"


def approval_nonce(master_seed: int, app_id: str) -> str:
    """Derive deterministic 32-hex-char approval nonce (Sections 3.6 and 19.2.6)."""
    if isinstance(master_seed, bool) or not isinstance(master_seed, int):
        raise ContractViolation(f"master_seed must be an int, got {type(master_seed).__name__}")
    aid = _require_non_empty_str(app_id, "app_id")
    return sha256_hex(canonical_bytes([master_seed, aid]))[:32]


def reservation_id(session: int, instrument_id: str, side: str, acct_id: str) -> str:
    """Format liquidity reservation ID: R-{session:04d}-{instrument}-{side}-{account}."""
    sess = _require_non_neg_int(session, "session")
    inst = _require_non_empty_str(instrument_id, "instrument_id")
    sd = _require_non_empty_str(side, "side")
    acct = _require_non_empty_str(acct_id, "acct_id")
    return f"R-{sess:04d}-{inst}-{sd}-{acct}"


def snapshot_id(session: int) -> str:
    """Format market snapshot ID: M-{session:04d} (Sections 3.6 and 5.6)."""
    sess = _require_non_neg_int(session, "session")
    return f"M-{sess:04d}"


def case_id(session: int, acct_id: str, n: int) -> str:
    """Format escalation case ID: CASE-{session:04d}-{account}-{n:02d} (Section 3.6)."""
    sess = _require_non_neg_int(session, "session")
    acct = _require_non_empty_str(acct_id, "acct_id")
    seq = _require_pos_int(n, "n")
    return f"CASE-{sess:04d}-{acct}-{seq:02d}"


def event_id(event_session: int, event_type: str, n: int) -> str:
    """Format external event ID: E-{event_session:04d}-{type}-{n:03d} (Section 5.4)."""
    sess = _require_non_neg_int(event_session, "event_session")
    etype = _require_non_empty_str(event_type, "event_type")
    seq = _require_pos_int(n, "n")
    return f"E-{sess:04d}-{etype}-{seq:03d}"


def receivable_id(session: int, acct_id: str, n: int) -> str:
    """Format receivable ID: RCV-{session:04d}-{account}-{n:03d} (Section 19.1 GAP-019)."""
    sess = _require_non_neg_int(session, "session")
    acct = _require_non_empty_str(acct_id, "acct_id")
    seq = _require_pos_int(n, "n")
    return f"RCV-{sess:04d}-{acct}-{seq:03d}"


def message_id(session: int, role: str, n: int) -> str:
    """Format message ID: MSG-{session:04d}-{role}-{n:05d} (Sections 8.10 and 19.1 GAP-019)."""
    sess = _require_non_neg_int(session, "session")
    sender = _require_non_empty_str(role, "role")
    seq = _require_pos_int(n, "n")
    return f"MSG-{sess:04d}-{sender}-{seq:05d}"
