"""Open access copies of a held book: Crossref for its DOI, Unpaywall for a free copy.

Two lookups, each one bounded GET at a host this build ships. `doi_for_isbn`
asks Crossref which book DOI is registered for an ISBN; `best_copy` asks
Unpaywall where the best free legal copy of that DOI is. Neither writes
anything: what they answer is an offer, and a member accepting it is what
stores the DOI as a `book_identifiers` row and the copy as an `OnlineLink`
(owner, Q208). `offer` asks both for one Book; `start` begins an admin's
run of `offer` over many, paced at Crossref's limit and held in this
process only, so a restart ends it.

**Only the ISBN, then the DOI, leave this server**, and the contact address
the caller passes. No title, no member and no Book id, so a lookup tells either
service no more than Google Books enrichment tells Google.

**Measured 2026-12-01**, which is what the refusals below are shaped on:
Crossref's public pool answers one request a second with one in flight, and
Unpaywall refuses a request with no address, or with an `example.com` one,
as 422.
"""

import asyncio
import contextlib
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Final

import httpx

import fetch
import logs
from bibliographic import as_doi
from catalogue import Link
from isbn import parse as parse_isbn

logger = logging.getLogger("endpaper.open_access")

_CROSSREF_WORKS: Final = "https://api.crossref.org/works"
_UNPAYWALL: Final = "https://api.unpaywall.org/v2/"

#: Crossref's types for a whole book. **Without them an ISBN answers with its
#: chapters**: a chapter carries its book's ISBN, and one Open Book Publishers
#: ISBN measured 13 `book-chapter` works and the book itself only under this
#: filter. Several `type:` filters are ORed by Crossref.
_BOOK_TYPES: Final = ("book", "monograph", "edited-book")

#: Two rows, because the only question is whether there is exactly one. A
#: number, not the string `"2"`: that constant is MARC's ambiguous subfield code,
#: and `TestOneReaderPerAmbiguousSubfield` counts every one in the backend.
_ROWS: Final = 2


class OpenAccessError(Exception):
    """A service would not answer, as opposed to answering that it has nothing."""


@dataclass(frozen=True, slots=True)
class OpenCopy:
    """Where Unpaywall says the best free legal copy of a DOI is.

    `url` has passed `catalogue.Link.of`, so an `OnlineLink` row can hold it:
    the rule every link this app renders meets, and the column's byte bound.
    The other three are Unpaywall's own words, kept so a member
    can judge the offer: a licence such as `cc-by`, `publisher` or
    `repository`, and `publishedVersion` or an earlier one.
    """

    url: str
    license: str | None
    host_type: str | None
    version: str | None


async def doi_for_isbn(isbn: str, *, mailto: str = "") -> str | None:
    """The one book DOI Crossref registers for `isbn`, or None.

    **None for several as well as for none.** Two book DOIs on one ISBN are a
    set and its volume, or a misfiled record, and a DOI picked from them would
    be stored as a claim about this Book. `mailto` moves the request into
    Crossref's polite pool; it is sent only when the caller has one.
    """
    canonical = parse_isbn(isbn)
    if canonical is None:
        return None
    response = await _get("Crossref", _CROSSREF_WORKS, _works_query(canonical, mailto))
    _refuse("Crossref", response.status_code)
    dois = _book_dois(_object("Crossref", response))
    if len(dois) > 1:
        logger.info(
            "Crossref registers %d book DOIs for ISBN %s; offering none",
            len(dois),
            canonical,
            extra=logs.event("open_access_doi.withheld", isbn=canonical, count=len(dois)),
        )
    return dois[0] if len(dois) == 1 else None


