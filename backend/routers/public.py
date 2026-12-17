"""The catalogue as a reader with no account sees it.

**This is the first surface in the application reachable without a session**,
and everything unusual about this module follows from that one fact.

Nine rules apply here that apply nowhere else, and each is enforced in a
different place on purpose, because a single check that did all nine would be a
single check to get wrong:

| Question | Answered by |
|---|---|
| Is anything published at all? | `settings_store.public_catalogue_is_published` |
| Which **rows** may be shown? | `Shelf.seen_by_the_public` |
| Which **columns** may be shown? | `schemas/public.py` |
| May these rows leave the deployment? | `shelf.Outbound` |
| How fast may a stranger ask? | `ratelimit.public_catalogue_limiter` |
| May a stranger learn a book is on loan? | `availability_switch`, asking `settings_store` |
| May a stranger read the yearly totals? | `numbers_switch`; `yearly_return.published` reads no book |
| May a stranger see what came in last? | `new_arrivals_switch`; ordered by the published id alone |
| What news may a stranger read? | `routers/news.news_for_readers`, which reads no book |
| May a crawler index it? | `middleware.SecurityHeadersMiddleware` |

**`Outbound` is the type the rows arrive in, and it is the one rule here that
is not about this request.** The row filter and the column model are both
properties of one request; `Outbound` is a property of the rows themselves, so
it is what a serialiser demands rather than what a handler remembers. It is here
because this router is the first place in the application that addresses a
payload to somebody it cannot name, and it will not be the last.

**The crawler rule is in the middleware and not here, and that placement was a
correction.** A header set from a route dependency merges onto the success path
only, and cannot reach the SPA mount at all, so the pages a crawler actually
indexes never carried it. It is unconditional in the middleware now and the
published paths lift it, which fails in the safe direction.

The second and third are separate because the first is not the second: a row
filter is necessary and not sufficient. A Book that is public still carries what
the household paid for it, which room it is in and who added it, and
`seen_by_the_public` filters rows rather than columns. `schemas/public.py` is
the column boundary and states the rule that decided each field.

**Publishing takes two switches, and the conjunction is enforced on the server.**
`public_catalogue_is_published` reads library mode as well as the publish row,
so turning library mode off cannot leave a catalogue public with nothing on
screen saying so. Disabling a control in the browser is advice to one client;
this is the guarantee.

**Not published is 404, not 403**, which is the house rule applied where it
matters most. A 403 would confirm that this deployment has a catalogue it is
withholding, and would do it to anybody who asked.

**Nothing here writes.** There is no POST, PUT, PATCH or DELETE in this module
and there is not meant to be: a public reader has no account to attribute a
write to, and every write path in this app resolves a member first.
"""

from datetime import UTC, datetime
from typing import Annotated, Final
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from fastapi.responses import PlainTextResponse, RedirectResponse
from sqlalchemy import or_, select

import isbn
import openurl
import settings_store
import tallies
import yearly_return
from bibliographic import as_doi
from dependencies import DbSession, LanguageList, Paging, RowId, TagIdList, row_ids
from enums import BookFormat, BookIdentifierScheme, BookSort, CollectionAccess
from lending import unavailable_on
from models import SERIES_NAME_MAX, Book, Collection
from ratelimit import client_address, public_catalogue_limiter
from refusals import refuses
from routers.news import news_for_readers
from schemas import (
    LibraryBookOut,
    Page,
    PublicAvailability,
    PublicAvailabilityOut,
    PublicBookSort,
    PublicNewsItemOut,
    PublicNumberOut,
    PublicNumbersOut,
    PublicNumberYearsOut,
)
from serialisation import books_to_catalogue_out
from shelf import BookFilters, Loading, Shelf, held_copies_of, order_for

#: Where a published catalogue lives, as one string.
#:
#: Read by the route decorators and by `robots_txt`, so the `Allow:` line and
#: the paths it allows cannot drift apart. That drift is not hypothetical: a
#: robots file that allows a path nothing serves is merely untidy, and one that
#: forgets a path the catalogue does serve silently keeps it out of the index a
#: library asked to be in.
PUBLIC_PREFIX = "/api/public"

