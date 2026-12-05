"""Shared frozen contract base model and strict scalar types (Sections 3.2, 5.0, P1)."""

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    PlainSerializer,
    StrictBool,
    StrictInt,
    StrictStr,
    WithJsonSchema,
)

from atlas.core.canonical import SAFE_INT_LIMIT
from atlas.core.decimal_ctx import q6, q8, to_decimal
from atlas.core.errors import ContractViolation

_BIGINT_PATTERN = re.compile(r"^-?\d+$")


def _parse_bigint(value: object) -> int:
    if isinstance(value, bool):
        raise ValueError(f"bool is forbidden for BigInt: {value!r}")
    if isinstance(value, float):
        raise ValueError(f"float is forbidden for BigInt (P1): {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        if not _BIGINT_PATTERN.match(value):
            raise ValueError(f"Invalid BigInt decimal string: {value!r}")
        return int(value)
    raise ValueError(f"Unsupported BigInt input type {type(value).__name__}")


def _require_non_negative_int(value: int) -> int:
    if value < 0:
        raise ValueError(f"Integer value must be >= 0, got {value}")
    return value


def _reject_float_and_parse_decimal(value: object) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError(f"float and bool are forbidden for Decimal fields (P1): {value!r}")
    if not isinstance(value, (Decimal, int, str)):
        raise ValueError(f"Unsupported Decimal input type {type(value).__name__}")
    try:
        return to_decimal(value)
    except ContractViolation as exc:
        raise ValueError(str(exc)) from exc


def _parse_price_decimal(value: object) -> Decimal:
    dec = _reject_float_and_parse_decimal(value)
    try:
        return q6(dec)
    except ContractViolation as exc:
        raise ValueError(str(exc)) from exc


def _parse_rate_decimal(value: object) -> Decimal:
    dec = _reject_float_and_parse_decimal(value)
    try:
        return q8(dec)
    except ContractViolation as exc:
        raise ValueError(str(exc)) from exc


def _require_non_negative_decimal(value: Decimal) -> Decimal:
    if value < 0:
        raise ValueError(f"Decimal value must be >= 0, got {value}")
    return value


def _require_positive_decimal(value: Decimal) -> Decimal:
    if value <= 0:
        raise ValueError(f"Decimal value must be > 0, got {value}")
    return value


def _parse_strict_date(value: object) -> date:
    if isinstance(value, datetime):
        raise ValueError(f"datetime is forbidden where date is required: {value!r}")
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"Invalid ISO date string: {value!r}") from exc
    raise ValueError(f"Unsupported date input type {type(value).__name__}")


def _validate_non_empty_str(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Expected str, got {type(value).__name__}")
    if not value.strip():
        raise ValueError("String field must be non-empty")
    return value


def validate_no_floats_or_unsafe_types(value: object, *, path: str = "payload") -> None:
    """Recursively reject floats, datetimes, sets, and unsafe >= 2^53 ints in payloads."""
    if value is None or isinstance(value, (bool, str)):
        return
    if isinstance(value, int):
        if abs(value) >= SAFE_INT_LIMIT:
            raise ValueError(f"{path}: integer {value} has abs >= 2^53; use BigInt or string")
        return
    if isinstance(value, float):
        raise ValueError(f"{path}: floats are forbidden in contract payloads (P1)")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"{path}: non-finite Decimal forbidden")
        return
    if isinstance(value, datetime):
        raise ValueError(f"{path}: datetime is forbidden; use date or session")
    if isinstance(value, date):
        return
    if isinstance(value, (list, tuple)):
        for idx, item in enumerate(value):
            validate_no_floats_or_unsafe_types(item, path=f"{path}[{idx}]")
        return
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str):
                raise ValueError(f"{path}: dict keys must be strings, got {type(k).__name__}")
            validate_no_floats_or_unsafe_types(v, path=f"{path}.{k}")
        return
    if isinstance(value, BaseModel):
        # Validate raw Python fields before JSON-mode serialization, skipping BigInt check
        # by dumping in JSON mode when checking nested payloads.
        validate_no_floats_or_unsafe_types(
            value.model_dump(mode="json", by_alias=True),
            path=path,
        )
        return
    raise ValueError(f"{path}: unsupported payload type {type(value).__name__}")


AtlasInt = StrictInt
AtlasBool = StrictBool
AtlasStr = StrictStr
NonEmptyStr = Annotated[StrictStr, BeforeValidator(_validate_non_empty_str)]
BigInt = Annotated[
    int,
    BeforeValidator(_parse_bigint),
    PlainSerializer(str, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": r"^-?\d+$"}),
]
NonNegativeBigInt = Annotated[
    int,
    BeforeValidator(_parse_bigint),
    AfterValidator(_require_non_negative_int),
    PlainSerializer(str, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": r"^\d+$"}),
]
AtlasDate = Annotated[
    date,
    BeforeValidator(_parse_strict_date),
    WithJsonSchema({"type": "string", "format": "date"}),
]
PriceDecimal = Annotated[
    Decimal,
    BeforeValidator(_parse_price_decimal),
    PlainSerializer(str, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": r"^-?\d+\.\d{6}$"}),
]
NonNegativePriceDecimal = Annotated[
    Decimal,
    BeforeValidator(_parse_price_decimal),
    AfterValidator(_require_non_negative_decimal),
    PlainSerializer(str, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": r"^\d+\.\d{6}$"}),
]
PositivePriceDecimal = Annotated[
    Decimal,
    BeforeValidator(_parse_price_decimal),
    AfterValidator(_require_positive_decimal),
    PlainSerializer(str, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": r"^\d+\.\d{6}$"}),
]
RateDecimal = Annotated[
    Decimal,
    BeforeValidator(_parse_rate_decimal),
    PlainSerializer(str, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": r"^-?\d+\.\d{8}$"}),
]
NonNegativeRateDecimal = Annotated[
    Decimal,
    BeforeValidator(_parse_rate_decimal),
    AfterValidator(_require_non_negative_decimal),
    PlainSerializer(str, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": r"^\d+\.\d{8}$"}),
]


class Frozen(BaseModel):
    """Base class for all frozen ATLAS contract models (Section 5)."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        populate_by_name=True,
        serialize_by_alias=True,
    )
