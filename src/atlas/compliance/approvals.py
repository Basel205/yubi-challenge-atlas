"""Capability-guarded ApprovedBasket minting (Sections 5.9, 8.3, FROZEN)."""

from collections.abc import Iterable

from atlas.contracts.approvals import ApprovalPayload, ApprovedLeg, SignatureEnvelope
from atlas.contracts.trades import TradeBasket
from atlas.core.errors import ApprovalInvalid
from atlas.core.ids import approval_id, approval_nonce
from atlas.crypto.keys import RunSigner
from atlas.crypto.signing import sign_approval

# Module-private sentinel guarding ApprovedBasket instantiation.
# No other module may import _MINT_SENTINEL or construct ApprovedBasket directly (8.3).
_MINT_SENTINEL: object = object()


class ApprovedBasket:
    """Immutable capability wrapper around signed ApprovalPayload and SignatureEnvelope."""

    __slots__ = ("_envelope", "_payload")

    def __init__(
        self,
        payload: ApprovalPayload,
        envelope: SignatureEnvelope,
        *,
        _sentinel: object = None,
    ) -> None:
        if _sentinel is not _MINT_SENTINEL:
            raise ApprovalInvalid(
                "ApprovedBasket may only be constructed via compliance.approvals.mint()"
            )
        self._payload = payload
        self._envelope = envelope

    @property
    def payload(self) -> ApprovalPayload:
        """Signed ApprovalPayload bound to account version, ruleset, and snapshot."""
        return self._payload

    @property
    def envelope(self) -> SignatureEnvelope:
        """Detached Ed25519 SignatureEnvelope written to signatures.jsonl."""
        return self._envelope

    @property
    def approval_id(self) -> str:
        """Identifier of this approval."""
        return self._payload.approval_id


def mint(
    *,
    signer: RunSigner,
    master_seed: int,
    session: int,
    sequence_num: int,
    basket: TradeBasket,
    account_version: int,
    ruleset_id: str,
    ruleset_version: int,
    ruleset_hash: str,
    market_snapshot_id: str,
    approved_legs: Iterable[ApprovedLeg],
    reservation_ids: Iterable[str],
    evidence_hash: str,
    expires_session: int | None = None,
) -> ApprovedBasket:
    """Mint and sign an ApprovedBasket (callable only by the Compliance Gate)."""
    app_id = approval_id(session, basket.account_id, sequence_num)
    nonce = approval_nonce(master_seed, app_id)
    exp = session if expires_session is None else expires_session
    payload = ApprovalPayload(
        approval_id=app_id,
        basket_id=basket.basket_id,
        account_id=basket.account_id,
        account_version=account_version,
        ruleset_id=ruleset_id,
        ruleset_version=ruleset_version,
        ruleset_hash=ruleset_hash,
        market_snapshot_id=market_snapshot_id,
        legs=tuple(approved_legs),
        reservation_ids=tuple(reservation_ids),
        nonce=nonce,
        issued_session=session,
        expires_session=exp,
        evidence_hash=evidence_hash,
    )
    envelope = sign_approval(signer, payload)
    return ApprovedBasket(payload, envelope, _sentinel=_MINT_SENTINEL)
