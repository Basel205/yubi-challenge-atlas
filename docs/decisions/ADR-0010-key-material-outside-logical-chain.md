# ADR-0010: Keep Ephemeral Key Material Out of the Logical Ledger Chain

- **Date:** 2026-12-05
- **Status:** Accepted — approved by the candidate on 2026-12-05; implemented 2026-12-06 (ledger `SCHEMA_VERSION` 2)
- **Sections:** 3.4 (D6), 8.2 (`RUN_HEADER`, `CHECKPOINT` payloads, FROZEN), 8.3 (FROZEN), 9.8, 12.5

## Context

Section 3.4 D6 and Section 8.3 state that the logical ledger hash excludes signatures, so that
runs with different (ephemeral, OS-entropy) signing keys produce the same `logical_ledger_hash`.
Determinism (G5), the `--workers 1 == --workers N` check and the golden hash (9.8, 12.5) all
depend on that.

Section 8.2, however, puts `key_id` and `public_key_hex` in the `RUN_HEADER` payload and `key_id`
in every `CHECKPOINT` payload. Both are ledger records, so they enter the hash chain. Measured on
2026-12-05: two CLI runs of the same configuration (50 sessions, workers 1 and 4) differed in
exactly three records (`RUN_HEADER` and both `CHECKPOINT`s), and only in these key fields. Every
other record was identical. The logical hash therefore changes on every CLI run. The existing tests
did not catch this, because they inject a fixed test key.

## Decision

1. Remove `key_id` and `public_key_hex` from the `RUN_HEADER` payload, and `key_id` from the
   `CHECKPOINT` payload.
2. The public key is carried by the evidence files only: `public_key.pem`, `run_manifest.json`
   (`key_id`), each `SignatureEnvelope` in `signatures.jsonl`, and `checkpoints.jsonl`.
3. The binding between key and run is `evidence_hash = sha256(logical_ledger_hash_bytes ||
   sha256(signatures.jsonl) || sha256(checkpoints.jsonl))` (8.3, unchanged).
4. Bump the contracts schema version and regenerate `schemas/`.

## Alternatives considered

1. **Derive the signing key from the seed.** Rejected: anyone holding the public configuration
   could forge approvals (ADR-0003).
2. **Keep the fields but hash a "logical view" that strips them.** Rejected: there would then be
   two different chain hashes, and the browser verifier (11.4) would need the stripping rule too.
3. **Fixed test key in `make run`.** Rejected: that is the same as option 1 in production.

## Consequences

- **Verifier:** V2 checks checkpoint signatures against `public_key.pem`. It no longer
  cross-checks `RUN_HEADER.public_key_hex`; it checks `run_manifest.key_id ==
  sha256(public_key_raw)[:16]` instead.
- **Reference implementation and formal model:** unaffected (no compliance semantics change).
- **Tests:** add a test that two runs with different keys give the same logical hash.
  Golden-hash and worker-count tests then hold from the CLI.
- **Residual risk:** an attacker who swaps `public_key.pem` together with every signature could
  present a different key. This is detected only against a published `evidence_hash` or
  `key_id` (13.5). The risk is the same as before, because the attacker could already rewrite
  `RUN_HEADER` and recompute the chain.

Approved by the candidate: Basel Ali Khan, 2026-12-05 (in session).
