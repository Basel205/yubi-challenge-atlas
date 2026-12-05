"""Verifier result types shared by the independent checks (Section 9.3)."""

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True, slots=True)
class VerificationCheck:
    """One named verifier outcome with the first failing ledger sequence when applicable."""

    name: str
    status: str
    detail: str
    first_failing_seq: int | None = None


@dataclass(frozen=True, slots=True)
class VerificationReport:
    """Serializable independent-verification result."""

    status: str
    checks: tuple[VerificationCheck, ...]
    records_checked: int
    counters: dict[str, int] = field(default_factory=dict)
    not_implemented: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "checks": [asdict(c) for c in self.checks],
            "records_checked": self.records_checked,
            "recomputed_counters": dict(sorted(self.counters.items())),
            "not_implemented": list(self.not_implemented),
        }

    def check(self, name_prefix: str) -> VerificationCheck:
        """Return the check whose name starts with ``name_prefix`` (for example ``"V7"``)."""
        for c in self.checks:
            if c.name.startswith(name_prefix):
                return c
        raise KeyError(name_prefix)


def fail(name: str, detail: str, seq: int | None = None) -> VerificationCheck:
    """Build a FAIL outcome."""
    return VerificationCheck(name=name, status="FAIL", detail=detail, first_failing_seq=seq)


def pass_(name: str, detail: str) -> VerificationCheck:
    """Build a PASS outcome."""
    return VerificationCheck(name=name, status="PASS", detail=detail)
