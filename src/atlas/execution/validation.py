"""Strict 10-step R05 approval validation in frozen execution order (Section 8.3)."""

from collections.abc import Mapping
from decimal import Decimal

from atlas.compliance.approvals import ApprovedBasket
from atlas.contracts.enums import Side
from atlas.contracts.trades import TradeBasket
from atlas.crypto.keys import RunVerifier
from atlas.crypto.signing import approval_payload_hash, verify_approval
from atlas.domain.account import AccountState
from atlas.domain.market import MarketSnapshot
from atlas.execution.idempotency import IdempotencyRegistry
from atlas.liquidity.reservations import ReservationStore


def validate_approval_r05(
    *,
    approved: object,
    allocated_basket: TradeBasket,
    account: AccountState,
    active_ruleset_hash: str,
    snapshot: MarketSnapshot,
    session: int,
    verifier: RunVerifier,
    idempotency: IdempotencyRegistry,
    reservations: ReservationStore,
    exec_prices_by_instrument: Mapping[str, Decimal],
) -> str | None:
    """Execute Section 8.3 R05 checks (1)..(10) in exact order.

    Returns exact failed_check code string on first failure, or None if all 10 checks pass.
    """
    if not isinstance(approved, ApprovedBasket):
        return "R05.SIGNATURE_INVALID"

    payload = approved.payload
    envelope = approved.envelope

    # (2) payload_hash matches canonical ApprovalPayload (check alongside (1) signature)
    if envelope.payload_hash != approval_payload_hash(payload):
        return "R05.PAYLOAD_HASH_MISMATCH"

    # (1) Ed25519 signature verifies over PREFIX_APPROVAL || canonical_bytes(payload)
    if not verify_approval(verifier, payload, envelope):
        return "R05.SIGNATURE_INVALID"

    # (3) Payload legs match allocated basket legs and account/basket ids
    if (
        payload.account_id != allocated_basket.account_id
        or payload.basket_id != allocated_basket.basket_id
    ):
        return "R05.LEGS_MISMATCH"
    if len(payload.legs) != len(allocated_basket.legs):
        return "R05.LEGS_MISMATCH"
    alloc_by_iid = {leg.instrument_id: leg for leg in allocated_basket.legs}
    for aleg in payload.legs:
        bleg = alloc_by_iid.get(aleg.instrument_id)
        if bleg is None or bleg.side != aleg.side or bleg.quantity != aleg.quantity:
            return "R05.LEGS_MISMATCH"

    # (4) Approval nonce has not yet been used
    if idempotency.is_nonce_used(payload.nonce):
        return "R05.NONCE_REUSED"

    # (5) Bound account_version matches current live account version
    if payload.account_id != account.account_id or payload.account_version != account.version:
        return "R05.ACCOUNT_VERSION_MISMATCH"

    # (6) Bound ruleset_hash matches active ruleset
    if payload.ruleset_hash != active_ruleset_hash:
        return "R05.RULESET_HASH_MISMATCH"

    # (7) Bound market_snapshot_id matches current session snapshot
    if payload.market_snapshot_id != snapshot.snapshot_id:
        return "R05.SNAPSHOT_MISMATCH"

    # (8) Current session is inside [issued_session, expires_session]
    if not (payload.issued_session <= session <= payload.expires_session):
        return "R05.EXPIRED_OR_NOT_YET_VALID"

    # (9) Reservations exist, are unconsumed, and cover every leg
    res_map = {r_id: reservations.get(r_id) for r_id in payload.reservation_ids}
    if len(payload.legs) > len(payload.reservation_ids):
        return "R05.RESERVATION_INVALID"
    for leg in payload.legs:
        matched = False
        for rid in payload.reservation_ids:
            r = res_map.get(rid)
            if (
                r is not None
                and r.instrument_id == leg.instrument_id
                and r.side == leg.side
                and reservations.check_unconsumed(
                    session=session,
                    res_id=rid,
                    instrument_id=leg.instrument_id,
                    side=leg.side,
                    account_id=payload.account_id,
                    quantity=leg.quantity,
                )
            ):
                matched = True
                break
        if not matched:
            return "R05.RESERVATION_INVALID"

    # (10) Execution price strictly within each approved leg's limit_price
    for leg in payload.legs:
        exec_p = exec_prices_by_instrument.get(leg.instrument_id)
        if exec_p is None:
            return "R05.LIMIT_PRICE_BREACHED"
        if leg.side == Side.BUY and exec_p > leg.limit_price:
            return "R05.LIMIT_PRICE_BREACHED"
        if leg.side == Side.SELL and exec_p < leg.limit_price:
            return "R05.LIMIT_PRICE_BREACHED"

    return None