async def best_copy(doi: str, email: str) -> OpenCopy | None:
    """Unpaywall's best free legal copy of `doi`, or None where it knows of none.

    **`email` is required by Unpaywall**, which refuses a call without one, so
    a blank one is refused here before anything leaves. A DOI Unpaywall does not
    know is a 404 and means no copy, not a failure.

    **`ValueError` for a `doi` that fails `as_doi`**, not `OpenAccessError`:
    the caller passes a stored DOI or one `doi_for_isbn` answered, so anything
    else is a caller's bug rather than a service declining.
    """
    stored = as_doi(doi)
    if stored is None:
        raise ValueError("Not a DOI this application stores")
    if not email.strip():
        raise OpenAccessError("Unpaywall needs a contact address, and none is set.")
    response = await _get("Unpaywall", _UNPAYWALL + stored, {"email": email.strip()})
    if response.status_code == 404:
        return None
    if response.status_code == 422:
        raise OpenAccessError("Unpaywall refused the contact address. An admin sets a real one.")
    _refuse("Unpaywall", response.status_code)
    return _open_copy(_object("Unpaywall", response))


@dataclass(frozen=True, slots=True)
class Offer:
    """What the two lookups answer for one Book: its DOI, its copy, and whether Unpaywall was asked.

    `copy_asked` false means Unpaywall was not asked, for want of a contact
    address or of a DOI to ask it about, not that there is no free copy.
    """

    doi: str | None
    copy: OpenCopy | None
    copy_asked: bool


async def offer(isbn: str, stored_doi: str | None, email: str) -> Offer:
    """The offer for a Book with `isbn` carrying `stored_doi`: the one lookup path.

    **The stored DOI before the ISBN**, so a Book carrying one never asks
    Crossref; Unpaywall only where there is a DOI and a contact address. A
    member's offer and an admin's run both ask through here.
    """
    doi = stored_doi or await doi_for_isbn(isbn, mailto=email)
    copy = await best_copy(doi, email) if doi and email else None
    return Offer(doi=doi, copy=copy, copy_asked=bool(doi and email))


async def _get(service: str, url: str, params: dict[str, str]) -> fetch.Fetched:
    """One bounded GET at a shipped host, a transport failure said as `OpenAccessError`.

    **The parameters never reach the log**: Unpaywall's carry the admin's
    contact address.
    """
    try:
        return await fetch.get_once(url, params=params, door=fetch.Door.SHIPPED)
    except httpx.HTTPError as failure:
        logger.warning(
            "%s could not be reached: %s",
            service,
            type(failure).__name__,
            extra=logs.event(
                "open_access.lookup_failed", service=service, replied=False, error_type=type(failure).__name__
            ),
        )
        raise OpenAccessError(f"{service} could not be reached. Try again later.") from failure


def _works_query(isbn: str, mailto: str) -> dict[str, str]:
    """Crossref's query for the book works carrying `isbn`, smallest answer first."""
    filters = ",".join([f"isbn:{isbn}", *(f"type:{kind}" for kind in _BOOK_TYPES)])
    query = {"filter": filters, "rows": str(_ROWS), "select": "DOI,type"}
    if mailto.strip():
        query["mailto"] = mailto.strip()
    return query


def _book_dois(payload: dict[str, Any]) -> list[str]:
    """The distinct DOIs a Crossref works list carries, in its order.

    A row whose DOI fails `as_doi` is dropped, not repaired: what this
    returns may be stored.
    """
    message = payload.get("message")
    items = message.get("items") if isinstance(message, dict) else None
    found: list[str] = []
    for item in items if isinstance(items, list) else []:
        doi = as_doi(item.get("DOI")) if isinstance(item, dict) else None
        if doi is not None and doi not in found:
            found.append(doi)
    return found


def _open_copy(payload: dict[str, Any]) -> OpenCopy | None:
    """The best open location of an Unpaywall record, where it has one this app may link."""
    location = payload.get("best_oa_location")
    if payload.get("is_oa") is not True or not isinstance(location, dict):
        return None
    url = location.get("url")
    # Not `web_link` alone: a URL past `ONLINE_LINK_URL_MAX_BYTES` is an offer
    # the accept fails to store, an IntegrityError rather than a refusal.
    linked = Link.of(url, None, None) if isinstance(url, str) else None
    if linked is None:
        return None
    return OpenCopy(
        url=linked.url,
        license=_word(location.get("license")),
        host_type=_word(location.get("host_type")),
        version=_word(location.get("version")),
    )


