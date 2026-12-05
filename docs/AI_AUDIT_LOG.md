# AI Assistance Audit Log

Real log of AI-assisted design and implementation issues detected during construction (Section 13.4).

---

## Design-Review Corrections (Pre-Implementation, Section 19)

| Date | Tool / Model | Task | One-line Prompt Summary | Flawed Proposal / Assumption | Detection Method | Diagnosis | Resolution / Reference |
|---|---|---|---|---|---|---|---|
| 2026-12-05 | Architecture Design Review | Cure acceptance metric | Define cure acceptance when an account holds multiple simultaneous breaches | Proposed minimizing a weighted L2 distance across violated rules | Design review (Section 13.4) | A scalar weighted sum lets a large reduction in one rule mask a worsening violation or a new breach in another rule | Replaced with component-wise non-worsening + strict improvement criterion (`ADR-0002`, Section 6.4) |
| 2026-12-05 | Architecture Design Review | Approval binding | Design gate approval token passed to executor | Proposed a hash-only unsigned approval token | Design review (Section 13.4) | Hash-only tokens lacked cryptographic authenticity, version binding, and anti-replay nonces | Replaced with capability sentinel + Ed25519 signature + version/snapshot/ruleset/nonce checks (`ADR-0003`, Section 8.3) |
| 2026-12-05 | Architecture Design Review | Clearing & gate order | Order shared liquidity clearing and compliance gating | Proposed running compliance gate before shared-liquidity clearing | Design review (Section 13.4) | Scaling quantities down after gate approval invalidates ratios, lot sizes, and minimum-ticket checks | Reordered to prefilter -> shared-liquidity clearing -> authoritative gate -> reservations (`ADR-0008`, Section 8.1) |
| 2026-12-05 | Architecture Design Review | RNG seeding | Seed stochastic simulation and parallel workers | Proposed a shared global PRNG seeded once at startup | Design review (Section 13.4) | Worker scheduling or skipping accounts shifts downstream draws and breaks `--workers 1 == --workers N` | Replaced with `StreamFactory.stream(*parts)` keyed per component/session (`ADR-0004`, Section 3.4 D1) |
| 2026-12-05 | Architecture Design Review | Financial arithmetic | Represent prices, exposure caps, and NAV | Proposed standard Python `float` arithmetic with tolerances | Design review (Section 13.4) | Binary floating-point drift causes boundary flips and cross-platform nondeterminism | Replaced with integer paise, bps, milli-years, `Decimal` (`q6`/`q8`), `BigInt`, and exact cross-multiplication (`ADR-0005`, Section 3.2) |
| 2026-12-05 | Architecture Design Review | Ledger & execution ordering | Coordinate live state updates and `ledger.jsonl` | Contradiction between mutating state first vs appending ledger first | Design review (Section 13.4) | Mutating live state prior to durable `fsync` leaves state inconsistent on crash | Standardized overlay computation -> durable append/fsync -> `projection.apply_record` (`ADR-0001`, Section 8.2) |
| 2026-12-05 | WS-0 Gap Audit | Cure under `UNKNOWN` (`GAP-003`) | Audit Section 6.4 Condition 4 vs freeze text | Section 6.4 Condition 4 allowed existing `UNKNOWN`s while two lines below claimed any `UNKNOWN` froze the account | WS-0 spec audit (`SPEC_GAPS.md`) | Global freeze deadlocked accounts with sellable unrated (`R08=UNKNOWN`) holdings or unrelated breaches | Adopted sell-only `UNKNOWN` cure allowing progress via `UNKNOWN -> PASS` or known breach reduction (`ADR-0009`, Section 19.1) |

---

## Code-Generation Issues Caught During Implementation & Verification

*(Real code-generation defects caught by tests, linters, type checks, or proofs during M0–M9 are recorded below as they occur.)*

| Date | Tool / Model | Task | One-line Prompt Summary | Flawed Output | Detection Method | Diagnosis | Fix & Commit |
|---|---|---|---|---|---|---|---|
| 2026-12-05 | Gemini (WS-0) | JSON Schema generation for `PriceDecimal` / `RateDecimal` | Generate Draft 2020-12 JSON Schemas from Pydantic v2 models | Combined `Field(ge=0)` with `WithJsonSchema({"type": "string", ...})`, emitting invalid `"ge": 0` keyword in `instrument.schema.json` | Manual schema inspection during WS-0 | Pydantic merges `Field(ge=0)` metadata onto `WithJsonSchema` dict even when JSON representation is `"type": "string"` | Replaced `Field(ge=0)`/`Field(gt=0)` on decimal types with `AfterValidator` + regex patterns `^\d+\.\d{6}$` / `^\d+\.\d{8}$` (`daf26a9`) |
