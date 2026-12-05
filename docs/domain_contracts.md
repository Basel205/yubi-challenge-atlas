> Extracted from docs/ATLAS_IMPLEMENTATION_SPEC.md (Version 1.1; see Section 19 & ADR-0009 for v1.1 amendments).

## 5. Domain contracts (FROZEN)

All models in `src/atlas/contracts/` are immutable pydantic v2 models (`model_config = ConfigDict(frozen=True, extra="forbid")`). Field names below are exact. `Frozen` means that base class. `Decimal` values serialize as strings.

### 5.0 `BigInt`

`BigInt` is a Python `int` in memory and a **decimal string** in every JSON or canonical serialization, regardless of magnitude (so products such as `10_000 * exposure` never trip the 2^53 limit and the in-browser verifier stays exact). Fields typed `BigInt` in this document: `RuleResult.measure`, `RuleResult.limit`, `RuleResult.violation`, `AccountState.grandfather_baseline` values, and the `BigInt` fields in the ledger payloads (8.2). All other integers in contracts must stay below 2^53.

### 5.1 Enumerations

```python
class AssetClass(StrEnum):
    GSEC
    TBILL
    CORP_BOND
    NCD
    FD
    DEBT_FUND
    LIQUID_FUND
    EQUITY
    GOLD


class Side(StrEnum):
    BUY
    SELL


class Purpose(StrEnum):
    REBALANCE
    DEPLOY_CASH
    RAISE_CASH
    CURE
    EXIT


class InstrumentStatus(StrEnum):
    ACTIVE
    SUSPENDED
    GATED
    DEFAULTED
    MATURED  # GATED = fund gate: no trades on either side


class PriceState(StrEnum):
    FRESH
    STALE
    MISSING
    INVALID


class RuleStatus(StrEnum):
    PASS
    BREACH
    UNKNOWN


class ComplianceState(StrEnum):
    COMPLIANT
    AT_RISK
    BREACH_DETECTED
    CURING
    INFEASIBLE
    ESCALATED


class BreachOrigin(StrEnum):
    TRADE_INDUCED
    MARKET_INDUCED
    PROFILE_INDUCED
    FLOW_INDUCED
    RULE_INDUCED
    OPERATIONAL


class OnChange(StrEnum):
    GRANDFATHER
    CURE
    EXIT


class PriceBasis(StrEnum):
    PER_100_FACE
    PER_UNIT_PAISE
```

`PriceBasis` is derived from class: `GSEC, TBILL, CORP_BOND, NCD, FD` use `PER_100_FACE`; `DEBT_FUND, LIQUID_FUND, EQUITY, GOLD` use `PER_UNIT_PAISE` (their `face_value_paise` is `0`).

### 5.2 Instrument

```python
class Instrument(Frozen):
    instrument_id: str
    name: str
    asset_class: AssetClass
    issuer_id: str
    sector: str
    rating_applicable: bool  # False for EQUITY, GOLD
    initial_rating_ord: int | None  # None means unrated
    risk_level: int  # 1..6
    liquidity_tier: int  # 1 (same-day) .. 4 (illiquid)
    is_growth: bool  # EQUITY, GOLD
    issuer_exempt: bool  # exempt from R12/R13 (default True for GSEC, TBILL)
    instrument_exempt: bool  # exempt from R14 and R15 (default True for GSEC, TBILL)
    face_value_paise: int  # 0 for PER_UNIT_PAISE instruments
    lot_size: int  # units
    min_ticket_paise: int
    issue_date: date | None
    maturity_date: date | None  # None for funds, equity, gold
    coupon_rate: Decimal | None  # annual, 8 dp
    coupon_frequency: int  # 0 (zero or discount), 1, 2, 4, 12
    day_count: Literal["30/360", "ACT/365F"] | None
    fd_rate: (
        Decimal | None
    )  # FD receipt model: value per 100 face = 100 * (1 + fd_rate * days_since_issue / 365)
    fd_premature_penalty_bps: int | None  # haircut on proceeds when an FD is sold
    fund_model: (
        FundModel | None
    )  # modeled_duration_milli, modeled_spread_duration_milli, credit_quality_ord
```

An `InstrumentBook` is a mapping `instrument_id -> Instrument`, loaded and validated once; iteration order is sorted by id.

