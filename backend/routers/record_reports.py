"""Patrons' reports of a problem with a record, as staff read and clear them (ticket 887).

Listed under the Maintain page's scan field, oldest first, each opening its
copy's record in maintenance; Done deletes the report (owner, Q357). A patron
sends one through `routers/patron.py`.

**Library mode alone**: a household has no patrons, and is answered 404.
**A member's, never a station's**, as the Maintain page is: record editing is
a member's (owner, 2026-11-26). Every report reads through the caller's
Shelf, so one on a copy the member may not see, or one in the bin, is neither
listed nor cleared, and is 404 at Done.
"""

from typing import Final

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

import patrons
from auth import get_current_user
from dependencies import CurrentUser, DbSession, RowId, library_mode_only
from models import Book, Patron, RecordReport, User
from refusals import refuses
from schemas import RecordReportOut
from shelf import Shelf

#: The most reports one list answers, oldest first. A list this long is a
#: backlog, and the next ones show as the first are cleared.
REPORTS_SHOWN: Final = 200

router = APIRouter(
    prefix="/api/record-reports",
    tags=["record-reports"],
    dependencies=[Depends(get_current_user), Depends(library_mode_only)],
)


@router.get("", response_model=list[RecordReportOut])
@refuses(status.HTTP_404_NOT_FOUND)
def list_record_reports(db: DbSession, current_user: CurrentUser) -> list[RecordReportOut]:
    """The reports waiting, oldest first, at most `REPORTS_SHOWN`, in one statement.

    Each names its patron as the fetch inbox does (Q107, Q358): a member reads
    the card's last four, an admin the whole card too.
    """
    rows = (
        Shelf.seen_by(db, current_user.id)
        .select(RecordReport, Book.title, Book.author, Patron)
        .join(RecordReport, RecordReport.book_id == Book.id)
        .join(Patron, Patron.id == RecordReport.patron_id)
        .order_by(RecordReport.reported_at, RecordReport.id)
        .limit(REPORTS_SHOWN)
        .all()
    )
    # `is_admin` alone suffices, unlike `loans._reads_whole_cards`, only while no station
    # token reaches this route: marking it a station route would show a counter whole cards.
    whole = current_user.is_admin
    return [_report_out(report, title, author, patron, whole) for report, title, author, patron in rows]


def _report_out(
    report: RecordReport, title: str, author: str | None, patron: Patron, whole_card: bool
) -> RecordReportOut:
    """One report, the card whole where `whole_card` and its tail otherwise."""
    card = patron.card_number
    return RecordReportOut(
        id=report.id,
        book_id=report.book_id,
        title=title,
        author=author,
        body=report.body,
        reported_at=report.reported_at,
        surname=patron.surname,
        given_names=patron.given_names,
        card_last_four=card[-patrons.CARD_TAIL :],
        card_number=card if whole_card else None,
    )


@router.delete("/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(status.HTTP_404_NOT_FOUND)
def finish_record_report(report_id: RowId, db: DbSession, current_user: CurrentUser) -> None:
    """Done: the record is seen to, and the report is deleted.

    404 for no report, and for one on a copy the member may not see, alike.
    """
    db.delete(_seen_report(db, report_id, current_user))
    db.commit()


def _seen_report(db: Session, report_id: int, viewer: User) -> RecordReport:
    """The report, where the viewer sees its copy; else 404, as for no report at all."""
    report = db.get(RecordReport, report_id)
    if report is None or Shelf.seen_by(db, viewer.id).where(Book.id == report.book_id).first() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
    return report
