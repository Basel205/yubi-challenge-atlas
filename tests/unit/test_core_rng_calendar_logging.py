"""Unit tests for core.rng, core.calendar, and core.logging_conf."""

import hashlib
import json
import logging
from datetime import date

import numpy as np
import pytest

from atlas.core import (
    BusinessCalendar,
    ContractViolation,
    JsonLineFormatter,
    StreamFactory,
    canonical_bytes,
    configure_logging,
)


@pytest.mark.unit
def test_stream_factory_matches_frozen_rule_d1() -> None:
    factory = StreamFactory(master_seed=42)
    rng_a = factory.stream("market", 7)
    rng_b = factory.stream("market", 7)
    rng_other = factory.stream("market", 8)

    draws_a = rng_a.normal(size=5)
    draws_b = rng_b.normal(size=5)
    draws_other = rng_other.normal(size=5)

    assert np.array_equal(draws_a, draws_b)
    assert not np.array_equal(draws_a, draws_other)

    # Verify exact derivation formula from Section 3.4 Rule D1
    digest = hashlib.sha256(canonical_bytes((42, "market", 7))).digest()
    expected = np.random.Generator(
        np.random.PCG64(np.random.SeedSequence(int.from_bytes(digest[:16], "big")))
    )
    assert np.array_equal(draws_a, expected.normal(size=5))

    with pytest.raises(ContractViolation):
        StreamFactory(master_seed=True)
    with pytest.raises(ContractViolation):
        factory.stream()
    with pytest.raises(ContractViolation):
        factory.stream("bad", 1.5)  # type: ignore[arg-type]


@pytest.mark.unit
def test_business_calendar_session_mapping_and_holidays(
    sample_calendar: BusinessCalendar,
) -> None:
    # 2025-04-01 is Tuesday; 2025-04-14 is configured holiday
    assert sample_calendar.is_session(date(2025, 4, 1))
    assert not sample_calendar.is_session(date(2025, 4, 5))  # Saturday
    assert not sample_calendar.is_session(date(2025, 4, 6))  # Sunday
    assert not sample_calendar.is_session(date(2025, 4, 14))  # Holiday

    assert sample_calendar.start_date == date(2025, 4, 1)
    assert sample_calendar.end_date == date(2025, 4, 30)
    assert date(2025, 4, 14) in sample_calendar.holidays
    assert len(sample_calendar.dates) == sample_calendar.num_sessions
    assert sample_calendar.session_for_date(date(2025, 4, 1)) == 0
    assert sample_calendar.date_for_session(0) == date(2025, 4, 1)
    assert sample_calendar.add_sessions(0, 3) == 3
    assert sample_calendar.shift_date(date(2025, 4, 11), 1) == date(2025, 4, 15)

    with pytest.raises(ContractViolation):
        sample_calendar.session_for_date(date(2025, 4, 14))
    with pytest.raises(ContractViolation):
        sample_calendar.date_for_session(sample_calendar.num_sessions)
    with pytest.raises(ContractViolation):
        sample_calendar.add_sessions(0, -1)
    with pytest.raises(ContractViolation):
        BusinessCalendar(date(2025, 5, 1), date(2025, 4, 1))
    with pytest.raises(ContractViolation):
        BusinessCalendar(date(2025, 4, 5), date(2025, 4, 6))


@pytest.mark.unit
def test_json_line_logging_formatting_and_idempotence(capsys: pytest.CaptureFixture[str]) -> None:
    logger = configure_logging(logging.INFO)
    logger_again = configure_logging(logging.INFO)
    assert logger is logger_again
    assert len(logger.handlers) == 1

    logger.info("hello", extra={"account_id": "C001"})
    captured = capsys.readouterr()
    assert captured.out == ""
    emitted = json.loads(captured.err.strip().splitlines()[-1])
    assert emitted["level"] == "INFO"
    assert emitted["message"] == "hello"
    assert emitted["account_id"] == "C001"

    formatter = JsonLineFormatter()
    record = logging.LogRecord(
        name="atlas.test",
        level=logging.WARNING,
        pathname=__file__,
        lineno=10,
        msg="sample %s",
        args=("alert",),
        exc_info=None,
    )
    record.account_id = "C001"
    line = formatter.format(record)
    parsed = json.loads(line)
    assert parsed["level"] == "WARNING"
    assert parsed["message"] == "sample alert"
    assert parsed["account_id"] == "C001"