Valuation by class: bonds and T-bills from yield (section 7.4); FD by the accreted-value formula above (a deterministic receipt model, not a retail FD simulation); funds, equity and gold from simulated NAV or price per unit.

### 5.3 Client profile

```python
class ScheduledWithdrawal(Frozen):
    session: int
    amount_paise: int
    available_session: int  # known to the system from available_session (<= session)


class ClientProfile(Frozen):
    client_id: str
    profile_version: int
    archetype: str
    effective_from_session: int
    valid_until_session: int | None
    risk_tier: int  # 1..6 (internal riskometer-style scale)
    horizon_months: int
    initial_cash_paise: int
    initial_holdings: tuple[tuple[str, int], ...]  # (instrument_id, quantity) legacy positions
    permitted_asset_classes: tuple[AssetClass, ...]
    excluded_issuers: tuple[str, ...]
    excluded_sectors: tuple[str, ...]
    min_rating_ord: int | None  # stricter = smaller number. None = no client floor
    max_tenor_months: int | None
    max_issuer_bps: int | None
    max_sector_bps: int | None
    max_instrument_bps: int | None
    max_growth_bps: int | None
    max_lowrated_bps: int | None
    max_illiquid_bps: int | None
    min_liquid_bps: int | None
    max_duration_milli: int | None
    liquidity_coverage_sessions: int  # horizon N for R17
    scheduled_withdrawals: tuple[ScheduledWithdrawal, ...]
    monthly_income_target_paise: int  # objective (soft); converted to scheduled withdrawals by the generator when the client takes income
    cvar_limit_bps: int | None  # soft (R21)
    cost_budget_bps_per_year: int | None  # soft (R22)
    cure_window_sessions: int
    exit_deadline_sessions: int
    notes: str  # free text for the optional LLM parser; never trusted
```

`None` for a limit means "no client-specific limit"; the effective limit is then the global limit from the ruleset (or the rule is not applicable if both are `None`).

### 5.4 Events

```python
class EventType(StrEnum):
    CLIENT_DEPOSIT
    CLIENT_WITHDRAWAL
    PROFILE_UPDATED
    RULESET_ANNOUNCED
    RULESET_EFFECTIVE
    RATING_CHANGED
    INSTRUMENT_SUSPENDED
    INSTRUMENT_RESUMED
    INSTRUMENT_GATED
    INSTRUMENT_UNGATED
    DEFAULT_DECLARED
    RECOVERY_PAID
    SETTLEMENT_DELAYED
    PRICE_MISSING
    PRICE_INVALID


class Event(Frozen):
    event_id: str  # "E-{event_session:04d}-{type}-{n:03d}", deterministic
    type: EventType
    event_session: int  # when it happened (applied at step 1 of this session)
    available_session: int  # when the system may know it; <= event_session for known events, == event_session for surprises, < event_session for announcements
    account_id: str | None  # None for market-wide events
    instrument_id: str | None
    payload: dict[str, int | str]  # typed per event type in contracts/events.py
```

Payload highlights: `CLIENT_DEPOSIT/WITHDRAWAL {amount_paise}`, `PROFILE_UPDATED {profile_version}` (the new profile is carried in the input data keyed by version), `RULESET_ANNOUNCED {version, effective_session}`, `RATING_CHANGED {new_rating_ord}`, `SETTLEMENT_DELAYED {receivable_filter, extra_sessions}`.

### 5.5 Account state (runtime, `domain/account.py`)

```python
@dataclass(slots=True)
class Position:
    instrument_id: str
    quantity: int
    carrying_value_paise: int
    acquired_session: int


@dataclass(slots=True)
class Receivable:
    receivable_id: str
    kind: str
    amount_paise: int
    due_session: int
    instrument_id: str | None


@dataclass(slots=True)
class AccountState:
    account_id: str
    version: int  # +1 on every state-changing record (below)
    profile: ClientProfile  # active profile
    cash_paise: int
    positions: dict[str, Position]  # sorted by instrument_id when hashed
    receivables: list[Receivable]  # sorted by (due_session, receivable_id) when hashed
    journal: dict[str, int]  # account name -> signed balance in paise (section 8.8)
    compliance_state: ComplianceState
    breach_origin: BreachOrigin | None
    breach_since_session: int | None
    grandfather_baseline: dict[str, int]  # key "R12|ISSUER_X" -> baseline violation (6.7)
    last_cure_attempt_session: int | None
    infeasible_streak: int
    cum_cost_paise: int  # for R22
```

