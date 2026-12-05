"""Single-writer atomic basket Executor (Sections 8.1 Step 9-10, 8.2, 8.3, 8.5, 8.8)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from atlas.accounting.postings import post_buy, post_sell
from atlas.accounting.reconciliation import verify_account_identities
from atlas.compliance.approvals import ApprovedBasket
from atlas.contracts.base import Frozen
from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import Side
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.ledger_records import (
    ExecRejectedPayload,
    IncidentPayload,
    LedgerRecordType,
    Posting,
    TxnLegEntry,
    TxnPayload,
)
from atlas.contracts.trades import TradeBasket
from atlas.core.errors import InvariantViolation
from atlas.core.money import half_even_div
from atlas.crypto.keys import RunVerifier
from atlas.domain.account import AccountState
from atlas.domain.market import MarketSnapshot
from atlas.execution.costs import compute_leg_cost
from atlas.execution.idempotency import IdempotencyRegistry
from atlas.execution.validation import validate_approval_r05
from atlas.ledger.projection import apply_record, build_instrument_metadata
from atlas.ledger.records import build_ledger_record
from atlas.ledger.writer import LedgerWriter
from atlas.liquidity.reservations import ReservationStore


@dataclass(frozen=True, slots=True)
class BasketExecutionOutcome:
    """Result summary for one submitted ApprovedBasket."""

    approval_id: str
    basket_id: str
    account_id: str
    status: str  # "EXECUTED" | "REJECTED" | "DROPPED_IDEMPOTENT"
    reason: str | None
    state_hash_after: str | None


class Executor:
    """Single-threaded atomic executor enforcing R05, accounting invariants, and durability."""

    def __init__(
        self,
        *,
        book: InstrumentBook,
        verifier: RunVerifier,
        costs_config: Mapping[str, object] | None = None,
        settlement_lags: Mapping[str, int] | None = None,
    ) -> None:
        self._book = book
        self._verifier = verifier
        self._costs_config = costs_config
        self._inst_classes, _ = build_instrument_metadata(book)
        if settlement_lags is not None:
            self._settlement_lags = dict(settlement_lags)
        else:
            from atlas.compliance.engine import DEFAULT_SETTLEMENT_LAG

            self._settlement_lags = {k.value: v for k, v in DEFAULT_SETTLEMENT_LAG.items()}

    def execute_batch(
        self,
        *,
        approved_items: Sequence[tuple[ApprovedBasket, TradeBasket]],
        live_accounts: dict[str, AccountState],
        profiles_by_account: Mapping[str, Mapping[int, ClientProfile]] | None,
        active_ruleset_hash: str,
        snapshot: MarketSnapshot,
        session: int,
        session_date: date,
        writer: LedgerWriter,
        idempotency: IdempotencyRegistry,
        reservations: ReservationStore,
    ) -> list[BasketExecutionOutcome]:
        """Execute approved baskets in strict approval_id order (Steps 9 & 10 of 8.1)."""
        # Step 9: Prepare and validate in approval_id order on copy-on-write overlays
        ordered = sorted(approved_items, key=lambda pair: pair[0].approval_id)
        pending_commits: list[
            tuple[LedgerRecordType, Frozen, str, list[str] | None, str | None, str]
        ] = []
        outcomes: list[BasketExecutionOutcome] = []

        overlay_accounts: dict[str, AccountState] = {
            cid: live_accounts[cid].clone() for cid in sorted(live_accounts)
        }
        overlay_nonces: set[str] = set()
        overlay_idem: set[str] = set()
        cur_seq = writer.next_seq
        cur_prev = writer.last_hash

        for approved, alloc_basket in ordered:
            app_id = approved.approval_id
            bid = alloc_basket.basket_id
            cid = alloc_basket.account_id

            if (
                idempotency.is_idempotency_used(alloc_basket.idempotency_key)
                or alloc_basket.idempotency_key in overlay_idem
            ):
                details = f"Duplicate idempotency_key {alloc_basket.idempotency_key} for {app_id}"
                inc = IncidentPayload(
                    kind="DUPLICATE_IDEMPOTENCY_KEY",
                    account_id=cid,
                    details=details,
                )
                rec_inc = build_ledger_record(
                    seq=cur_seq,
                    session=session,
                    record_type=LedgerRecordType.INCIDENT,
                    payload=inc,
                    prev_hash=cur_prev,
                )
                cur_seq += 1
                cur_prev = rec_inc.hash
                pending_commits.append((LedgerRecordType.INCIDENT, inc, cid, None, None, app_id))
                outcomes.append(
                    BasketExecutionOutcome(
                        approval_id=app_id,
                        basket_id=bid,
                        account_id=cid,
                        status="DROPPED_IDEMPOTENT",
                        reason="DUPLICATE_IDEMPOTENCY_KEY",
                        state_hash_after=None,
                    )
                )
                continue

            acct = overlay_accounts[cid]
            # Order legs deterministically: SELLs by instrument_id, then BUYs by instrument_id
            sells = sorted(
                (leg for leg in alloc_basket.legs if leg.side == Side.SELL),
                key=lambda x: x.instrument_id,
            )
            buys = sorted(
                (leg for leg in alloc_basket.legs if leg.side == Side.BUY),
                key=lambda x: x.instrument_id,
            )
            ordered_legs = tuple([*sells, *buys])

            exec_prices_map = {}
            breakdowns = {}
            for leg in ordered_legs:
                q = snapshot.quote_for(leg.instrument_id)
                if (
                    leg.instrument_id in self._book
                    and q is not None
                    and q.dirty_price is not None
                    and q.dirty_price > 0
                ):
                    bd = compute_leg_cost(
                        instrument=self._book[leg.instrument_id],
                        quote=q,
                        side=leg.side,
                        quantity=leg.quantity,
                        session=session,
                        session_date=session_date,
                        costs_config=self._costs_config,
                    )
                    breakdowns[leg.instrument_id] = bd
                    exec_prices_map[leg.instrument_id] = bd.exec_price

            failed_check = (
                "R05.NONCE_REUSED"
                if approved.payload.nonce in overlay_nonces
                else validate_approval_r05(
                    approved=approved,
                    allocated_basket=alloc_basket,
                    account=acct,
                    active_ruleset_hash=active_ruleset_hash,
                    snapshot=snapshot,
                    session=session,
                    verifier=self._verifier,
                    idempotency=idempotency,
                    reservations=reservations,
                    exec_prices_by_instrument=exec_prices_map,
                )
            )
            if failed_check is not None:
                rej = ExecRejectedPayload(
                    approval_id=app_id,
                    basket_id=bid,
                    account_id=cid,
                    failed_check=failed_check,
                )
                rec_rej = build_ledger_record(
                    seq=cur_seq,
                    session=session,
                    record_type=LedgerRecordType.EXEC_REJECTED,
                    payload=rej,
                    prev_hash=cur_prev,
                )
                cur_seq += 1
                cur_prev = rec_rej.hash
                pending_commits.append(
                    (LedgerRecordType.EXEC_REJECTED, rej, cid, None, None, app_id)
                )
                outcomes.append(
                    BasketExecutionOutcome(
                        approval_id=app_id,
                        basket_id=bid,
                        account_id=cid,
                        status="REJECTED",
                        reason=failed_check,
                        state_hash_after=None,
                    )
                )
                continue

            # Build TXN legs & balanced postings carefully tracking carrying values sequentially
            temp_state = acct.clone()
            txn_legs: list[TxnLegEntry] = []
            postings: list[Posting] = []
            for leg in ordered_legs:
                iid = leg.instrument_id
                bd = breakdowns[iid]
                if leg.side == Side.BUY:
                    postings.append(
                        post_buy(cid, gross_paise=bd.gross_paise, fee_paise=bd.fee_paise)
                    )
                else:
                    pos = temp_state.positions.get(iid)
                    if pos is None or pos.quantity < leg.quantity:
                        raise InvariantViolation(
                            f"Short position reached executor after R05 for {cid} {iid}"
                        )
                    if leg.quantity == pos.quantity:
                        carrying_sold = pos.carrying_value_paise
                        temp_state.positions.pop(iid)
                    else:
                        carrying_sold = half_even_div(
                            pos.carrying_value_paise * leg.quantity, pos.quantity
                        )
                        pos.quantity -= leg.quantity
                        pos.carrying_value_paise -= carrying_sold
                    postings.append(
                        post_sell(
                            cid,
                            gross_paise=bd.gross_paise,
                            fee_paise=bd.fee_paise,
                            penalty_paise=bd.penalty_paise,
                            net_paise=bd.net_paise,
                            carrying_sold_paise=carrying_sold,
                        )
                    )
                txn_legs.append(
                    TxnLegEntry(
                        instrument_id=iid,
                        side=leg.side,
                        quantity=leg.quantity,
                        exec_price=bd.exec_price,
                        gross_paise=bd.gross_paise,
                        penalty_paise=bd.penalty_paise,
                        fee_paise=bd.fee_paise,
                        net_paise=bd.net_paise,
                    )
                )

            prelim_txn = TxnPayload(
                approval_id=app_id,
                basket_id=bid,
                account_id=cid,
                legs=tuple(txn_legs),
                postings=tuple(postings),
                version_after=acct.version + 1,
                state_hash_after="0" * 64,
            )
            temp_rec = build_ledger_record(
                seq=cur_seq,
                session=session,
                record_type=LedgerRecordType.TXN,
                payload=prelim_txn,
                prev_hash=cur_prev,
            )
            p_map = profiles_by_account.get(cid) if profiles_by_account is not None else None
            next_overlay = apply_record(
                acct,
                temp_rec,
                profiles_by_version=p_map,
                settlement_lags=self._settlement_lags,
                instrument_classes=self._inst_classes,
            )
            # Check all I1..I7 invariants on overlay BEFORE ledger append (Step 9)
            verify_account_identities(next_overlay)
            shash_after = next_overlay.state_hash()

            final_txn = TxnPayload(
                approval_id=app_id,
                basket_id=bid,
                account_id=cid,
                legs=tuple(txn_legs),
                postings=tuple(postings),
                version_after=next_overlay.version,
                state_hash_after=shash_after,
            )
            sealed_overlay = build_ledger_record(
                seq=cur_seq,
                session=session,
                record_type=LedgerRecordType.TXN,
                payload=final_txn,
                prev_hash=cur_prev,
            )
            cur_seq += 1
            cur_prev = sealed_overlay.hash
            overlay_accounts[cid] = next_overlay
            overlay_nonces.add(approved.payload.nonce)
            overlay_idem.add(alloc_basket.idempotency_key)

            pending_commits.append(
                (
                    LedgerRecordType.TXN,
                    final_txn,
                    cid,
                    list(approved.payload.reservation_ids),
                    shash_after,
                    app_id,
                )
            )
            outcomes.append(
                BasketExecutionOutcome(
                    approval_id=app_id,
                    basket_id=bid,
                    account_id=cid,
                    status="EXECUTED",
                    reason=None,
                    state_hash_after=shash_after,
                )
            )

        # Step 10: Durable batch append, then project onto live state & verify hashes (8.2)
        if pending_commits:
            batch_recs = writer.append_batch(
                [(session, item[0], item[1]) for item in pending_commits]
            )
            approved_by_id = {pair[0].approval_id: pair[0] for pair in ordered}
            for rec, (_rtype, _payload, cid, rids, expected_h, aid) in zip(
                batch_recs, pending_commits, strict=True
            ):
                if rec.type == LedgerRecordType.TXN:
                    p_map = (
                        profiles_by_account.get(cid) if profiles_by_account is not None else None
                    )
                    new_live = apply_record(
                        live_accounts[cid],
                        rec,
                        profiles_by_version=p_map,
                        settlement_lags=self._settlement_lags,
                        instrument_classes=self._inst_classes,
                    )
                    actual_h = new_live.state_hash()
                    if actual_h != expected_h:
                        raise InvariantViolation(
                            f"Live state_hash mismatch after TXN for {cid}: "
                            f"{actual_h} != {expected_h}"
                        )
                    live_accounts[cid] = new_live
                    app_obj = approved_by_id[aid]
                    idempotency.mark_executed(
                        nonce=app_obj.payload.nonce,
                        idempotency_key=app_obj.payload.basket_id,
                    )
                    for rid in rids or ():
                        reservations.consume(rid)

        return outcomes