#: The longest of Unpaywall's own words this keeps. Its vocabulary is short
#: (`cc-by-nc-nd`, `publishedVersion`); anything longer is not one of them.
_WORD_MAX: Final = 40


def _word(value: object) -> str | None:
    """One of Unpaywall's short vocabulary words, or None for anything else."""
    if isinstance(value, str) and 0 < len(value) <= _WORD_MAX and value.isprintable():
        return value
    return None


def _refuse(service: str, status_code: int) -> None:
    """Raise for a status this module cannot use. Returns on 200."""
    if status_code == 429:
        raise OpenAccessError(f"{service} is rate limiting this server. Try again later.")
    if status_code != 200:
        logger.error(
            "%s returned %s",
            service,
            status_code,
            extra=logs.event("open_access.lookup_failed", service=service, replied=True, status=status_code),
        )
        raise OpenAccessError(f"{service} is not responding. Try again later.")


def _object(service: str, response: fetch.Fetched) -> dict[str, Any]:
    """The body as a JSON object, refusing anything else, as `google_books._object` does."""
    try:
        payload = response.json()
    except ValueError as failure:
        raise OpenAccessError(f"{service} answered with something unreadable.") from failure
    if not isinstance(payload, dict):
        raise OpenAccessError(f"{service} answered with something unreadable.")
    return payload


# ── A run over many Books ─────────────────────────────────────────────────────

#: Seconds between one Book's lookup and the next. **Crossref's limit for a
#: works query**: measured 2026-12-01, its public pool answers
#: `x-rate-limit-limit: 1` over a one second interval with one request in
#: flight. A run asks Crossref once a Book at most, so this is the pace, and
#: Unpaywall's 100,000 a day is far above it.
PACE_SECONDS: Final = 1.0

#: Failures one after another that end a run: a service refusing every Book
#: (rate limiting, an outage, a refused contact address) is not worth asking
#: thousands more times at a second each.
FAILURES_THAT_END_A_RUN: Final = 5


class RunState(StrEnum):
    """Where an admin's run over the library stands."""

    RUNNING = "running"
    #: Asked to stop; it stops before its next Book.
    STOPPING = "stopping"
    FINISHED = "finished"
    STOPPED = "stopped"
    #: Ended by `FAILURES_THAT_END_A_RUN`, or by a fault in the run itself.
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class Found:
    """One Book's offer held by a run, with the ISBN it was asked for."""

    book_id: int
    isbn: str
    offer: Offer


@dataclass(slots=True)
class Run:
    """One admin's run: the Books it asks about, how far it is, and the offers found.

    **Held in this process only, never stored**: an offer is never a row until
    it is accepted (owner, Q208). So **a restart ends the run and drops its
    offers**, and the admin starts it again; the image runs one worker, so
    there is one run for the whole server (`main._warn_of_several_workers`).

    **Two threads touch it.** The task on the event loop writes the counts,
    the state and `found`; the poll and the accept, plain handlers, read it
    and pop from `found` on a worker thread. So a reader copies `found` in
    one call before walking it, and nothing but `found` is written off the
    loop.
    """

    #: `(book_id, isbn)` in the order asked. Not `books`, which names the
    #: relationship into `Book` the Shelf guard reads every statement for.
    to_ask: list[tuple[int, str]]
    #: The library's Unpaywall contact, `settings_store.open_access_email`.
    #: Not `email`, the field the house rules hold to a member's address,
    #: and a name that guard cannot see: so no response model carries it.
    contact: str
    started_at: datetime
    state: RunState = RunState.RUNNING
    done: int = 0
    failed: int = 0
    failed_in_a_row: int = 0
    finished_at: datetime | None = None
    found: dict[int, Found] = field(default_factory=dict)
    task: asyncio.Task[None] | None = None
    #: Set by `stop`, so a run waiting out its pace stops at once rather than
    #: a second later. **Set on the event loop only**: an `asyncio.Event` is
    #: not safe from a worker thread, so the stop route is `async`.
    wake: asyncio.Event = field(default_factory=asyncio.Event)