#: Where a reader actually reads the published catalogue, as a client route.
#:
#: **Not `PUBLIC_PREFIX`, and the difference is the whole of `robots.txt`.** A
#: crawler indexes the HTML at `/catalogue` and `/catalogue/<id>`; the JSON under
#: `/api/public/` is what that HTML fetches and is not a page anybody lands on.
#: The first version of this file allowed the JSON prefix and disallowed
#: everything else, so a library that switched indexing on invited a crawler to
#: the one path with nothing readable at it and barred the two with the
#: catalogue on them.
#:
#: `middleware._INDEXABLE_PATHS` is the other half and carries both, because
#: the `X-Robots-Tag` has to reach the HTML as well, and the HTML is served by a
#: `StaticFiles` mount that no route dependency can touch.
PUBLIC_PAGE_PREFIX = "/catalogue"

#: Where a link resolver sends a reader to a record here: an OpenURL 1.0 link in.
OPENURL_PATH: Final = "/openurl"

#: The longest search the published listing takes, and so the longest a link in
#: hands its search page.
SEARCH_MAX: Final = 200


@refuses(404)
def public_reader(
    request: Request,
    db: DbSession,
) -> None:
    """Everything a public request has to pass before a handler sees it.

    Two things rather than three, and the ordering is the reason for the pair
    being one dependency: the rate limit runs **first**, so probing the gate is
    bounded too. Two separate dependencies would be two chances to attach one.

    **The `X-Robots-Tag` used to be set here and is not any more.** A header set
    from a dependency merges onto the success path alone, so measured it was on
    the 200 and absent from the gate's 404, the item 404, a 429 and a 500, while
    this module and `docs/security.md` both said every public response carried
    it. Worse, a dependency cannot reach the SPA mount at all, so the HTML a
    crawler actually indexes never had it. It is now unconditional in
    `middleware.SecurityHeadersMiddleware` and lifted for the published paths,
    which is the safe direction and covers both.
    """
    public_catalogue_limiter.check(client_address(request))

    if not settings_store.public_catalogue_is_published(db):
        # 404, never 403. A 403 confirms that this deployment holds a catalogue
        # and is declining to show it, which is exactly what an unpublished
        # catalogue withholds, and it confirms it to anybody at all.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


#: The catalogue routes, every one of them gated.
#:
#: **The dependency is on the router, not on each handler**, and that is the
#: only arrangement where a route added here cannot be added without the gate.
#: Three handlers each carrying their own `Depends` is three chances to write
#: the fourth without one, on the one surface in this application where that
#: mistake publishes the catalogue.
#: `tests/routers/test_public.py::TestEveryPublicRouteIsGated` asserts it
#: against the live route table rather than against this comment.
catalogue = APIRouter(prefix=PUBLIC_PREFIX, tags=["public"], dependencies=[Depends(public_reader)])

#: `robots.txt` hangs off the app root and must answer whether or not anything
#: is published, so it is outside the gated router rather than inside it.
router = APIRouter(tags=["public"])


