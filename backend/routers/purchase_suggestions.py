"""Patrons' suggestions of a title to buy, as staff read and decide them (ticket 879, Q401).

Listed on the Maintain page, oldest first: those nobody has decided and those
accepted and not yet ordered. Staff accept, order or decline one, and the
patron reads the state on their account (`routers/patron.py`, which takes
the suggestion).

**Library mode and the switch alone** (`settings_store.suggestions_are_taken`):
off, every route here is 404, as the patron's are. **A member's, never a
station's**, as the Maintain page is. No query here reads a book: a suggestion
is a title as typed, never a `Book`, so it needs no Shelf.
"""

from typing import Final

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

import patrons
import settings_store
from accounts import now
from auth import get_current_user
from dependencies import CurrentUser, DbSession, RowId, library_mode_only
from enums import SuggestionState
from models import Patron, PurchaseSuggestion
from refusals import refuses
from schemas.purchase_suggestion import OwnSuggestionOut, SuggestionDecisionIn, SuggestionOut

#: The most suggestions one list answers, oldest first, for `routers/record_reports.py`'s reason.
SUGGESTIONS_SHOWN: Final = 200

#: The states still waiting on staff: nobody decided, or accepted and not yet ordered.
_OPEN: Final = (SuggestionState.SUGGESTED, SuggestionState.ACCEPTED)


@refuses(status.HTTP_404_NOT_FOUND)
def suggestions_taken(db: DbSession) -> None:
    """404 while the switch is off, as in a household, so the door is not told."""
    if not settings_store.suggestions_are_taken(db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


router = APIRouter(
    prefix="/api/purchase-suggestions",
    tags=["purchase-suggestions"],
    dependencies=[Depends(get_current_user), Depends(library_mode_only), Depends(suggestions_taken)],
)


@router.get("", response_model=list[SuggestionOut])
@refuses(status.HTTP_404_NOT_FOUND)
def list_purchase_suggestions(db: DbSession, current_user: CurrentUser) -> list[SuggestionOut]:
    """The suggestions waiting on staff, oldest first, at most `SUGGESTIONS_SHOWN`, in one statement.

    Each names its patron as the fetch inbox does (Q107): a member reads the
    card's last four, an admin the whole card too.
    """
    rows = db.execute(
        select(PurchaseSuggestion, Patron)
        .join(Patron, Patron.id == PurchaseSuggestion.patron_id)
        .where(PurchaseSuggestion.state.in_(_OPEN))
        .order_by(PurchaseSuggestion.suggested_at, PurchaseSuggestion.id)
        .limit(SUGGESTIONS_SHOWN)
    )
    whole = current_user.is_admin
    return [_suggestion_out(suggestion, patron, whole) for suggestion, patron in rows.tuples()]


@router.put("/{suggestion_id}", response_model=SuggestionOut)
@refuses(status.HTTP_404_NOT_FOUND)
def decide_purchase_suggestion(
    suggestion_id: RowId, payload: SuggestionDecisionIn, db: DbSession, current_user: CurrentUser
) -> SuggestionOut:
    """Accept, order or decline one suggestion; the patron reads the state on their account.

    From any state, so a mistaken decline is put right by setting another.
    404 for no suggestion.
    """
    suggestion = db.get(PurchaseSuggestion, suggestion_id)
    if suggestion is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Suggestion not found")
    suggestion.state = payload.state
    suggestion.decided_at = now()
    db.commit()
    patron = db.get_one(Patron, suggestion.patron_id)
    return _suggestion_out(suggestion, patron, current_user.is_admin)


def _suggestion_out(suggestion: PurchaseSuggestion, patron: Patron, whole_card: bool) -> SuggestionOut:
    """One suggestion, the card whole where `whole_card` and its tail otherwise."""
    card = patron.card_number
    return SuggestionOut(
        id=suggestion.id,
        title=suggestion.title,
        author=suggestion.author,
        note=suggestion.note,
        state=SuggestionState(suggestion.state),
        suggested_at=suggestion.suggested_at,
        decided_at=suggestion.decided_at,
        surname=patron.surname,
        given_names=patron.given_names,
        card_last_four=card[-patrons.CARD_TAIL :],
        card_number=card if whole_card else None,
    )


def own_suggestions(db: Session, patron_id: int) -> list[OwnSuggestionOut]:
    """Every title one patron suggested, the latest first, in one statement: their account and export."""
    rows = db.scalars(
        select(PurchaseSuggestion)
        .where(PurchaseSuggestion.patron_id == patron_id)
        .order_by(PurchaseSuggestion.suggested_at.desc(), PurchaseSuggestion.id.desc())
    )
    return [OwnSuggestionOut.model_validate(row, from_attributes=True) for row in rows]
