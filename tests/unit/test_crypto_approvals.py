"""Unit tests for Ed25519 keys, signing, and ApprovedBasket capability sentinel (8.3)."""

from datetime import date

import pytest

from atlas.compliance.approvals import ApprovedBasket, mint
from atlas.compliance.engine import ComplianceEngine
from atlas.contracts.approvals import ApprovedLeg
from atlas.contracts.enums import AssetClass, Purpose, Side
from atlas.contracts.instruments import Instrument, InstrumentBook
from atlas.contracts.trades import TradeBasket, TradeLeg
from atlas.core.decimal_ctx import q6
from atlas.core.errors import ApprovalInvalid
from atlas.crypto.keys import RunSigner, RunVerifier
from atlas.crypto.signing import (
    sign_approval,
    sign_checkpoint,
    verify_approval,
    verify_checkpoint,
)


def _gsec() -> Instrument:
    return Instrument(
        instrument_id="INS001",
        name="7% GSec 2030",
        asset_class=AssetClass.GSEC,
        issuer_id="ISS_SOV",
        sector="SOVEREIGN",
        rating_applicable=True,
        initial_rating_ord=0,
        risk_level=1,
        liquidity_tier=1,
        is_growth=False,
        issuer_exempt=True,
        instrument_exempt=True,
        face_value_paise=10_000,
        lot_size=10,
        min_ticket_paise=2_000_000,
        issue_date=date(2024, 4, 1),
        maturity_date=date(2030, 4, 1),
        coupon_rate=q6("0.070000"),
        coupon_frequency=2,
        day_count="30/360",
        fd_rate=None,
        fd_premature_penalty_bps=None,
        fund_model=None,
    )


def test_run_signer_hides_private_key_and_verifies_round_trip() -> None:
    """Signer repr hides secret key; verifier checks approvals and checkpoints cleanly."""
    signer = RunSigner.generate()
    assert "PRIVATE" not in repr(signer)
    assert signer.key_id == signer.verifier.key_id
    assert len(signer.key_id) == 16

    verifier = RunVerifier.from_pem(signer.verifier.public_key_pem)
    assert verifier.public_key_hex == signer.verifier.public_key_hex

    basket = TradeBasket(
        basket_id="BSK-0000-0001-001",
        account_id="C001",
        agent_id="TEST",
        purpose=Purpose.REBALANCE,
        legs=(
            TradeLeg(
                instrument_id="INS001",
                side=Side.BUY,
                quantity=200,
                limit_price=q6("100.010000"),
            ),
        ),
        based_on_account_version=1,
        based_on_snapshot_id="SNP-0000",
        idempotency_key="BSK-0000-0001-001",
        trigger_codes=("TEST",),
    )
    approved = mint(
        signer=signer,
        master_seed=42,
        session=0,
        sequence_num=1,
        basket=basket,
        account_version=1,
        ruleset_id="RS",
        ruleset_version=1,
        ruleset_hash="abc123",
        market_snapshot_id="SNP-0000",
        approved_legs=(
            ApprovedLeg(
                instrument_id="INS001",
                side=Side.BUY,
                quantity=200,
                limit_price=q6("100.010000"),
            ),
        ),
        reservation_ids=("R-0000-INS001-BUY-C001",),
        evidence_hash="evhash",
    )
    assert verify_approval(verifier, approved.payload, approved.envelope)

    # Tampered payload fails verification
    tampered = approved.payload.model_copy(update={"account_version": 99})
    assert not verify_approval(verifier, tampered, approved.envelope)

    # Signed checkpoint verifies and detects tampering
    ckpt_sig = sign_checkpoint(signer, through_seq=10, through_hash="deadbeef")
    assert verify_checkpoint(verifier, 10, "deadbeef", ckpt_sig)
    assert not verify_checkpoint(verifier, 11, "deadbeef", ckpt_sig)

    # Sentinel prevents unauthorized direct ApprovedBasket instantiation
    with pytest.raises(ApprovalInvalid):
        ApprovedBasket(approved.payload, approved.envelope, _sentinel=object())

    # Silence unused imports cleanly while testing engine import
    _ = ComplianceEngine(book=InstrumentBook(instruments={"INS001": _gsec()}), signer=signer)
    _ = sign_approval
