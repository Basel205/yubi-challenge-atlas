# Architecture Decision Records (ADRs)

Per `ATLAS_IMPLEMENTATION_SPEC.md` Section 0.2 and Section 13.6:

- Frozen items (`Section 5`, `Section 6`, `Section 8.2`, `Section 8.3`, `src/atlas/contracts/`, `policies/rule_schema.json`, `policies/ruleset_v1.yaml` rule semantics) may only change via an approved ADR.
- Each ADR (`ADR-NNNN-title.md`) must include:
  1. The problem / ambiguity / contradiction
  2. Alternatives considered
  3. Impact on the verifier (`src/atlas/verifier/`), independent reference (`src/atlas/compliance/reference.py`), formal model (`src/atlas/formal/`), and test suite
  4. An explicit `"approved by the candidate"` line (agents may not self-approve)

Note: `ADR-0001` through `ADR-0008` are reserved for Section 13.6 baseline ADRs once Sections 7–18 are supplied. Open ambiguities and contradictions from Sections 0–6 are tracked in [`../SPEC_GAPS.md`](../SPEC_GAPS.md).
