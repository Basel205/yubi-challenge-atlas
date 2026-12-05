# ATLAS

ATLAS is a deterministic, simulated portfolio-management and compliance system.
Agents propose trades; the compliance gate decides; one executor writes the
hash-chained ledger; an independent verifier checks the generated evidence.

## Run locally

```sh
uv run atlas run-all --config configs/sample.yaml --out results
```

For the container workflow, run `make run`. Results include the ledger,
signatures, checkpoints, summary, verification report, and a self-contained
`report.html`.

## Quality and verification

```sh
make check
uv run atlas verify results
uv run atlas report results
```

The current verifier independently recomputes the ledger chain, validates
approval-to-transaction linkage, and checks summary/manifest linkage. See
`WORKSTREAM_STATUS.md` for the verified implementation state and remaining
verification scope.

## Repository map

- `src/atlas/contracts`: immutable domain and evidence contracts
- `src/atlas/compliance`: authoritative rule gate and approvals
- `src/atlas/orchestration`: session lifecycle and agents
- `src/atlas/verifier`: independent evidence checks
- `configs`, `policies`, `datasets`: reproducible inputs
- `tests`: unit, property, differential, invariant, and integration tests

ATLAS uses synthetic inputs only. It is not investment advice, a brokerage
system, or a claim of regulatory compliance.
