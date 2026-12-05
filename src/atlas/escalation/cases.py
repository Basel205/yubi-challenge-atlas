"""Case construction and status update helpers (Sections 5.8, 8.10)."""

from collections.abc import Iterable

from atlas.contracts.results import Case, CaseEvidence, CaseStatus, CaseType
from atlas.core.ids import case_id


def new_case(
    *,
    session: int,
    account_id: str,
    seq_for_account: int,
    case_type: CaseType,
    components: Iterable[str],
    state_hash: str,
    nav_paise: int,
    attempted_basket_ids: Iterable[str] = (),
    notes: Iterable[str] = (),
) -> Case:
    """Construct a newly opened Case contract with deterministic case_id."""
    return Case(
        case_id=case_id(session, account_id, seq_for_account),
        account_id=account_id,
        type=case_type,
        opened_session=session,
        status=CaseStatus.OPEN,
        components=tuple(sorted(set(components))),
        evidence=CaseEvidence(
            state_hash=state_hash,
            nav_paise=nav_paise,
            attempted_basket_ids=tuple(sorted(set(attempted_basket_ids))),
            notes=tuple(notes),
        ),
        updates=(session,),
    )


def update_case(
    case: Case,
    *,
    session: int,
    status: CaseStatus,
    components: Iterable[str],
    state_hash: str,
    nav_paise: int,
    attempted_basket_ids: Iterable[str] = (),
    notes: Iterable[str] = (),
) -> Case:
    """Return updated Case appending session update and merging evidence."""
    merged_attempted = sorted(set(case.evidence.attempted_basket_ids) | set(attempted_basket_ids))
    merged_notes = list(case.evidence.notes)
    for note in notes:
        if note not in merged_notes:
            merged_notes.append(note)
    updates = case.updates if session in case.updates else (*case.updates, session)
    return Case(
        case_id=case.case_id,
        account_id=case.account_id,
        type=case.type,
        opened_session=case.opened_session,
        status=status,
        components=tuple(sorted(set(components))),
        evidence=CaseEvidence(
            state_hash=state_hash,
            nav_paise=nav_paise,
            attempted_basket_ids=tuple(merged_attempted),
            notes=tuple(merged_notes),
        ),
        updates=updates,
    )
