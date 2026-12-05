"""V9 differential test: the verifier's clearing recomputation agrees with production.

The 10-session verifier fixture has no clearing where demand exceeds capacity, so the pro-rata,
lot-rounding, rotation and minimum-ticket paths are exercised here against
``atlas.liquidity.pro_rata.allocate_pro_rata`` on seeded random inputs. Tests may import
production code; the verifier itself does not.
"""

import random
from decimal import Decimal
from typing import Any

import pytest

from atlas.contracts.enums import Side
from atlas.liquidity.pro_rata import DemandSpec, allocate_pro_rata
from atlas.orchestration.config import load_run_config
from atlas.verifier.evidence_checks import _check_clearing

BOOK = load_run_config(overrides={"num_sessions": 1}).book.instruments
ACCOUNTS = [f"C{i:03d}" for i in range(1, 13)]


def _case(seed: int) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], str]:
    rng = random.Random(seed)  # noqa: S311 - deterministic test inputs
    inst = BOOK[rng.choice(sorted(BOOK))]
    side = rng.choice([Side.BUY, Side.SELL])
    accts = sorted(rng.sample(ACCOUNTS, rng.randint(1, 6)))
    lot = max(1, inst.lot_size)
    demands = [
        DemandSpec(
            account_id=a,
            basket_id=f"B-{a}",
            requested=rng.choice([lot, rng.randint(1, 50) * lot, rng.randint(1, 5_000)]),
            held_quantity=rng.choice([0, 0, rng.randint(1, 5_000)]),
        )
        for a in accts
    ]
    total = sum(d.requested for d in demands)
    capacity = rng.choice([total, total + 1, max(0, total // 2), max(1, total // 7), 0])
    cursor = rng.choice(["", *accts, "C000", "C999"])
    price = Decimal(rng.randint(50_000_000, 150_000_000)) / Decimal(1_000_000)
    half_spread = rng.randint(1, 40)
    allocs, cursor_after = allocate_pro_rata(
        instrument=inst,
        side=side,
        capacity_units=capacity,
        demands=demands,
        cursor_before=cursor,
        dirty_price=price,
        half_spread_bps=half_spread,
    )
    payload = {
        "instrument_id": inst.instrument_id,
        "side": side.value,
        "session_capacity_units": capacity,
        "cursor_before": cursor,
        "cursor_after": cursor_after,
        "demands": [
            {"account_id": d.account_id, "basket_id": d.basket_id, "requested": d.requested}
            for d in demands
        ],
        "allocations": [
            {
                "account_id": d.account_id,
                "basket_id": d.basket_id,
                "allocated": allocs[d.account_id],
            }
            for d in demands
        ],
    }
    quote = {
        "status": "ACTIVE",
        "price_state": "FRESH",
        "dirty_price": str(price),
        "half_spread_bps": half_spread,
        "capacity_buy_units": capacity,
        "capacity_sell_units": capacity,
    }
    return payload, quote, inst.model_dump(mode="json"), cursor


SEEDS = range(400)


@pytest.mark.parametrize("seed", SEEDS)
def test_verifier_accepts_every_production_clearing(seed: int) -> None:
    payload, quote, inst, cursor = _case(seed)
    assert _check_clearing(payload, quote, inst, cursor) is None, payload


def test_inputs_reach_every_branch() -> None:
    over = rotated = zeroed = 0
    for seed in SEEDS:
        payload, _, _, _ = _case(seed)
        demand = sum(d["requested"] for d in payload["demands"])
        over += demand > payload["session_capacity_units"] > 0
        rotated += payload["cursor_after"] != payload["cursor_before"]
        zeroed += any(
            a["allocated"] == 0 < d["requested"]
            for a, d in zip(payload["allocations"], payload["demands"], strict=True)
        )
    assert over > 50 and rotated > 20 and zeroed > 20, (over, rotated, zeroed)


def test_verifier_rejects_a_shifted_lot() -> None:
    """Moving one lot between two accounts keeps the total but must be caught."""
    tried = 0
    for seed in range(100):
        payload, quote, inst, cursor = _case(seed)
        allocs = payload["allocations"]
        lot = max(1, int(inst["lot_size"]))
        donors = [a for a in allocs if a["allocated"] >= lot]
        if len(allocs) < 2 or not donors:
            continue
        donor = donors[0]
        taker = next(a for a in allocs if a is not donor)
        donor["allocated"] -= lot
        taker["allocated"] += lot
        assert _check_clearing(payload, quote, inst, cursor) is not None, seed
        tried += 1
    assert tried >= 30, tried
