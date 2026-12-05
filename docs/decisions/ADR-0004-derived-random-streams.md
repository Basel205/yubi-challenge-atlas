# ADR-0004: Derived Independent Random Streams

- **Date:** 2026-12-05
- **Status:** Accepted — approved by the candidate (Basel Ali Khan)
- **Sections:** 3.4 (D1, D2, D8), 7.3

## Context
Sharing a single global PRNG across simulation modules or parallel worker tasks breaks reproducibility whenever execution order or `--workers N` changes.

## Decision
All pseudo-random draws derive an isolated `numpy.random.Generator(PCG64(SeedSequence(int.from_bytes(sha256(canonical_bytes([master_seed, *parts])).digest()[:16], "big"))))` via `core.rng.StreamFactory.stream(*parts)`. Each stream belongs to exactly one component and key tuple (Section 7.3).

## Alternatives Considered
1. Global `random` / `np.random.seed` (rejected: fragile across task ordering and worker counts).
2. Sequential sub-seed spawning in traversal order (rejected: sensitive to skipped accounts or scheduling).

## Consequences
- **Tests:** `--workers 1` and `--workers N` produce identical `logical_ledger_hash` (`tests/determinism/`).
- **Replay:** Decision replay reproduces identical scenario matrices and proposals.