@catalogue.get(
    "/books",
    response_model=Page[LibraryBookOut],
    response_model_exclude_unset=True,
    summary="Search the published catalogue",
)
@refuses(404)
def list_public_books(
    db: DbSession,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=SEARCH_MAX)] = None,
    tags: TagIdList = None,
    format: Annotated[BookFormat | None, Query()] = None,
    series: Annotated[str | None, Query(max_length=SERIES_NAME_MAX)] = None,
    language: LanguageList = None,
    sort: Annotated[PublicBookSort, Query()] = PublicBookSort.TITLE_ASC,
    copy_in: Annotated[
        bool, Query(description="Only the titles with an owned copy in now, while availability is shown.")
    ] = False,
) -> Page[LibraryBookOut]:
    """One page of the published catalogue, a row per title (owner, Q63 of
    ticket 825), as the catalogue in the building has: `total` counts titles.

    **The filters here are a subset of the signed in listing's, and the ones
    left out are left out by construction rather than by omission.** `status`,
    `unrated` and `discuss`, and `ownership` and `lending`, are all facts about
    a member or about the household's relationship to the object. The first
    three would raise on this shelf anyway, because it has no viewer to read
    them against; the last two are columns this payload does not carry, and a
    filter over a column nobody can see is a way to read that column one query
    at a time.

    `collection_id` is **not** accepted, although it was in the first draft on
    the argument that a library wants to link to one shelf. It was cut: the ids
    are consecutive, so the filter is enumerable, and what it enumerates is the
    household's own grouping of its shelves, which `PublicBookOut` withholds. A
    public way to link to one shelf wants a published name to link by.

    **`sort` is `PublicBookSort`, a subset**, for the same reason the filters
    are a subset: `BookSort.NEWEST` orders by `added_at`, which is withheld, and
    a sort over a withheld column hands back the whole ordering of that column
    in one request. See `schemas/public.py`.

    **`copy_in` answers only while availability is shown**, and is otherwise
    the availability route's own 404: a filter keeping the titles with a copy
    in reads exactly what that switch withholds, one query at a time. It is
    the station's filter (`routers/visit.py`), so the two cannot disagree.
    `language` is the record's own field, which `PublicBookOut` publishes;
    it repeats, since one language may be stored under several codes.
    """
    if copy_in:
        availability_switch(db)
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

    out = Page[LibraryBookOut](
        items=books_to_catalogue_out(books, db, shows_location=settings_store.library_mode(db)),
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )
    # Counted after the page is built: the commit expires the rows it reads.
    narrowed = filters.narrowed_past_the_term()
    tallies.counted(
        db,
        lambda: tallies.count_search(
            db, tallies.SearchDoor.PUBLIC, q, page=paging.page, found=total, filtered=narrowed, at=_now()
        ),
    )
    return out


@catalogue.get(
    "/books/{book_id}",
    response_model=LibraryBookOut,
    response_model_exclude_unset=True,
    summary="One record from the published catalogue",
)
@refuses(404)
def get_public_book(
    book_id: RowId,
    db: DbSession,
) -> LibraryBookOut:
    """One record, or 404.

    **404 for every reason**, and that is the house rule rather than laziness:
    a Book that does not exist, one somebody trashed, and one a member marked
    Private are all the same answer, because a 403 on the third would confirm
    the id exists and let a stranger count through the catalogue to learn how
    many private books this library holds.

    `dependencies.book_for_read` is the signed in counterpart and cannot be
    reused: it depends on `get_current_user`, so it 401s before it ever reaches
    a Book. This is the same shape written against the shelf that has no viewer.
    """
    books = Shelf.seen_by_the_public(db).where(Book.id == book_id).outbound_first(load=Loading.PUBLISHED)
    if not books:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Book not found")
    out = books_to_catalogue_out(books, db, shows_location=settings_store.library_mode(db))[0]
    _count_after(db, tallies.Measure.RECORD_VIEW, tallies.SearchDoor.PUBLIC)
    return out


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _count_after(db: DbSession, measure: tallies.Measure, door: tallies.SearchDoor | None = None) -> None:
    """Count one discovery event and commit it, once the answer is built:
    the commit expires the rows the answer reads (DSC1, DSC3, HRS7). A count
    that fails is dropped, never the answer (`tallies.counted`)."""
    dims = tallies.Dims(detail=door.value if door is not None else tallies.NONE_CODE)
    tallies.counted(db, lambda: tallies.count(db, measure, _now(), dims))


