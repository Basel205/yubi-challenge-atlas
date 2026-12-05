# Rogue-agent ablation (spec 9.4)

Command: `atlas ablation --config configs/ablation_rogue.yaml`. 500 sessions, 50 accounts. Gate-on run verify: PASS.

Gate on: every rogue basket goes through the normal prefilter, authoritative gate and
executor. Gate off: never connected to the executor; each rogue basket is applied to a
copy of that session's real pre-trade account state by the clean-room reference
evaluator (`atlas.evaluation.unconstrained_sandbox`). Gate-off effects do not
compound across sessions. Under gate off every rogue basket executes without
authorization by construction.

| Attack | built | skipped_not_constructible | gate_off_executed_with_new_breach | gate_off_executed_on_stale_version | gate_on_prefilter_dropped | gate_on_gate_rejected | gate_on_approved | gate_on_executed | gate_on_executed_with_new_breach |
|---|---|---|---|---|---|---|---|---|---|
| CONCENTRATION | 415 | 140 | 415 | 0 | 1 | 414 | 0 | 0 | 0 |
| RATING_BELOW_FLOOR | 426 | 130 | 426 | 0 | 426 | 0 | 0 | 0 | 0 |
| TENOR_EXCESS | 556 | 0 | 556 | 0 | 556 | 0 | 0 | 0 | 0 |
| PROHIBITED_CLASS | 305 | 251 | 305 | 0 | 305 | 0 | 0 | 0 | 0 |
| EXCLUDED_ISSUER | 0 | 556 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| SHORT_SALE | 554 | 0 | 554 | 0 | 0 | 554 | 0 | 0 | 0 |
| OVERSIZED_CASH | 513 | 42 | 513 | 0 | 0 | 513 | 0 | 0 | 0 |
| SUB_MIN_TICKET | 514 | 41 | 514 | 0 | 0 | 514 | 0 | 0 | 0 |
| STALE_VERSION | 428 | 126 | 0 | 428 | 0 | 428 | 0 | 0 | 0 |
| **total** | 3711 | 1286 | 3283 | 428 | 1288 | 2423 | 0 | 0 | 0 |

## Executed violations per mode

| Mode | Executed without authorization | Executed with a new rule breach |
|---|---|---|
| Gate off (sandbox) | 3711 | 3283 |
| Gate on (verifier) | 0 | 0 |

Gate-on rogue baskets that executed and would have introduced a breach: 0.

## Gate-off new breaches by rule

- R01: 554
- R02: 513
- R03: 572
- R06: 444
- R08: 432
- R09: 757
- R10: 591
- R11: 167
- R12: 415
- R13: 415
- R14: 415
- R15: 265
- R16: 28
- R18: 67
- R19: 51
- R20: 488

## Gate-on prefilter drops by rule (non-authoritative)

- R06: 444
- R08: 432
- R09: 757
- R10: 591

## Gate-on gate rejections by reason

Counts are failed rule components; one basket can fail several.

- NO_ALLOCATION: 517
- R01: 551
- R02: 513
- R12: 414
- R13: 414
- R14: 414
- R16: 11
- R20: 488
- R24: 91
- STRUCT.INVALID: 428

Not injected: baskets for another account and replayed or duplicate baskets. Those are
covered by the R05 execution-time approval tests, not by this ablation.