class RunBusy(Exception):
    """A run was asked for while another runs."""


_current: Run | None = None


def current() -> Run | None:
    """The run in hand, finished or not, or None since this process started."""
    return _current


def start(books: list[tuple[int, str]], email: str) -> Run:
    """Start a run over `books`, each `(book_id, isbn)`, in the background.

    **One at a time**: `RunBusy` while one runs or stops. A finished run's
    offers are dropped by the next, which asks again anyway.
    """
    global _current
    if _current is not None and _current.state in (RunState.RUNNING, RunState.STOPPING):
        raise RunBusy
    run = Run(to_ask=books, contact=email, started_at=_now())
    run.task = asyncio.create_task(_drive(run))
    _current = run
    return run


def stop() -> Run | None:
    """Ask the run in hand to stop before its next Book. A run not running is left alone."""
    if _current is not None and _current.state is RunState.RUNNING:
        _current.state = RunState.STOPPING
        _current.wake.set()
    return _current


def accepted(book_id: int) -> None:
    """Drop a Book's offer once it is kept, so the run lists only what is left to review."""
    if _current is not None:
        _current.found.pop(book_id, None)


async def settled() -> None:
    """Wait for the run in hand to end. For a test, which cannot sleep on the pace."""
    if _current is not None and _current.task is not None:
        await _current.task


async def shut_down() -> None:
    """Cancel the run in hand and forget it, as a restart would. The app's lifespan calls this."""
    global _current
    task = None if _current is None else _current.task
    _current = None
    if task is not None and not task.done():
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


async def _drive(run: Run) -> None:
    """Ask about each Book in turn at `PACE_SECONDS`, until done, stopped or failing.

    **A fault in the run itself ends it as failed** rather than leaving it
    saying running forever, since nobody awaits this task.

    **Its records carry a job of their own**, not the request that started it, which has
    ended long before the run does.
    """
    with logs.job("open_access.run"):
        try:
            await _walk(run)
        except Exception:
            logger.exception(
                "The open access run failed",
                extra=logs.event(
                    "open_access_run.failed", done=run.done, failed=run.failed, books=len(run.to_ask)
                ),
            )
            run.state = RunState.FAILED
    run.finished_at = _now()


async def _walk(run: Run) -> None:
    """The loop of `_drive`: the state it ends in is set here."""
    for book_id, isbn in run.to_ask:
        if run.state is RunState.STOPPING:
            run.state = RunState.STOPPED
            return
        await _ask(run, book_id, isbn)
        if run.failed_in_a_row >= FAILURES_THAT_END_A_RUN:
            run.state = RunState.FAILED
            return
        await _pause(run)
    run.state = RunState.STOPPED if run.state is RunState.STOPPING else RunState.FINISHED


async def _ask(run: Run, book_id: int, isbn: str) -> None:
    """One Book's offer, held where it found a DOI; a service's refusal counted, not raised."""
    try:
        answer = await offer(isbn, None, run.contact)
    except OpenAccessError:
        run.failed += 1
        run.failed_in_a_row += 1
    else:
        run.failed_in_a_row = 0
        _hold(run, book_id, isbn, answer)
    run.done += 1


async def _pause(run: Run) -> None:
    """Wait `PACE_SECONDS`, or less where the run is asked to stop."""
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(run.wake.wait(), PACE_SECONDS)


def _hold(run: Run, book_id: int, isbn: str, answer: Offer) -> None:
    """Keep an offer that has something to accept: a DOI at least."""
    if answer.doi is not None:
        run.found[book_id] = Found(book_id=book_id, isbn=isbn, offer=answer)


def _now() -> datetime:
    """Now, aware in UTC: a run is never stored, so no naive column frame applies."""
    return datetime.now(UTC)