`version` increments on: executed basket (`TXN`), deposit, withdrawal, profile change, coupon, maturity, recovery, settlement posting, ruleset activation affecting baselines. It does **not** increment on mark-to-market or compliance state classification.

`state_hash = sha256(PREFIX_STATE || canonical_bytes(state_for_hash))` where `state_for_hash` contains every field above in canonical form (profile referenced by `(client_id, profile_version)`).

### 5.6 Market snapshot and agent view (`domain/market.py`)

```python
class InstrumentQuote(Frozen):
    instrument_id: str
    status: InstrumentStatus
    price_state: PriceState
    price_as_of_session: int
    dirty_price: Decimal | None  # per 100 face (PER_100_FACE) or per unit in paise (PER_UNIT_PAISE)
    clean_price: Decimal | None
    accrued_per_100: Decimal | None
    yield_: Decimal | None
    mod_duration_milli: int
    rating_ord: int | None
    rating_available_session: int
    half_spread_bps: int
    capacity_buy_units: int
    capacity_sell_units: int


class MarketSnapshot(Frozen):
    snapshot_id: str  # "M-{session:04d}"
    session: int
    date: date
    quotes: tuple[InstrumentQuote, ...]  # sorted by instrument_id
    snapshot_hash: str  # sha256 of canonical public part
```

The **hidden** part (true regime label, scheduled-but-unannounced shocks) is written to `market_hidden.jsonl` for analysis only. It is never part of `snapshot_hash`, never given to agents, and a test asserts `AgentView` contains no field derived from it.

`AgentView(snapshot, session)` filters every quote and event by `available_session <= session` and exposes pending announced rule changes.

### 5.7 Trades

```python
class TradeLeg(Frozen):
    instrument_id: str
    side: Side
    quantity: int  # > 0
    limit_price: Decimal  # BUY: maximum execution price; SELL: minimum


class TradeBasket(Frozen):
    basket_id: str
    account_id: str
    agent_id: str
    purpose: Purpose
    legs: tuple[TradeLeg, ...]  # 1..20 legs
    based_on_account_version: int
    based_on_snapshot_id: str
    idempotency_key: str  # == basket_id
    trigger_codes: tuple[str, ...]  # structured reasons, for example ("DRIFT", "DOWNGRADE")
```

A basket is the unit of approval and execution: all legs execute atomically or none do. Structural rules: legs unique per `(instrument_id, side)`, no instrument on both sides, quantities positive integers.

### 5.8 Rule results and verdicts

```python
class RuleResult(Frozen):
    rule_id: str
    rule_version: int
    key: str  # component key: issuer id, sector, instrument id, or ""
    status: RuleStatus
    applicable: bool  # False when the threshold is None; status is then PASS
    measure: int | None  # exact integer in `unit`
    limit: int | None
    violation: int  # >= 0, same unit family as measure; 0 for PASS and UNKNOWN
    unit: str  # "paise", "paise_bps", "paise_milli_years", "count"
    reason_code: str  # "{rule_id}.{CODE}", for example "R12.ISSUER_EXCEEDED"


class BasketVerdict(Frozen):
    basket_id: str
    decision: Literal["APPROVE", "REJECT"]
    cure_mode: bool
    before: tuple[RuleResult, ...]  # sorted by (rule_id, key)
    after: tuple[RuleResult, ...]  # sorted by (rule_id, key)
    failed: tuple[str, ...]  # failing "rule_id|key" components
    evidence_hash: (
        str  # sha256(canonical(before, after, ruleset_hash, account_version, snapshot_id))
    )
```

### 5.9 Approval payload (signed)

```python
class ApprovalPayload(Frozen):
    approval_id: str
    basket_id: str
    account_id: str
    account_version: int
    ruleset_id: str
    ruleset_version: int
    ruleset_hash: str
    market_snapshot_id: str
    legs: tuple[
        ApprovedLeg, ...
    ]  # instrument_id, side, quantity, limit_price (exactly as evaluated)
    reservation_ids: tuple[str, ...]
    nonce: str
    issued_session: int
    expires_session: int  # == issued_session by default
    evidence_hash: str  # links to the verdict


class SignatureEnvelope(Frozen):
    approval_id: str
    payload_hash: str  # sha256(PREFIX_APPROVAL || canonical_bytes(payload))
    signature_b64: str  # Ed25519 over the same bytes
    key_id: str
```

