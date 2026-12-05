"""An open access offer for one Book, a member's acceptance of it, and its library link.

`open_access.py` finds the offer and `routers/books.py` answers it; an
admin's run over the library is `routers/open_access.py`'s. Nothing in
an offer is stored until a member accepts it (owner, Q208), and **an
acceptance names which half it takes, never a value**: the server asks again
and stores what Crossref and Unpaywall answered, so a client cannot put a DOI
or a link of its own on a Book through this door.
"""

from pydantic import BaseModel, Field

from open_access import RunState
from schemas.common import RowIdField, UtcDateTime


class OpenCopyOut(BaseModel):
    """Where Unpaywall says the best free legal copy is, in its own words.

    `license`, `host_type` and `version` are Unpaywall's vocabulary, passed on
    so a member can judge the copy before accepting it: `cc-by`, `publisher`
    or `repository`, `publishedVersion` or an earlier one. Any may be None.
    """

    url: str
    license: str | None = None
    host_type: str | None = None
    version: str | None = None


class OpenAccessOfferOut(BaseModel):
    """What Crossref and Unpaywall answer for one Book, and what it already holds.

    **`copy_asked` false means Unpaywall was not asked**, because no admin
    has set the contact address it requires or no DOI was found to ask it
    about, not that there is no free copy.
    """

    #: The Book's DOI: the one it already carries, or the one Crossref
    #: registers for its ISBN. None where neither answers.
    doi: str | None = None
    #: Whether the Book already carries `doi`, so accepting it adds nothing.
    doi_stored: bool = False
    open_copy: OpenCopyOut | None = None
    #: Whether the Book already carries the copy's address as a link.
    link_stored: bool = False
    copy_asked: bool = False


class OpenAccessAcceptIn(BaseModel):
    """Which halves of the offer a member takes: the DOI, the link, or both."""

    doi: bool = False
    link: bool = False


class OpenAccessRunOfferOut(BaseModel):
    """One Book's offer from an admin's run, with what the admin needs to judge it."""

    book_id: int
    title: str
    author: str | None = None
    #: The ISBN the run asked Crossref about.
    isbn: str
    doi: str
    open_copy: OpenCopyOut | None = None
    copy_asked: bool = False


class OpenAccessRunOut(BaseModel):
    """An admin's run over the library: how far it is, and the offers found so far.

    **Held in the server's memory only**: a restart ends the run and drops its
    offers, and there is then no run to show. `offers` lists only the Books
    the asking admin may see, and drops each one once kept.
    """

    state: RunState
    #: How many Books the run asks about: held, with an ISBN, without a DOI.
    total: int
    done: int
    #: Books a service refused to answer for.
    failed: int
    started_at: UtcDateTime
    finished_at: UtcDateTime | None = None
    offers: list[OpenAccessRunOfferOut]


class OpenAccessRunAcceptIn(BaseModel):
    """Which Books of a run to keep the offer for, and which halves of each.

    Ids, never values: what is kept is what the run found for each Book.
    """

    book_ids: list[RowIdField] = Field(min_length=1, max_length=500)
    doi: bool = False
    link: bool = False


class OpenAccessRunAcceptOut(BaseModel):
    """Which of the named Books were written, and which were not.

    `not_kept` is a Book the run holds no offer for, one the admin may not
    see, one whose ISBN changed since it was asked, one already carrying what
    was offered, or one whose description a private copy may not write.
    """

    kept: list[int]
    not_kept: list[int]


class LibraryLinkOut(BaseModel):
    """A Book's "find it at my library" link: an OpenURL to the library's link resolver.

    **None while no admin has set a resolver** (`settings_store.link_resolver_url`),
    and the page then shows no link. Built by `openurl.library_link` from the
    Book's title, ISBN and DOI, which the book page already shows its reader.
    """

    url: str | None = None
