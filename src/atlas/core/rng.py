"""Deterministic keyed PRNG stream factory (Section 3.4 Rule D1, FROZEN)."""

from dataclasses import dataclass

import numpy as np

from atlas.core.canonical import SAFE_INT_LIMIT, canonical_bytes
from atlas.core.errors import ContractViolation
from atlas.core.hashing import sha256_bytes


@dataclass(frozen=True, slots=True)
class StreamFactory:
    """Derives independent PCG64 numpy random streams from a single master seed.

    Implements Section 3.4 Rule D1:
    stream(*parts) -> Generator(PCG64(SeedSequence(int.from_bytes(
        sha256(canonical(master_seed, *parts)).digest()[:16], "big"
    ))))
    """

    master_seed: int

    def __post_init__(self) -> None:
        if isinstance(self.master_seed, bool) or not isinstance(self.master_seed, int):
            raise ContractViolation(
                f"master_seed must be an int, got {type(self.master_seed).__name__}"
            )
        if abs(self.master_seed) >= SAFE_INT_LIMIT:
            raise ContractViolation(
                f"master_seed {self.master_seed} must have absolute value < 2^53"
            )

    def stream(self, *parts: str | int) -> np.random.Generator:
        """Create an isolated PCG64 Generator for the given deterministic key parts."""
        if not parts:
            raise ContractViolation("StreamFactory.stream requires at least one key part")
        for part in parts:
            if isinstance(part, bool) or not isinstance(part, (str, int)):
                raise ContractViolation(
                    f"Stream key parts must be str or int, got {type(part).__name__}"
                )
        digest = sha256_bytes(canonical_bytes((self.master_seed, *parts)))
        entropy = int.from_bytes(digest[:16], "big")
        return np.random.Generator(np.random.PCG64(np.random.SeedSequence(entropy)))
