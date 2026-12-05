"""Canonical JSON serialization (Section 3.5, FROZEN)."""

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Final

from pydantic import BaseModel

from atlas.core.errors import ContractViolation

SAFE_INT_LIMIT: Final[int] = 1 << 53  # Strictly below 2^53

type CanonicalScalar = bool | int | str | None
type CanonicalValue = CanonicalScalar | list["CanonicalValue"] | dict[str, "CanonicalValue"]


def _normalize(obj: object) -> CanonicalValue:
    # Fast paths on exact builtin types (the bulk of every payload). They produce exactly
    # what the general isinstance chain below produces; key order is left to json.dumps
    # (sort_keys=True), which sorts identically to the explicit sort below.
    t = type(obj)
    if t is str:
        return obj  # type: ignore[return-value]
    if t is int:
        if -SAFE_INT_LIMIT < obj < SAFE_INT_LIMIT:  # type: ignore[operator]
            return obj  # type: ignore[return-value]
    elif t is dict:
        for k in obj:  # type: ignore[attr-defined]
            if type(k) is not str:
                break
        else:
            return {k: _normalize(v) for k, v in obj.items()}  # type: ignore[attr-defined]
    elif t is list or t is tuple:
        return [_normalize(item) for item in obj]  # type: ignore[attr-defined]
    return _normalize_general(obj)


def _normalize_general(obj: object) -> CanonicalValue:
    if obj is None:
        return None
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, int):
        if abs(obj) >= SAFE_INT_LIMIT:
            raise ContractViolation(
                f"Integer {obj} has absolute value >= 2^53; pre-encode as decimal string or BigInt"
            )
        return int(obj)
    if isinstance(obj, float):
        raise ContractViolation(f"Floats are forbidden in canonical encoding: {obj!r}")
    if isinstance(obj, Decimal):
        if not obj.is_finite():
            raise ContractViolation(
                f"Non-finite Decimal is forbidden in canonical encoding: {obj!r}"
            )
        return str(obj)
    if isinstance(obj, datetime):
        raise ContractViolation(
            f"datetime is forbidden in canonical encoding (use date or session): {obj!r}"
        )
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, str):
        return str(obj)
    if isinstance(obj, BaseModel):
        # JSON mode applies BigInt/Decimal string serializers and field serialization aliases.
        return _normalize(obj.model_dump(mode="json", by_alias=True))
    if isinstance(obj, (list, tuple)):
        return [_normalize(item) for item in obj]
    if isinstance(obj, dict):
        items: list[tuple[str, object]] = []
        for k, v in obj.items():
            if not isinstance(k, str):
                raise ContractViolation(
                    f"Canonical dict keys must be strings, got {type(k).__name__}: {k!r}"
                )
            items.append((str(k), v))
        items.sort(key=lambda kv: kv[0])
        return {k: _normalize(v) for k, v in items}

    raise ContractViolation(f"Unsupported type in canonical encoding: {type(obj).__name__}")


def canonical_json(obj: object) -> str:
    """Serialize an object to canonical UTF-8 JSON string (keys sorted, no whitespace)."""
    normalized = _normalize(obj)
    return json.dumps(
        normalized,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def canonical_bytes(obj: object) -> bytes:
    """Serialize an object to canonical UTF-8 JSON bytes (Section 3.5)."""
    return canonical_json(obj).encode("utf-8")