@refuses(404)
def availability_switch(db: DbSession) -> None:
    """Refuse the availability route while its own switch is off.

    **Runs after `public_reader`, never instead of it**: the rate limit there
    bounds probing this switch too, and FastAPI runs a router's dependencies
    before a route's. The answer is the gate's own 404, so a stranger cannot
    tell the switch off from a catalogue that is not published.
    """
    if not settings_store.availability_is_shown(db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


@catalogue.get(
    "/books/{book_id}/availability",
    response_model=PublicAvailabilityOut,
    summary="Whether a published record is on the shelf or on loan",
    dependencies=[Depends(availability_switch)],
)
@refuses(404)
def get_public_availability(
    book_id: RowId,
    db: DbSession,
) -> PublicAvailabilityOut:
    """On the shelf or on loan, for the title this record is a copy of.

    **Never a due date, a borrower or when the loan began**: the payload has
    one field and `PublicAvailability` has three values. What a book with
    several copies answers, and why a private copy counts for nothing, is
    `PublicAvailabilityOut`'s docstring.

    404 for every reason `get_public_book` gives one, for the switch off, and
    for a title with no copy the library owns, every public copy withdrawn,
    not owned or unchecked: neither value is true of it, and a 404 says
    nothing a third value would.
    """
    copies = _public_copies_of(db, book_id)
    if not copies:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Book not found")
    answer = PublicAvailabilityOut(status=_availability_of(db, copies))
    _count_after(db, tallies.Measure.AVAILABILITY_ASK)
    return answer


def _availability_of(db: DbSession, copies: list[int]) -> PublicAvailability:
    if _every_copy_reserved(db, copies):
        return PublicAvailability.NOT_FOR_LOAN
    # `unavailable_on` is "is it in" for ids already authorised, and these came
    # off the public shelf. A copy put aside for a pickup reads as on loan:
    # no fourth value (owner, Q105 of ticket 825), so a stranger learns no
    # more than a loan would tell them.
    out = len(unavailable_on(db, copies, _now()))
    return PublicAvailability.ON_SHELF if out < len(copies) else PublicAvailability.ON_LOAN


@catalogue.post(
    "/visits",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Count one visit to the published catalogue",
)
def count_a_visit(request: Request, db: DbSession) -> None:
    """HRS7: a browser opened the public catalogue, a virtual visit (DBS 12.1).

    **The one write a stranger may make here, and it writes a count alone.**
    The page posts it once per load, held in memory, so nothing is stored on
    the reader's device; nothing of the request is kept, the address
    included. Behind the gate and its rate limit like every catalogue route,
    so an unpublished catalogue counts nothing and one address cannot run the
    count up faster than it may read.

    **A post another site's page sent counts nothing** (owner, Q303 A): the
    post is a simple request, so without this any page could add a visit from
    each of its own readers, past every per address limit. A script sending
    no `Sec-Fetch-Site` can still raise the figure, within the limit.
    """
    if _sent_by_another_site(request):
        return
    _count_after(db, tallies.Measure.CATALOGUE_SESSION)


def _sent_by_another_site(request: Request) -> bool:
    """Whether a browser says this request did not come from this origin.

    `Sec-Fetch-Site` is set by the browser and no page can write it. Stricter
    than `routers.reader_apps`, which lets `none` through for a member's own
    typing: a visit is posted by the catalogue's own script, so only
    `same-origin` is one, and a request with no header at all is let through.
    """
    return request.headers.get("sec-fetch-site", "same-origin") != "same-origin"


def _every_copy_reserved(db: DbSession, copies: list[int]) -> bool:
    """Whether every one of these held copies stands on a reserved shelf: `NOT_FOR_LOAN`.

    Through `Shelf.seen_by_the_public` like the copies themselves, asking for
    one copy filed nowhere or on a shelf not marked reserved.
    """
    reserved = select(Collection.id).where(Collection.access == CollectionAccess.RESERVED.value)
    elsewhere = Shelf.seen_by_the_public(db).where(
        Book.id.in_(copies), or_(Book.collection_id.is_(None), Book.collection_id.not_in(reserved))
    )
    return elsewhere.first() is None


def _public_copies_of(db: DbSession, book_id: int) -> list[int]:
    """The ids of the copies of this record's title the library owns, or none.

    **`shelf.held_copies_of`, the rule the station reads for "n of m in"**, so
    the internet and the reading room cannot answer one reader two ways about
    one title (owner, Q32, puts both in front of the same reader). This route
    answers only in library mode, where every copy the library owns counts,
    an ebook and an audiobook file as much as a printed one (owner, Q65), and
    a `not_owned` record, an `unknown` import or a withdrawn copy does not.

    The record is read through `Shelf.seen_by_the_public`, so a private or
    trashed `book_id` gives an empty list: the caller's 404.
    """
    row = Shelf.seen_by_the_public(db).where(Book.id == book_id).select(Book.instance_id).first()
    if row is None:
        return []
    return [copy.id for copy in held_copies_of(db, [row.instance_id])]


# ── The library in numbers (ticket 930) ───────────────────────────────────────


@refuses(404)
def numbers_switch(db: DbSession) -> None:
    """Refuse the numbers routes while their own switch is off, after
    `public_reader` as `availability_switch` is, with the gate's own 404."""
    if not settings_store.numbers_are_published(db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


@catalogue.get(
    "/numbers",
    response_model=PublicNumberYearsOut,
    summary="The closed years the library publishes its totals for",
    dependencies=[Depends(numbers_switch)],
)
@refuses(404)
def list_public_number_years(db: DbSession) -> PublicNumberYearsOut:
    """Every ended year with a return, newest first; never the year in progress."""
    return PublicNumberYearsOut(years=list(yearly_return.closed_years(db, _now())))


@catalogue.get(
    "/numbers/{year}",
    response_model=PublicNumbersOut,
    summary="One closed year's totals from its yearly return",
    dependencies=[Depends(numbers_switch)],
)
@refuses(404)
def get_public_numbers(year: Annotated[int, Path(ge=1, le=9999)], db: DbSession) -> PublicNumbersOut:
    """The year's ISO 2789 core lines as its return files them (`yearly_return.published`).

    **Totals alone**: no title, no patron, no money. 404 for the year in
    progress, a year to come and a year before anything counted, as for the
    switch off.
    """
    lines = yearly_return.published(db, year, _now())
    if lines is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Year not found")
    return PublicNumbersOut(
        year=year,
        lines=[
            PublicNumberOut(
                key=line.key, value=line.value, complete=line.complete, fewer_than=line.fewer_than
            )
            for line in lines
        ],
    )


# ── New on the shelf (ticket 883) ─────────────────────────────────────────────

#: How many titles "new on the shelf" lists: one page of the public grid
#: (`PUBLIC_PAGE_SIZE` in the page's `hooks.ts`), so the list is one screen
#: and a reader who wants more searches the catalogue. Bounded so a request
#: costs what one catalogue page costs, whatever the shelf holds.
NEW_ON_THE_SHELF: Final = 24


@refuses(404)
def new_arrivals_switch(db: DbSession) -> None:
    """Refuse "new on the shelf" while its own switch is off, after
    `public_reader` as `availability_switch` is, with the gate's own 404."""
    if not settings_store.new_arrivals_are_published(db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


@catalogue.get(
    "/new",
    response_model=list[LibraryBookOut],
    response_model_exclude_unset=True,
    summary="The titles most recently added to the published catalogue",
    dependencies=[Depends(new_arrivals_switch)],
)
@refuses(404)
def list_public_new_arrivals(db: DbSession) -> list[LibraryBookOut]:
    """The latest `NEW_ON_THE_SHELF` titles a stranger may read, newest first (owner, Q385).

    **Ordered by `Book.id`, never by `added_at`**: the published id is the
    insert order, which `docs/decisions.md` records as an accepted disclosure.
    The list makes two of its readings cheaper, both accepted there: the top
    row gives `max(id)` in one request, and polling dates each arrival to the
    poll interval. `added_at` stays withheld and `PublicBookSort` stays
    closed. No date is on the payload, which is the catalogue's own `LibraryBookOut`.

    A title once, by the row `one_per_title` chooses for it, as the listing
    has: a later copy of an older title neither repeats nor lifts it. A request
    costs one catalogue page, its discarded count included.
    """
    books, _ = (
        Shelf.seen_by_the_public(db)
        .one_per_title()
        .outbound_page(0, NEW_ON_THE_SHELF, Book.id.desc(), load=Loading.PUBLISHED)
    )
    return books_to_catalogue_out(books, db, shows_location=settings_store.library_mode(db))


# ── Library news (ticket 884) ─────────────────────────────────────────────────


@catalogue.get("/news", response_model=list[PublicNewsItemOut], summary="The library's news, newest first")
def list_public_news(db: DbSession) -> list[PublicNewsItemOut]:
    """Every item an admin wrote, whether or not it shows on the Lectern too;
    no switch of its own, since an empty list is a library with no news."""
    return news_for_readers(db, lectern=False)


#: The OpenURL link in, at the app root because a resolver's target list holds
#: an address rather than an API path. Gated as `catalogue` is, on the router.
resolver = APIRouter(tags=["public"], dependencies=[Depends(public_reader)])


@resolver.get(OPENURL_PATH, include_in_schema=False, response_class=RedirectResponse)
def resolve_openurl(request: Request, db: DbSession) -> RedirectResponse:
    """Send a reader arriving from a link resolver to the published record.

    The referent is read by `openurl.referent`, and its keys are tried most
    specific first: the DOI, then the ISBN, then the title. The first key that
    names a public title decides: one title is a 303 to its record, several a
    303 to the catalogue's search page, and no key naming any is the gate's own
    404, so a private book and a missing one are the same answer.

    **No value reaches the `Location` header as the request sent it.** The record
    is an id, and the search is the ISBN as `isbn.parse` rewrote it or the
    first matching title as stored. Not in the OpenAPI schema: a resolver
    fetches it, this application's client does not.
    """
    target = _openurl_target(db, openurl.referent(request.query_params.multi_items()))
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return RedirectResponse(target, status_code=status.HTTP_303_SEE_OTHER)


def _openurl_target(db: DbSession, referent: openurl.Referent) -> str | None:
    """Where the first key naming a public title sends the reader, or None."""
    for shelf, search in _openurl_keys(db, referent):
        found = shelf.one_per_title().limited(2, *order_for(BookSort.TITLE_ASC))
        if len(found) == 1:
            return f"{PUBLIC_PAGE_PREFIX}/{found[0].id}"
        if found:
            return f"{PUBLIC_PAGE_PREFIX}?q={quote((search or found[0].title)[:SEARCH_MAX], safe='')}"
    return None


def _openurl_keys(db: DbSession, referent: openurl.Referent) -> list[tuple[Shelf, str | None]]:
    """Each key the referent carries as the public shelf it narrows to, most
    specific first, with the search a page of several runs: the canonical ISBN,
    or None for the first match's own title."""
    public = Shelf.seen_by_the_public(db)
    keys: list[tuple[Shelf, str | None]] = []
    doi = as_doi(referent.doi)
    if doi is not None:
        keys.append((public.carrying(BookIdentifierScheme.DOI, doi), None))
    forms = isbn.equivalent_forms(referent.isbn)
    if forms:
        keys.append((public.where(Book.isbn.in_(forms)), forms[0]))
    if referent.title is not None:
        keys.append((public.titled(referent.title), None))
    return keys


@router.get("/robots.txt", include_in_schema=False, response_class=PlainTextResponse)
def robots_txt(db: DbSession) -> PlainTextResponse:
    """What a crawler is told about this deployment.

    Three states, and the middle one is the whole reason this file is generated
    rather than shipped in the build:

    * **Nothing published**: disallow everything. The app is a private
      catalogue and there is no page a crawler should hold.
    * **Published, indexing not allowed**: still disallow everything.
      Publishing a catalogue and inviting a search engine to crawl it are
      different decisions, and the default answer to the second is no. Every
      response carries `X-Robots-Tag: noindex, nofollow` as well, because a
      robots file asks a crawler not to fetch a page and does not stop it
      indexing one it heard about elsewhere.
    * **Published and indexing allowed**: allow the catalogue **pages** and
      nothing else. `PUBLIC_PAGE_PREFIX`, not `PUBLIC_PREFIX`: a crawler indexes
      the HTML, and allowing the JSON while disallowing the two paths the
      catalogue is read at is what the first version of this did.
      Not a bare `Allow: /` either, which would invite a crawler into the signed
      in application, where every path answers 401 and a few thousand requests
      achieve nothing for either side.

    Not in the OpenAPI schema: it is a file a crawler fetches, not an operation
    a client calls, and generating a typed hook for it would be noise.

    Registered on the app **before** the SPA mount, which would otherwise answer
    this from disk if a build ever emitted one. Today none does, so this is the
    only `/robots.txt` there is.
    """
    if not settings_store.public_catalogue_may_be_indexed(db):
        return PlainTextResponse("User-agent: *\nDisallow: /\n")
    return PlainTextResponse(f"User-agent: *\nAllow: {PUBLIC_PAGE_PREFIX}\nDisallow: /\n")


router.include_router(catalogue)
router.include_router(resolver)
