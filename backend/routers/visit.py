"""The catalogue as a reader standing in the library sees it (ticket 825).

**The public catalogue's floor, and three facts on top because the reader is in
the building**: how many copies of a title the library has, how many are in,
and where they stand. The rows are `Shelf.seen_by_the_public`, so a member's
private Book and a trashed one are absent whoever asks; the columns are
`VisitBookOut`, which is `PublicBookOut` and those three.

| Question | Answered by |
|---|---|
| Is there a library to visit? | `visiting_device`: library mode, or 404 |
| Who may ask? | `auth.get_visit_caller`: a joined Lectern, a joined station, or a member's session |
| How often? | `visiting_device`: `ratelimit.visit_limiter`, per device or member |
| Which **rows** may be shown? | `Shelf.seen_by_the_public` |
| Which **columns** may be shown? | `schemas/public.py::VisitBookOut` |

**Not the public router, and the difference is the gate.** `/api/public` is the
internet's and answers only while the catalogue is published; this answers in
library mode whether it is published or not, because a library that keeps its
catalogue off the internet still has readers in its reading room.

**Signed in, a joined station or a joined Lectern, for now.** The owner has
ruled that this view faces the internet anonymously in library mode (Q32 of
ticket 825); the phase that does it opens the route, and keys the limit on the
address for the callers that bring no device.

**A Lectern's token reaches this router and nothing else**: `get_visit_caller`
is the one dependency that accepts it, and it is here. **A station reads this
view and not its member's own catalogue.** The member's listing is
`Shelf.seen_by(member)`, which a joined station narrows but which is still the
member's; a station is a shared device at a counter (owner, Q10 of ticket 26),
so what it browses is what any reader in the room may see. The catalogue's
handlers are `station_route`, and `tests/routers/test_stations.py` pins the
marked set; the pass is a Lectern's alone.

**Never a due date, a borrower or a request.** Nothing here writes.

**Location is shown only because library mode is the gate.** In a household
`books.location` is a room, and this router does not answer there.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

import settings_store
from auth import VisitCaller, get_visit_caller, station_route
from dependencies import DbSession, Paging, RowId, TagIdList, row_ids
from enums import BookFormat
from models import SERIES_NAME_MAX, Book
from ratelimit import visit_limiter
from refusals import refuses
from schemas import LecternPassOut, Page, PublicBookSort, VisitBookOut
from serialisation import books_to_visit_out
from shelf import BookFilters, Loading, Shelf, order_for

#: Where the catalogue in the building lives.
VISIT_PREFIX = "/api/visit"


@refuses(404)
def visiting_device(db: DbSession, caller: Annotated[VisitCaller, Depends(get_visit_caller)]) -> VisitCaller:
    """Everything a visit request passes before a handler sees it.

    **On the router, not on each handler**, so a route added here cannot be
    added without it; `tests/routers/test_visit.py` asserts it against the live
    route table.

    The caller first: who they are changes nothing below, which reads the
    public shelf, but it is what the limit counts under. Then the
    limit, before the gate, so probing the gate is bounded too. Then library
    mode, 404 when off, never 403, for the house rule: a household has no
    reading room, and a 403 would say there was one being withheld.
    """
    visit_limiter.check(caller.key)
    if not settings_store.library_mode(db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return caller


router = APIRouter(prefix=VISIT_PREFIX, tags=["visit"], dependencies=[Depends(visiting_device)])


@router.get("/pass", response_model=LecternPassOut, summary="This Lectern's pass")
@refuses(401)
def get_visit_pass(caller: Annotated[VisitCaller, Depends(visiting_device)]) -> LecternPassOut:
    """The asking Lectern's name and when its pass ends, so the terminal can
    say so to the staff before it does. **A Lectern's alone**: a station or a
    member's session holds no pass and is answered 401, as every route answers
    a token it does not take."""
    lectern = caller.lectern
    if lectern is None or lectern.expires_at is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Only a Lectern holds a pass.")
    return LecternPassOut(label=lectern.label, ends_at=lectern.expires_at)


@router.get(
    "/books",
    response_model=Page[VisitBookOut],
    summary="Search the catalogue in the building",
)
@station_route
def list_visit_books(
    db: DbSession,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=200)] = None,
    tags: TagIdList = None,
    format: Annotated[BookFormat | None, Query()] = None,
    series: Annotated[str | None, Query(max_length=SERIES_NAME_MAX)] = None,
    sort: Annotated[PublicBookSort, Query()] = PublicBookSort.TITLE_ASC,
    copy_in: Annotated[bool, Query(description="Only the titles with an owned copy in now.")] = False,
) -> Page[VisitBookOut]:
    """One page of the catalogue, each record with its copies on the shelves.

    **A row per title, not per copy** (owner, Q63 of ticket 825), as the public
    listing has: `total` counts titles, and the two listings page alike.

    **The public listing's filters and sorts, and no more**, for that listing's
    reasons: a filter over a withheld column reads it one query at a time, and
    a sort over one hands back its whole ordering. `sort=newest` is a 422.

    **`copy_in` is the one filter the public listing lacks**, and it reads
    nothing this payload withholds: it keeps the rows whose `copies_in` is
    above nought, which the reader would see on the page anyway.
    """
    filters = BookFilters(
        q=q,
        tag_ids=row_ids(tags, field="tags"),
        format=format,
        series=series,
        copy_in=copy_in,
    )

    books, total = (
        Shelf.seen_by_the_public(db)
        .matching(filters)
        .one_per_title()
        .outbound_page(
            paging.offset,
            paging.limit,
            *order_for(sort.as_book_sort()),
            load=Loading.PUBLISHED,
        )
    )

    return Page[VisitBookOut](
        items=books_to_visit_out(books, db),
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get(
    "/books/{book_id}",
    response_model=VisitBookOut,
    summary="One record from the catalogue in the building",
)
@refuses(404)
@station_route
def get_visit_book(book_id: RowId, db: DbSession) -> VisitBookOut:
    """One record, or 404 for every reason the public record gives one: absent,
    trashed and private read the same, so an id cannot be counted through."""
    books = Shelf.seen_by_the_public(db).where(Book.id == book_id).outbound_first(load=Loading.PUBLISHED)
    if not books:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Book not found")
    return books_to_visit_out(books, db)[0]
