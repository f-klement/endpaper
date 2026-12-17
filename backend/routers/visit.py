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
| Who may ask for a title by a typed card? | `ask_with_a_typed_card`: a Lectern alone, under three counts |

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
marked set; the pass and the typed card request are a Lectern's alone.

**Never a due date, a borrower or a request on the screen.** One route
writes, `POST /requests`, a card number typed at a Lectern (Q131), and it
answers 202 whatever it does after: who carries the number, and what was
filed, reach the holder on their record, and by mail where mail is set up
and they have an address, never on the screen.

**Location is shown only because library mode is the gate.** In a household
`books.location` is a room, and this router does not answer there.
"""

from typing import Annotated, Final

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status

import patron_access
import ratelimit
import settings_store
import tallies
from accounts import now
from auth import VisitCaller, get_visit_caller, station_route
from dependencies import DbSession, LanguageList, Paging, RowId, TagIdList, row_ids
from enums import BookFormat
from models import SERIES_NAME_MAX, Book, Station
from ratelimit import (
    LECTERN_UNKNOWN_CARD_LIMIT,
    lectern_key,
    lectern_request_limiter,
    typed_card_key,
    typed_card_limiter,
    visit_limiter,
)
from refusals import refuses
from routers.news import news_for_readers
from schemas import LecternPassOut, LecternRequestIn, Page, PublicBookSort, PublicNewsItemOut, VisitBookOut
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


@router.get("/news", response_model=list[PublicNewsItemOut], summary="The library's news for the Lectern")
def list_visit_news(db: DbSession) -> list[PublicNewsItemOut]:
    """The items an admin marked for the Lectern, newest first (owner, Q402
    amended): an item is the public catalogue's alone unless so marked. In
    library mode whether or not the catalogue is published, as every route here."""
    return news_for_readers(db, lectern=True)


@router.get(
    "/books",
    response_model=Page[VisitBookOut],
    summary="Search the catalogue in the building",
)
@station_route
def list_visit_books(
    db: DbSession,
    caller: Annotated[VisitCaller, Depends(visiting_device)],
    paging: Paging,
    q: Annotated[str | None, Query(max_length=200)] = None,
    tags: TagIdList = None,
    format: Annotated[BookFormat | None, Query()] = None,
    series: Annotated[str | None, Query(max_length=SERIES_NAME_MAX)] = None,
    language: LanguageList = None,
    sort: Annotated[PublicBookSort, Query()] = PublicBookSort.TITLE_ASC,
    copy_in: Annotated[bool, Query(description="Only the titles with an owned copy in now.")] = False,
) -> Page[VisitBookOut]:
    """One page of the catalogue, each record with its copies on the shelves.

    **A row per title, not per copy** (owner, Q63 of ticket 825), as the public
    listing has: `total` counts titles, and the two listings page alike.

    **The public listing's filters and sorts, and no more**, for that listing's
    reasons: a filter over a withheld column reads it one query at a time, and
    a sort over one hands back its whole ordering. `sort=newest` is a 422.

    **`copy_in` answers here whatever the public availability switch says**,
    and it reads nothing this payload withholds: it keeps the rows whose
    `copies_in` is above nought, which the reader would see on the page
    anyway. The public listing takes it only while that switch is on.
    """
    filters = BookFilters(
        q=q,
        tag_ids=row_ids(tags, field="tags"),
        format=format,
        series=series,
        language=language,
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

    out = Page[VisitBookOut](
        items=books_to_visit_out(books, db),
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )
    if _at_a_lectern(caller):
        narrowed = filters.narrowed_past_the_term()
        tallies.counted(
            db,
            lambda: tallies.count_search(
                db, tallies.SearchDoor.LECTERN, q, page=paging.page, found=total, filtered=narrowed, at=now()
            ),
        )
    return out


@router.get(
    "/books/{book_id}",
    response_model=VisitBookOut,
    summary="One record from the catalogue in the building",
)
@refuses(404)
@station_route
def get_visit_book(
    book_id: RowId, db: DbSession, caller: Annotated[VisitCaller, Depends(visiting_device)]
) -> VisitBookOut:
    """One record, or 404 for every reason the public record gives one: absent,
    trashed and private read the same, so an id cannot be counted through."""
    books = Shelf.seen_by_the_public(db).where(Book.id == book_id).outbound_first(load=Loading.PUBLISHED)
    if not books:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Book not found")
    out = books_to_visit_out(books, db)[0]
    if _at_a_lectern(caller):
        lectern = tallies.Dims(detail=tallies.SearchDoor.LECTERN.value)
        tallies.counted(db, lambda: tallies.count(db, tallies.Measure.RECORD_VIEW, now(), lectern))
    return out


def _at_a_lectern(caller: VisitCaller) -> bool:
    """Whether a reader's search or view is counted (DSC1): a Lectern's is, and a
    station's or a member's is not, since staff looking a title up is no reader's
    demand. Counted after the answer is built: the commit expires the rows it reads."""
    return caller.lectern is not None


@router.post(
    "/requests",
    status_code=status.HTTP_202_ACCEPTED,
    response_class=Response,
    summary="Ask for a title with a card number typed at this Lectern",
)
@refuses(404)
def ask_with_a_typed_card(
    payload: LecternRequestIn,
    caller: Annotated[VisitCaller, Depends(visiting_device)],
    background: BackgroundTasks,
) -> Response:
    """Ask for the title of this copy in the name of the card typed, at a Lectern (Q131).

    **The router's one write, and a Lectern's alone**: a station's token is
    answered 401, as on every route not marked `station_route`, and a
    member's session 404; a signed in patron asks through
    `/api/patron/requests`. **202 and no body whatever happens next**: a
    number nobody carries, a refusal and a filing are answered alike, and the
    lookup, the filing and the holder's mail all happen after the response
    (`patron_access.file_typed_request`), so neither the bytes nor the clock
    says whether a number exists. 422 for a minted card shape with an unsound
    check digit (Q290), which names no card. 429 past any of four counts, all
    counted before the lookup: the Lectern's asks, the number's, and the
    Lectern's typed door, its unknown numbers and its filings (`ratelimit`),
    whose 429 is one answer whichever closed it.
    """
    lectern = _lecterns_alone(caller)
    _count_the_ask(lectern.id, payload.card_number)
    background.add_task(
        patron_access.file_typed_request, lectern.id, payload.book_id, payload.card_number, now()
    )
    return Response(status_code=status.HTTP_202_ACCEPTED)


def _lecterns_alone(caller: VisitCaller) -> Station:
    """The asking Lectern, or 404 for every other caller the visit router takes."""
    if caller.lectern is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return caller.lectern


#: The typed door's one `Retry-After`, whichever count closed it and whenever:
#: the unknown numbers' hour. A figure read off a window's oldest hit told a
#: caller when each unknown number was typed, so which guesses hit; one figure
#: for both counts also hides which of them closed the door.
_CLOSED_RETRY_AFTER: Final = LECTERN_UNKNOWN_CARD_LIMIT.window_seconds


def _count_the_ask(lectern_id: int, card_number: str) -> None:
    """Spend the ask on the Lectern, the number and the typed door's two counts, or 429, before any lookup.

    **The typed door asked first and without counting**, so a closed Lectern
    spends nothing further, and **counted last**, so an ask the other two
    refuse is never left in it unsettled. Two asks racing between the two may
    leave one count a hit it never gives back, closing the door that much
    early and never late. `patron_access.file_typed_request` gives the ask
    back on the count it does not belong to.
    """
    key = lectern_key(lectern_id)
    _typed_door(key, counting=False)
    lectern_request_limiter.check(key)
    typed_card_limiter.check(typed_card_key(card_number))
    _typed_door(key, counting=True)


def _typed_door(key: str, *, counting: bool) -> None:
    """Ask, or count, the Lectern's unknown numbers and typed filings; one 429 for either, closed or full."""
    try:
        for limiter in (ratelimit.lectern_unknown_card_limiter, ratelimit.lectern_typed_filing_limiter):
            if counting:
                limiter.check(key)
            else:
                limiter.check_without_counting(key)
    except HTTPException:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Please wait and try again.",
            headers={"Retry-After": str(_CLOSED_RETRY_AFTER)},
        ) from None