`ApprovedBasket` (runtime) wraps `ApprovalPayload` and the envelope. Only `compliance/approvals.py` can construct it (8.3). The signature file is separate from the ledger (D6).

### 5.10 Messages and permissions

```python
class AgentMessage(Frozen):
    message_id: str
    causation_id: str | None
    account_id: str | None
    account_version: int | None
    session: int
    sender_role: Role  # PROFILING, ALLOCATION, RISK, REBALANCING, CURE_PLANNER, GATE, EXECUTOR, ESCALATION, ORCHESTRATOR
    type: MessageType
    schema_version: int
    payload: dict
    trace: tuple[str, ...]  # decision rationale codes
```

| Message type | Allowed senders |
|---|---|
| `ConstraintSetPublished` | PROFILING |
| `TargetPortfolioProposed` | ALLOCATION |
| `RiskAssessmentPublished` | RISK |
| `TradeBasketProposed` | REBALANCING (purposes REBALANCE, DEPLOY_CASH, RAISE_CASH), CURE_PLANNER (purposes CURE, EXIT) |
| `HeadroomResponse` | GATE (advisory only) |
| `ApprovalDecisionMade` | GATE |
| `ExecutionReported` | EXECUTOR |
| `CaseOpened`, `CaseUpdated` | ESCALATION |

Any other sender/type pair raises `UnauthorizedMessage`, writes an `INCIDENT` ledger record and is dropped.

### 5.11 Ledger records

Every record has the envelope `{seq, session, type, payload, prev_hash, hash}`. `type` values and payloads:

| Type | Payload (summary) |
|---|---|
| `RUN_HEADER` | schema versions, master seed, config hash, ruleset hashes, instrument book hash, client set hash, calendar hash, fsync policy (no key material, ADR-0010) |
| `SESSION_OPEN` | session, date, snapshot id and hash |
| `EVENT_APPLIED` | the applied `Event`, resulting account version |
| `RULESET_ACTIVATED` | ruleset id, version, hash, effective session, per-account baseline changes |
| `VALUATION` | per account: NAV, holdings value, cash, receivables, `valuation_uncertain`, MARK posting |
| `SWEEP` | per account: compliance state, origin, failing components, UNKNOWN components |
| `STATE_TRANSITION` | account, from, to, origin, reason |
| `PROPOSAL` | the basket as submitted, agent trace |
| `PREFILTER_DROP` | basket id, failing prefilter components |
| `LIQUIDITY_CLEARED` | instrument, side, capacity, demands, allocations, `cursor_before`, `cursor_after` |
| `VERDICT` | `BasketVerdict` |
| `APPROVAL` | `ApprovalPayload`, `payload_hash` |
| `TXN` | approval id, executed legs with execution price, value, fee, postings, `state_hash_after`, version after |
| `EXEC_REJECTED` | approval id, failed validation check |
| `CASE_OPENED`, `CASE_UPDATED` | case file |
| `SETTLEMENT`, `COUPON`, `MATURITY`, `RECOVERY` | postings and receivable ids |
| `SESSION_CLOSE` | per-account `state_hash`, trial balance totals, record count |
| `CHECKPOINT` | seq, hash (key id and signature in the checkpoint file, ADR-0010) |
| `INCIDENT` | kind, details |
| `RECOVERY` | torn-tail truncation details |

### 5.12 Evidence package (files written to `results/`)

`run_manifest.json`, `initial_state.json` (clients, instruments, legacy holdings), `rules.json` (all ruleset versions with hashes), `config.json` (effective run config), `market_snapshots.jsonl` (public quotes per session), `market_hidden.jsonl`, `external_events.jsonl`, `ledger.jsonl`, `signatures.jsonl`, `checkpoints.jsonl`, `public_key.pem`, `summary.json`, `client_results.json`, `trade_history.jsonl`, `compliance_events.jsonl`, `cases.jsonl`, `benchmark_results.csv` (when run), `report.html`. `atlas verify` needs only: manifest, initial state, rules, config, snapshots, external events, ledger, signatures, checkpoints, public key.

---
