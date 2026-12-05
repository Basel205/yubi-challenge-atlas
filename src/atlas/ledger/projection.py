"""Single mutation path projecting LedgerRecord entries onto AccountState (Section 8.2)."""

from collections.abc import Mapping

from atlas.contracts.clients import ClientProfile
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.ledger_records import LedgerRecord
from atlas.domain.account import AccountState
from atlas.domain.apply import apply_ledger_record


def build_instrument_metadata(
    book: InstrumentBook,
) -> tuple[dict[str, str], dict[str, int]]:
    """Build instrument_id -> asset_class map for replay settlement lag resolution."""
    inst_classes = {iid: str(inst.asset_class) for iid, inst in book.instruments.items()}
    return inst_classes, {}


def apply_record(
    state: AccountState,
    record: LedgerRecord,
    *,
    profiles_by_version: Mapping[int, ClientProfile] | None = None,
    settlement_lags: Mapping[str, int] | None = None,
    instrument_classes: Mapping[str, str] | None = None,
) -> AccountState:
    """Apply a single LedgerRecord purely via domain.apply.apply_ledger_record (8.2)."""
    return apply_ledger_record(
        state,
        record,
        profiles_by_version=profiles_by_version,
        settlement_lags=settlement_lags,
        instrument_classes=instrument_classes,
    )


def project_all_accounts(
    accounts: Mapping[str, AccountState],
    record: LedgerRecord,
    *,
    profiles_by_account: Mapping[str, Mapping[int, ClientProfile]] | None = None,
    settlement_lags: Mapping[str, int] | None = None,
    instrument_classes: Mapping[str, str] | None = None,
) -> dict[str, AccountState]:
    """Apply record across all accounts in sorted order cleanly returning new mapping."""
    updated: dict[str, AccountState] = {}
    for cid in sorted(accounts):
        p_map = profiles_by_account.get(cid) if profiles_by_account is not None else None
        updated[cid] = apply_record(
            accounts[cid],
            record,
            profiles_by_version=p_map,
            settlement_lags=settlement_lags,
            instrument_classes=instrument_classes,
        )
    return updated
