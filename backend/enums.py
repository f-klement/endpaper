"""Closed value sets shared by the ORM, the schemas and the query parameters.

These are `StrEnum`, so they compare equal to their string value and store as
plain text in SQLite, so existing rows keep working untouched. The point of
declaring them is what happens downstream: FastAPI emits them into the OpenAPI
schema as enumerations, which is what lets the generated TypeScript client have
union types like `"unread" | "reading" | "read"` instead of `string`.
"""

import logging
import re
from enum import StrEnum
from typing import Final, overload

from logvalues import clipped

logger = logging.getLogger("endpaper.enums")


class ReadStatus(StrEnum):
    """A member's own progress through a book. Stored in `user_books.status`.

    WANT_TO_READ is deliberately distinct from UNREAD: "on the shelf, not
    started" and "I intend to read this" are different statements, and
    Goodreads exports carry the distinction (its `to-read` shelf), so
    collapsing them would lose information on import.

    DID_NOT_FINISH is started, not finished, and not going to be. Named for
    what the two apps that ship it call it rather than for the act: Openreads'
    fourth list is "books you didn't finish" and BookLogr's is "Did not
    finish". Neither calls it "abandoned", and matching them costs nothing
    while a third spelling of the same shelf costs a reader a moment every
    time. The importers accept `abandoned`, `dnf` and the German for both, so
    nothing turns on the stored spelling.

    **It is not a kind of READ**, and every query that counts finished books
    tests `finished_at`, which `_stamp_reading_dates` clears for it. A book
    somebody gave up on must never appear in "books finished this year".

    No migration: the column is a plain string, so a new member needs no DDL.
    """

    UNREAD = "unread"
    WANT_TO_READ = "want_to_read"
    READING = "reading"
    READ = "read"
    DID_NOT_FINISH = "did_not_finish"


class OwnershipStatus(StrEnum):
    """Whether a book is physically on the shelf.

    Deliberately separate from ReadStatus, which is about a person, not an
    object. "I have read this" and "we own a copy of this" are independent
    claims: a library borrowing is read but not owned, and an unread gift is
    owned but not read. Conflating them is what makes an imported reading
    history look like a catalogue of possessions.

    UNKNOWN exists because a Goodreads export cannot answer the question at
    all. Defaulting those rows to OWNED would assert something nobody checked;
    defaulting them to NOT_OWNED would be an equally unfounded guess. So they
    arrive unverified and wait to be confirmed.

    WITHDRAWN is a copy the library held and has taken out of stock. It is no
    longer on the shelf, so it is not lent and not expected at a stocktake,
    but unlike NOT_OWNED it was once here, and its record says so.

    LOST is a copy that left the shelf without the library choosing it: a loan
    declared lost, or a copy a stocktake could not find (ticket 844, owner
    Q182). Every reader of WITHDRAWN reads it the same way, except that a desk
    return resolves it, since a lost copy may come back. Only `lending.lose`
    and `lending.find` set or clear it, for the declare, mark and found verbs;
    a plain ownership edit refuses it either way.

    LICENSED is a vendor's record the library licenses rather than holds: an
    ebook of a record set (ticket 896, owner Q209 and Q325). It is no copy, so
    it is never lent, counted, labelled or expected at a stocktake. A Book is
    licensed exactly when it belongs to a set (`ck_books_licensed_is_a_sets`),
    so only a set's load sets it, and every ownership edit refuses it both ways.
    Not `RightsBasis.LICENSED`, a file the library holds and may lend: the same
    word for the opposite answer (GLOSSARY.md, *Licensed ebook*).
    """

    OWNED = "owned"
    NOT_OWNED = "not_owned"
    UNKNOWN = "unknown"
    WITHDRAWN = "withdrawn"
    LOST = "lost"
    LICENSED = "licensed"


class WithdrawalReason(StrEnum):
    """Why a copy was taken out of stock, where somebody said.

    WORN is wear past use; DAMAGED is harm beyond repair; OUTDATED is content
    the library no longer stands behind; DUPLICATE is a copy surplus to need;
    LOST is a copy that cannot be found and is written off.
    """

    WORN = "worn"
    DAMAGED = "damaged"
    OUTDATED = "outdated"
    DUPLICATE = "duplicate"
    LOST = "lost"
    OTHER = "other"


class Acquisition(StrEnum):
    """How this copy came to the library.

    DEPOSIT is a copy lent to the library and still its depositor's;
    EXCHANGED is one swapped for another the library gave away.
    """

    BOUGHT = "bought"
    DONATED = "donated"
    EXCHANGED = "exchanged"
    DEPOSIT = "deposit"
    OTHER = "other"


# **This docstring is the API's own description of the type.** FastAPI copies it
# into `frontend/openapi.json`, which is served at `/openapi.json` and mirrored
# into the generated TypeScript client, so what belongs in it is what a reader
# of the API needs. Where a maintenance note has to live beside the values, it
# goes in a comment like this one, which stops at the file.
#
# No migration is needed for a new value: the column is a plain `String(20)`
# with no check constraint, so the closed set is enforced here and in the schema
# rather than in the database. That is checked against the database a deployment
# has rather than against this comment, by
# `tests/test_schema.py::TestTheBookFormatColumnOnAMigratedDatabase`, which
# migrates to head, reads the constraints off the built table and then stores
# every member. A revision that constrained the column fails there rather than
# at a member's import.
class BookFormat(StrEnum):
    """What kind of object the copy is.

    Separate from everything else because "do we own this" has a different
    answer per format: a library can hold the audiobook and not the paperback,
    and a reader looking for something to take on a train cares which. Reviews
    of every competitor in this space ask for it by name, usually as "where is
    audiobook".

    OTHER exists so the list can stay short. A boxed set, a magazine or a
    pamphlet is a real thing on a real shelf and does not need its own value.

    **What a sixth value has to have is a file container of its own**, and that
    is a harder test than how common the thing is or than what an importer's
    vocabulary can be taught: a table of spellings is one line to extend, and a
    container has to exist in the world. COMIC has `.cbz`, which is written for
    comics and for nothing else, so a comic files itself. A magazine has no such
    container, so a MAGAZINE member could only ever be typed, and a value only a
    person can distinguish is what OTHER already holds.

    **HARDCOVER, PAPERBACK, EBOOK and AUDIOBOOK predate that test**, and they
    are the axis this enum was made for: what a copy physically is. Nothing here
    is arguing they would pass it.

    COMIC is the umbrella over a single issue and a collected volume, and it
    does not separate them, because the metadata a comic carries does not
    either. `frontend/src/lib/cbz.ts` states what a file says about which of the
    two it is, and what it does not.
    """

    HARDCOVER = "hardcover"
    PAPERBACK = "paperback"
    EBOOK = "ebook"
    AUDIOBOOK = "audiobook"
    COMIC = "comic"
    OTHER = "other"


class BookCondition(StrEnum):
    """The state of this particular copy.

    A deliberately coarse scale. Collectors use finer ones (near fine, very
    good plus) and nobody else can apply them consistently, so a library
    would end up with five spellings of "a bit battered".

    EX_LIBRARY is not a point on the scale: it is a fact about provenance that
    changes what a copy is worth and what it looks like, and it is the one
    category people actually recognise.

    DAMAGED is not a point on the scale either: it says the copy needs repair
    or replacing, which a grade of wear does not.
    """

    NEW = "new"
    GOOD = "good"
    FAIR = "fair"
    POOR = "poor"
    EX_LIBRARY = "ex_library"
    DAMAGED = "damaged"


class LendingWillingness(StrEnum):
    """Whether the library is prepared to lend this copy out.

    **Not the same question as a loan, and not the same as `ownership`.** A
    loan is a fact about right now, `ownership` is a fact about the shelf, and
    this is a standing intention that survives both: a book can be marked
    happy to lend while it is out, and a book nobody will ever lend is still
    owned. Storing it on the loan instead would mean the answer only existed
    while the book was somewhere else.

    IN_USE is the one that would otherwise be missing, and it is the reason
    this is three values rather than a boolean. "Ask me later" is a real
    answer, distinct from "no": the copy is spoken for at the moment and the
    person asking should come back, which a yes/no field cannot say.

    NEVER is a rule, not a state. It is what a signed first edition or a copy
    somebody was given gets, and nothing about the shelf can change it.

    Nullable on the column rather than defaulted to HAPPY: an unanswered
    question is not an answer, and a guess written into every imported book at
    once is worse than a blank, because nobody re-checks a field that looks
    filled in. Same reasoning as `BookFormat`.
    """

    #: Wanted by its owner at the moment. Not a refusal.
    IN_USE = "in_use"
    #: Not lent, as a matter of principle.
    NEVER = "never"
    #: Offered freely.
    HAPPY = "happy"


class FeePer(StrEnum):
    """What an overdue rule charges `amount_minor` per: a late day, or a
    started week of charged days. Constrained by `ck_fee_rules_per`."""

    DAY = "day"
    WEEK = "week"


class FeeKind(StrEnum):
    """What one fee is for: a late loan, frozen at a return or a renewal, a
    charge an admin writes by hand with a reason, the yearly card fee,
    charged from its rule at the counter, or a lost loan's replacement and
    processing fees, charged at its declare (ticket 844). Constrained by
    `ck_fees_kind`, and each kind's columns by `ck_fees_kind_columns`."""

    OVERDUE = "overdue"
    MANUAL = "manual"
    CARD_FEE = "card_fee"
    REPLACEMENT = "replacement"
    PROCESSING = "processing"


class ReplacementSource(StrEnum):
    """Where a replacement fee's amount came from, so the record can say: the
    copy's purchase price, the library's default amount, or an amount an admin
    typed at the declare. Constrained by `ck_fees_replacement_source`."""

    PRICE = "price"
    DEFAULT = "default"
    TYPED = "typed"


class SettlementKind(StrEnum):
    """How one part of one fee was settled: paid on a receipt, waived by an
    admin with a reason, written off when the patron was erased, or cancelled
    when a lost copy was found, for what was left of its replacement fee
    (ticket 844). Constrained by `ck_fee_settlements_kind`, and each kind's
    columns by `ck_fee_settlements_kind_columns`."""

    PAYMENT = "payment"
    WAIVER = "waiver"
    WRITE_OFF = "write_off"
    FOUND = "found"


class PaymentMethod(StrEnum):
    """How a patron paid, or was given money back, as a receipt or a refund states it.
    Constrained by `ck_receipts_method` and `ck_refunds_method`."""

    CASH = "cash"
    CARD = "card"
    TRANSFER = "transfer"
    OTHER = "other"


class FeeLogEvent(StrEnum):
    """What one line of the fee log records (`fees.log`). Never stored: each
    is read off the ledger row or rule that says it."""

    PAYMENT = "payment"
    VOID = "void"
    WAIVER = "waiver"
    WRITE_OFF = "write_off"
    CHARGE = "charge"
    RULE_SET = "rule_set"
    RULE_ENDED = "rule_ended"
    CARD_FEE = "card_fee"
    CARD_RULE_SET = "card_rule_set"
    CARD_RULE_ENDED = "card_rule_ended"
    LOST_CHARGE = "lost_charge"
    FOUND = "found"
    REFUND = "refund"
    REFUND_VOID = "refund_void"


class CollectionAccess(StrEnum):
    """How the library handles every copy filed in one collection.

    **A mark on the shelf, not `LendingWillingness`.** That one is a standing
    intention per copy; this is the library's rule for a whole shelf, and every
    copy filed there later follows it. Only an admin sets it
    (`routers/collections.set_collection_access`). `reserved`, `approval`
    and `reading_room` are handling marks and hide nothing; `restricted` is a
    secret, as its own comment says.

    **Closed, and constrained by `ck_collections_access`**, like
    `OwnershipStatus`: a stray value degrading to a default would silently
    relax the shelf's rule. A member here costs a revision rebuilding
    `collections`, a small table.
    """

    #: As every collection was before the mark existed.
    OPEN = "open"
    #: Seen by every member and not lent in the ordinary course: reference,
    #: display, closed stacks. A member's lend is refused once, as a copy marked
    #: never lent is; a station's desk refuses it outright.
    RESERVED = "reserved"
    #: Seen by admins only, and never by the public: the library's own private
    #: shelf (owner, Q14 of ticket 824). **The one value that is a privacy
    #: boundary**, read by `models.visible_to`, `models.in_trash_for` and
    #: `shelf._public_criteria` as an arm beside `is_private`; neither arm reads
    #: the other, so an admin's own private copy here is still that admin's
    #: alone. Never lent. Only an admin files a copy in or out, which holds
    #: because nobody else may see a copy filed in it or be told the collection
    #: exists (`shelving.Shelving`), save by the 409 a create under its name
    #: answers.
    RESTRICTED = "restricted"
    #: Seen by every member and lent only with an admin's say (owner, Q18 and
    #: Q71 of ticket 824). An admin lends it as any copy; a member's lend files
    #: a `models.LoanRequest` an admin approves, and a station's desk refuses
    #: it outright (`lending.needs_approval`). Hides nothing, as `reserved`
    #: hides nothing.
    APPROVAL = "approval"
    #: Seen by every member and lent for the day inside the building, by any
    #: door, a station included (owner, Q195 of ticket 848): due at the day's
    #: closing (`circulation.reading_room_due`), never renewed, and marked on
    #: the loan (`models.Loan.in_building`). Hides nothing.
    READING_ROOM = "reading_room"


class AccessStatus(StrEnum):
    """Where one request for access to a digital copy stands.

    Never stored: `models.AccessRequest` keeps who decided and when, and this
    is read off those columns, so the two cannot disagree.
    """

    PENDING = "pending"
    GRANTED = "granted"
    DECLINED = "declined"


class LoanRequestStatus(StrEnum):
    """Where one request to lend a copy on an approval shelf stands (`models.LoanRequest`).

    Stored, unlike `AccessStatus`, because two of the four are closed by
    different people for different reasons: the requester cancels, an admin
    declines. Constrained by `ck_loan_requests_status`.
    """

    PENDING = "pending"
    #: An admin approved it: a pickup put the copy aside for the borrower
    #: then (`models.Pickup`), and the loan issues at its collection. One
    #: approved before that issued its loan at once and names no pickup.
    APPROVED = "approved"
    DECLINED = "declined"
    #: Withdrawn by the member who asked.
    CANCELLED = "cancelled"


class PickupState(StrEnum):
    """Where one copy put aside for one borrower stands (`models.Pickup`).

    Stored, since different people close a pickup for different reasons.
    **The first three are live**: the copy reads as out and a second pickup of
    it is refused by `uq_pickups_one_live_per_book`. A `ready` row past its
    `expires_at` reads as lapsed before anything stores it
    (`lending.unavailable_on`). Constrained by `ck_pickups_state`.
    """

    #: Filed, waiting for somebody to walk to the shelf.
    REQUESTED = "requested"
    #: A member is fetching it (owner, Q101), so two never walk to one shelf.
    FETCHING = "fetching"
    #: On the counter until `expires_at`.
    READY = "ready"
    #: The borrower took it, and `loan_id` is the loan that issued.
    COLLECTED = "collected"
    CANCELLED = "cancelled"
    #: Ready and not collected by `expires_at`.
    LAPSED = "lapsed"
    #: The fetcher did not find the copy on its shelf (Q102). Kept apart from
    #: `cancelled` so a stocktake can read which copies a fetcher missed.
    NOT_FOUND = "not_found"


#: The states that hold a copy, in `PickupState`'s order.
LIVE_PICKUP_STATES: Final = (PickupState.REQUESTED, PickupState.FETCHING, PickupState.READY)


class PickupSource(StrEnum):
    """Which door filed a pickup (`models.Pickup`). Constrained by `ck_pickups_source`."""

    #: A card typed at a Lectern.
    LECTERN = "lectern"
    #: An admin approved a `LoanRequest`; `loan_request_id` names it.
    APPROVAL = "approval"
    #: A member at the desk, for a patron on the phone.
    DESK = "desk"
    #: A signed in patron, at home or at a Lectern (`circulation.may_file`).
    PATRON = "patron"
    #: A copy came in for the first in a title's queue (`models.Hold`); the
    #: hold names this row.
    HOLD = "hold"


class HoldState(StrEnum):
    """Where one patron's place in a title's queue stands (`models.Hold`, ticket 843).

    **Only `waiting` holds a place**; the rest are closed and carry
    `closed_at`. A waiting row past its `not_wanted_after` date reads as
    expired before anything stores it (`lending.store_expiries`), as a ready
    pickup past its date reads lapsed. Constrained by `ck_holds_state`.
    """

    WAITING = "waiting"
    #: A copy came in and a pickup was filed for it; `pickup_id` names it,
    #: and the rest is the pickup's.
    FILLED = "filled"
    #: The patron or the desk ended it.
    CANCELLED = "cancelled"
    #: Its `not_wanted_after` date passed while it waited (owner, Q204).
    EXPIRED = "expired"


class InboxTab(StrEnum):
    """Which list of the fetch inbox a pickup stands on (`lending.inbox`, Q104)."""

    #: Requested or being fetched: a member walks to the shelf.
    TO_FETCH = "to_fetch"
    #: Ready, and its date not passed.
    ON_THE_COUNTER = "on_the_counter"
    #: Reached the counter, then lapsed or was cancelled, and not yet shelved.
    TO_PUT_BACK = "to_put_back"


class InboxSort(StrEnum):
    """The order a fetch inbox list is read in."""

    #: Collection, then location, then the copy: the walk along the shelves.
    SHELF = "shelf"
    #: Surname, then given names, then when it was asked for: the counter's order.
    SURNAME = "surname"


class HoldSource(StrEnum):
    """Which door placed a hold (`models.Hold`). Constrained by `ck_holds_source`."""

    #: The patron, signed in at home or at a Lectern (Q51).
    PATRON = "patron"
    #: A card typed at a Lectern (Q131).
    LECTERN = "lectern"
    #: A member or an admin at the desk, for a patron.
    DESK = "desk"


class RefusedRequestReason(StrEnum):
    """Why a card typed at a Lectern filed nothing (`models.RefusedRequest`, Q291).

    `circulation.FilingRefusal`, one member each, so the holder's list says
    what the signed in request's 409 would have said. Constrained by
    `ck_refused_requests_reason`.
    """

    CARD_EXPIRED = "card_expired"
    PATRON_BLOCKED = "patron_blocked"
    FEE_BLOCKED = "fee_blocked"
    ALREADY_HAS_IT = "already_has_it"
    REQUEST_LIMIT = "request_limit"
    ALREADY_REQUESTED = "already_requested"
    NOT_HOLDABLE = "not_holdable"
    NO_COPY_IN = "no_copy_in"


class SuggestionState(StrEnum):
    """Where a patron's suggestion that the library buy a title stands (ticket 879, Q401).

    Staff set the last three from any of the four, so a mistaken decline is put
    right by setting another; the patron reads the state on their account.
    Constrained by `ck_purchase_suggestions_state`.
    """

    #: Sent by the patron, and nobody has decided yet.
    SUGGESTED = "suggested"
    #: Staff mean to buy it and have not ordered it yet; still on their list.
    ACCEPTED = "accepted"
    #: Ordered from a supplier, not yet arrived; off staff's list.
    ORDERED = "ordered"
    #: Staff will not buy it; off staff's list.
    DECLINED = "declined"


class RightsBasis(StrEnum):
    """Why a library may lend one file it holds: the four answers the law leaves.

    In the EU a file has no first sale, so buying one gives no right to lend it,
    and Germany has no statutory e lending right. What remains is a work nobody
    holds rights in, one whose licence is open, the library's own work, and a
    file whose licence permits lending. Each is attested by the admin who sets
    it; `digital_copies` derives how many may borrow at once from it.

    LICENSED is not `OwnershipStatus.LICENSED`, a vendor's record that is never
    lent: the same word for the opposite answer (GLOSSARY.md, *Licensed ebook*).
    """

    PUBLIC_DOMAIN = "public_domain"
    #: Carries the licence's SPDX id, since its terms are what the loan keeps.
    OPEN_LICENCE = "open_licence"
    OWN_WORK = "own_work"
    #: Permitted by its licence: one loan per copy the licence grants.
    LICENSED = "licensed"


class DigitalLoanStatus(StrEnum):
    """Where one loan of a file stands.

    Never stored: read off `given_back_at` and `ends_at` against the clock, so a
    loan expires at its end with nothing run to expire it.
    """

    ACTIVE = "active"
    RETURNED = "returned"
    EXPIRED = "expired"


class TagCategory(StrEnum):
    """The groups tags are presented in throughout the UI.

    The first three are the curated vocabulary, seeded at boot and the same in
    every deployment. CUSTOM is everything a library invents for itself.

    Keeping them apart, rather than making every tag free-form as Jelu and
    Openreads do, is deliberate: the curated list is what makes the tag picker
    useful on the first day, before anybody has typed anything. What was wrong
    was having no way past it.
    """

    TYPE = "type"
    GENRE = "genre"
    AGE = "age"
    CUSTOM = "custom"


class TagKey(StrEnum):
    """The stable identity of a seeded tag, independent of what it is called.

    A predefined tag is shown in the member's language, and the row a
    translation belongs to is found through this, never by matching the name.
    Matching the name is the bug migration `95b6a61d6668` exists to fix,
    repeated at display time: it breaks the moment a household renames a tag.

    Only seeded rows carry one. `tags.key` is nullable and a tag the library
    invented has none, so it is shown as typed, and so is a seeded row somebody
    has renamed: the migration sets a key only where the name still matches the
    English seed name exactly, and a row without one has stopped tracking the
    curated vocabulary.

    **A member is exactly the value of the key**, not derived from the name.
    The English name can be corrected without every German library's tags
    silently changing which translation they get.

    Declared as an enum rather than left a plain string for one downstream
    reason: FastAPI emits it into the OpenAPI schema, Orval generates a union
    from it, and `frontend/src/i18n/tagNames.ts` types its German table as
    `Record<TagKey, string>`. A tag added to `PREDEFINED_TAGS` with no German
    name is then a failed frontend build rather than an English word in a
    German picker, which is the property `de.ts` has and the reason it is typed
    against `en.ts`.

    Every member appears in `PREDEFINED_TAGS` exactly once and every entry
    there names one of these:
    `tests/test_main.py::TestTheSeededVocabularyIsKeyed` pins both directions.
    """

    FICTION = "fiction"
    NON_FICTION = "non_fiction"
    REFERENCE = "reference"
    TEXTBOOK = "textbook"
    ANTHOLOGY = "anthology"
    COMICS = "comics"
    MANGA = "manga"
    PLAY = "play"
    ESSAYS = "essays"
    PICTURE_BOOK = "picture_book"
    ADVENTURE = "adventure"
    CLASSIC = "classic"
    CONTEMPORARY_FICTION = "contemporary_fiction"
    CRIME = "crime"
    DETECTIVE = "detective"
    DYSTOPIAN = "dystopian"
    EPIC_FANTASY = "epic_fantasy"
    FAIRY_TALES = "fairy_tales"
    FANTASY = "fantasy"
    FOLKLORE = "folklore"
    GOTHIC = "gothic"
    GRAPHIC_NOVEL = "graphic_novel"
    HISTORICAL_FICTION = "historical_fiction"
    HORROR = "horror"
    HUMOUR = "humour"
    LITERARY_FICTION = "literary_fiction"
    MAGICAL_REALISM = "magical_realism"
    MYSTERY = "mystery"
    MYTHOLOGY = "mythology"
    NOIR = "noir"
    PARANORMAL = "paranormal"
    POETRY = "poetry"
    POST_APOCALYPTIC = "post_apocalyptic"
    ROMANCE = "romance"
    SATIRE = "satire"
    SCIENCE_FICTION = "science_fiction"
    SHORT_STORIES = "short_stories"
    SPACE_OPERA = "space_opera"
    SPECULATIVE_FICTION = "speculative_fiction"
    SPY_FICTION = "spy_fiction"
    STEAMPUNK = "steampunk"
    SUSPENSE = "suspense"
    THRILLER = "thriller"
    URBAN_FANTASY = "urban_fantasy"
    WAR = "war"
    WESTERN = "western"
    ANTHROPOLOGY = "anthropology"
    ARCHAEOLOGY = "archaeology"
    ARCHITECTURE = "architecture"
    ART = "art"
    ASTRONOMY = "astronomy"
    AUTOBIOGRAPHY = "autobiography"
    BIOGRAPHY = "biography"
    BIOLOGY = "biology"
    BUSINESS = "business"
    CHEMISTRY = "chemistry"
    COMPUTING = "computing"
    COOKING = "cooking"
    DESIGN = "design"
    DIARIES_AND_LETTERS = "diaries_and_letters"
    ECONOMICS = "economics"
    EDUCATION = "education"
    ENVIRONMENT = "environment"
    ETHICS = "ethics"
    FEMINISM = "feminism"
    FILM_AND_TV = "film_and_tv"
    FINANCE = "finance"
    GARDENING = "gardening"
    GEOGRAPHY = "geography"
    HEALTH_AND_FITNESS = "health_and_fitness"
    HISTORY = "history"
    JOURNALISM = "journalism"
    LANGUAGE = "language"
    LAW = "law"
    LINGUISTICS = "linguistics"
    MATHEMATICS = "mathematics"
    MEDICINE = "medicine"
    MEMOIR = "memoir"
    MUSIC = "music"
    NATURE = "nature"
    PARENTING = "parenting"
    PHILOSOPHY = "philosophy"
    PHOTOGRAPHY = "photography"
    PHYSICS = "physics"
    POLITICS = "politics"
    POPULAR_SCIENCE = "popular_science"
    PSYCHOLOGY = "psychology"
    RELIGION = "religion"
    SCIENCE = "science"
    SELF_HELP = "self_help"
    SOCIOLOGY = "sociology"
    SPORTS = "sports"
    TECHNOLOGY = "technology"
    THEATRE = "theatre"
    TRAVEL = "travel"
    TRUE_CRIME = "true_crime"
    URBANISM = "urbanism"
    WINE_AND_DRINK = "wine_and_drink"
    BABY_AND_TODDLER = "baby_and_toddler"
    CHILDREN = "children"
    EARLY_READER = "early_reader"
    MIDDLE_GRADE = "middle_grade"
    YOUNG_ADULT = "young_adult"
    NEW_ADULT = "new_adult"
    ADULT = "adult"


class FilingRuleName(StrEnum):
    """Which filing rule a classification scheme's numbers sort under.

    **Closed, and constrained by `ck_classification_schemes_filing`, where the
    scheme beside it is open.** A rule is arithmetic in `filing.py`, so a row
    naming a rule nothing implements would be a row that lies, which is the
    argument `AuthorityScheme` makes about a reader. The names are Koha's.
    """

    #: No rule of its own: the number files as its own text and no shelf is
    #: ordered by it. The column's default.
    GENERIC = "generic"
    DEWEY = "dewey"
    LCC = "lcc"


class ClassificationScheme(StrEnum):
    """The schemes this application's own code reads or writes.

    **A `classifications` row may quote any scheme in the
    `classification_schemes` table, and these four are the rows that table is
    seeded with.** A library on UDC adds a row rather than asking for a code
    change: whether UDC exists is not this project's business. What makes
    these four different is that code names them. A catalogue reader produces
    them (`sources.CLASSIFIES`, held to the decoders by its test), `BookSort`
    orders a shelf by two of them, and the MARC export writes a field for each.
    So `classification_schemes.BUILT_IN` seeds them, and their rows can be
    neither renamed nor deleted nor refiled: a row this code reads changing
    under it would be the failure a closed enum used to make impossible.

    The scheme is still what makes the number mean anything: `004` is
    computing in Dewey and nothing at all in Library of Congress notation. A
    row is the place a library states that reading for a scheme of its own.

    **GND is an authority file rather than a shelf order, and it still belongs
    here.** What the column called `number` holds is the scheme's own identifier
    for a heading, which is the half that does not change while the caption
    does. For Dewey that was measured: `004` is Informatik in a German record
    and Computing in an English one. For GND it is a property of the identifier
    rather than something this app will see, German being its only caption:
    `4203576-4` names one heading whatever a record calls it. What differs is
    that a Dewey number also sorts, and a GND number does not. That is now a
    visible difference rather than a latent one:
    `BookSort.DDC` and `BookSort.LCC` order a shelf by the two schemes that
    place a book on one, each under its own rule in `filing.py`, and there is
    deliberately no counterpart for GND or LCSH because a subject vocabulary
    has no order to offer.

    **LCSH is the one member with no identifier at all, and that is measured
    rather than assumed.** MODS from `lx2.loc.gov` carries no `valueURI` on a
    single `<subject>` element across 900 live records (2026-08-24), so the
    only access point the record supplies is the authorised heading string.
    `number` holds that string and `label` is absent, because storing the same
    words in both columns would state one fact twice. The consequence is
    honest and worth knowing: a heading the Library of Congress later revises
    (`Afro-Americans` became `African Americans`) changes this scheme's
    identifier, where a GND number or a Dewey notation survives its own
    recaptioning. That is why LCSH sorts last of these four in
    `classifications.SCHEME_ORDER`.

    **A person's identifier is not one of these**, though the DNB writes it in
    the same `$0`: `100 $0` says who wrote the book, and every scheme here says
    what the book is about. Those go to `AuthorityScheme` and the
    `author_identifiers` table, which is a different store keyed on a name
    rather than on a book.

    **`gnd-content` and `gnd-carrier` are not two more members**, though they
    are `$2` codes beside `gnd` and were nearly added here. They fail this
    enum's own test: a scheme is what gives a number a reading, and those codes
    give `(DE-588)4113937-9` the same reading `gnd` does, in the same file, at
    the same address. What they say is what the record was asserting with it,
    which is `HeadingKind` and a separate column. Storing them here would also
    change the key `uq_classifications_instance_scheme_number` is on, so the next
    enrichment of a book that already carries one would deposit the concept a
    second time rather than finding the row it has.

    Only DDC is projected onto a tag: see `ddc.DIVISION_TAGS`. All four are read
    now: a book shows the headings it carries, and any of them can be filtered
    on. What DDC has that the others do not is a second reading, the division,
    which is what makes it browsable as well as filterable. **Sortable is no
    longer one of the things it has alone**: every scheme row names a filing
    rule, and LCC's orders a shelf too.
    """

    DDC = "ddc"
    LCC = "lcc"
    GND = "gnd"
    LCSH = "lcsh"


class HeadingKind(StrEnum):
    """What a record was asserting when it cited a heading, where it said.

    **A different question from the scheme, and that is the whole reason this
    exists.** `ClassificationScheme` names the file an identifier is in, which
    is what makes the number resolvable: `004` is computing in Dewey and
    nothing at all in Library of Congress notation. This names what the citing
    record was doing with it. `(DE-588)4139307-7` is one GND record whether a
    catalogue writes it under `$2 gnd` or under `$2 gnd-carrier`, so the code
    cannot be a scheme without making that column carry two questions at once.

    The distinction is not cosmetic. The DNB writes CD-ROM into a subject field
    with a GND number on it, so before this existed a disc was stored as a
    heading about what the book is about, filtered beside Samoainseln and
    counted in the same facet list.

    **Three members, and only two of them are ever a surprise.** A subject is
    the ordinary case and everything without a declaration is one.

    **Null on the row is not a fourth member**, it is the record never having
    said, which is true of every row written before this and of every scheme
    but GND today: MARC 082 declares no vocabulary and neither does a MODS
    `<subject authority="lcsh">`. `classifications.kind_of` is the one place
    that reads a null as a subject, so the fallback is stated once.

    **This is the whole argument for the shape, and the other sites point here
    rather than restating it.** Keeping the null rather than defaulting the
    column is what lets `add_headings` fill one in later from a record that does
    declare, exactly as it fills in a missing caption. A column defaulted to
    `subject` cannot tell a stored guess from a stored assertion, so the
    mis-filed rows this was built for would never heal; and `subject` sorts
    after both other words, so one such row would also win
    `shelf._heading_counts`'s `max` and make a shared heading stop reading as a
    carrier for every book carrying it. Both were reachable through
    `POST /api/books` before `ck_classifications_kind` and the validator on
    `ClassificationIn` closed them.
    """

    #: What the book is about. Every Dewey number, every call number, every
    #: LCSH string, and every GND heading a record does not mark as one of the
    #: two below.
    #:
    #: **Never written to the column, and that is enforced twice rather than
    #: agreed.** `ck_classifications_kind` permits `content`, `carrier` and the
    #: null only, and `ClassificationIn.a_subject_is_the_absence_of_a_kind`
    #: turns a client's `subject` into the null it means before it gets there.
    #: This member is what `classifications.kind_of` **answers** for a null, not
    #: a value the store holds.
    SUBJECT = "subject"
    #: What kind of text it is: `$2 gnd-content`, which is where
    #: `Fiktionale Darstellung`, `Hochschulschrift` and `Kochbuch` arrive.
    CONTENT = "content"
    #: What physical thing it is: `$2 gnd-carrier`, which is CD-ROM.
    CARRIER = "carrier"


class HeadingUse(StrEnum):
    """What an authority heading may be used as: MARC 21 authority `008/14` to `16`.

    The suggest field asks with the use of the field it fills, so a field adding
    a subject is never offered a name heading: one would resolve and carry an
    identifier, and still be filed under the wrong kind of thing, which nothing
    downstream can detect. `vocabulary_copy.suggest` applies it.
    """

    #: `008/14`: valid as a main or added entry, a name.
    NAME = "name"
    #: `008/15`: valid as a subject added entry.
    SUBJECT = "subject"
    #: `008/16`: valid as a series added entry.
    SERIES = "series"


class LinkRelationship(StrEnum):
    """What an online link is to the Book that carries it: MARC 856's second indicator.

    **Only the three values the indicator states.** A blank and `8` ("no
    display constant generated") say nothing about the relationship, so they
    are stored as null rather than as a fourth member that would read as a
    fact. Declaration order is compared by `_enum_check`'s guard, so a new
    member is a revision.
    """

    #: `0`: the link is the resource itself, a born digital title.
    RESOURCE = "resource"
    #: `1`: a version of the resource, such as the EPUB of a print edition
    #: catalogued from the print record.
    VERSION = "version"
    #: `2`: a related resource, such as a table of contents or a review.
    RELATED = "related"


class BookIdentifierScheme(StrEnum):
    """Who is naming a Book, where that name is not an ISBN.

    **Not `instances.isbn`, and this enum is what keeps them apart.** That column is
    the importer's match key and the lookup key, and every path into it check
    digits its input. Most ASINs are ten characters beginning `B` and pass no
    such test, so a row carrying one in that column matches nothing and takes
    the dedupe surface down with it for the rows that do.

    **The exception is why a token goes here even when it would pass.** For a
    printed edition Amazon reuses the ISBN-10 as the ASIN, and that does check
    digit: measured on the scan path, 4 of 8 `ASIN`/`AMAZON` values are one.
    Such a value is two facts, the number the book carries and the name Amazon
    files it under, so `instances.isbn` takes the canonical ISBN-13 and the row here
    keeps the token as issued. An earlier version of this paragraph said an ASIN
    passes no check digit test at all, which was the weaker claim read as the
    stronger one. See `docs/decisions.md`.

    **A member here has to be a value some reader can produce**, which is
    `AuthorityScheme`'s rule and its reason: a scheme nothing reads an
    identifier out of is a row that lies. The first three below are produced
    in the browser: the first two by the two store readers that measured an
    identifier and no ISBN, which a Calibre library's own `identifiers` table
    also reaches through `frontend/src/lib/calibre.identifiersWithScheme`, and
    the third by the Calibre reader alone. The fourth, `doi`, is produced on
    the server, by `open_access.doi_for_isbn` reading Crossref.

    **`goodreads` is the member that rule has refused**, and a Calibre library
    carries the type: nothing here produces the value. `csv_import.py` reads a
    Goodreads export and names no `Book Id` column, and `lib/goodreads.ts` is a
    search link built from a title and an author. `issn`, `oclc` and `arxiv`
    are refused for the same reason.

    **Not `books.google_books_id`, though `GOOGLE_BOOKS` names the same
    catalogue.** That column records which Google volume this row's *metadata*
    was taken from, and `evidence` is the only module that writes one from a
    catalogue: `Policy.OVERWRITE` there retypes it. (Two others carry a
    value the library already holds, `_absorb_fields` on a merge and the copy
    route through `_WORK_FIELDS`, and `backup.restore` reinstates one. None of
    them is a fresh assertion, which is why the claim is about the catalogue
    rather than about the count.) A row here records which volume a member's own
    export said they **own**, which is a fact rather than a preference, and
    `models.AuthorIdentifier` already states that asymmetry for a person's
    name. Writing the store's assertion into the enrichment column would also
    pre-empt enrichment, because `evidence` fills only a field that is not already
    set, so a Play Books import would stop Google recording its own volume.
    """

    #: Amazon's own number for an edition, off the Kindle for PC catalogue.
    #: 1,032 of 1,032 entries carry one and none carries an ISBN, measured over
    #: two published captures by the trio that wrote `frontend/src/lib/kindle.ts`.
    ASIN = "asin"
    #: A Google Books volume id, off a Play Books Takeout sidecar. Twelve
    #: characters of the URL safe alphabet, 24 of 24 measured, and the only
    #: identifier that archive carries: `frontend/src/lib/takeout.ts` says the
    #: EPUB identifiers beside it are UUIDs and Project Gutenberg URLs.
    GOOGLE_BOOKS = "google_books"
    #: Calibre's own permanent key for one record, `books.uuid` in a library's
    #: `metadata.db`, read by `frontend/src/lib/calibre.ts`. **Not a store's
    #: name for an edition but the one key a Calibre record keeps for life**,
    #: so it is what recognises a record with no file and no ISBN when the
    #: library is imported again: an add carrying one is refused where a
    #: visible Book carries it (`recognition.Source.CALIBRE`). An internal
    #: key, so no export carries it.
    #:
    #: **Named for the value and not `calibre`**, because the file readers say
    #: Calibre in their own code, `opf.ts` reading `calibre:series`, and
    #: `frontend/tests/lib/fileReaders.test.ts` refuses any module a reader
    #: reaches that spells a stored scheme.
    CALIBRE_UUID = "calibre_uuid"
    #: A book's DOI, as Crossref registers it for the ISBN the Book carries:
    #: `open_access.doi_for_isbn`, kept when a member accepts the offer (owner,
    #: Q208). Stored lowercased and without a resolver prefix, `10.11647/obp.0095`,
    #: because a DOI is case insensitive and the unique index is on the exact
    #: characters. **Not an edition's store name** like the three above: one DOI
    #: commonly names every format of a book, so two Books may carry the same one.
    DOI = "doi"


class AuthorityScheme(StrEnum):
    """Authority files a person's identifier may come from.

    **A member here has to be a value some writer can produce.** A scheme nothing
    can read an identifier out of is a row that lies, which is why this is an enum
    rather than a table: adding one requires a reader.

    The roster, what each file is for and why the GND is the entry point are in
    `docs/decisions.md`.
    """

    GND = "gnd"
    ISNI = "isni"
    LCNAF = "lcnaf"
    VIAF = "viaf"
    WIKIDATA = "wikidata"
    #: Biblioteca Nacional do Brasil.
    BLBNB = "blbnb"
    #: Biblioteca Nacional de la Republica Argentina.
    ARBABN = "arbabn"
    #: Biblioteca Nacional de Espana.
    BNE = "bne"
    #: Biblioteca Nacional de Portugal.
    PTBNP = "ptbnp"
    #: Istituto Centrale per il Catalogo Unico, Italy.
    ICCU = "iccu"
    #: Biblioteca Nacional de Chile.
    BNCHL = "bnchl"
    #: Open Researcher and Contributor ID: a researcher's own registration
    #: rather than a national file.
    ORCID = "orcid"


# **The inference the docstring sets aside is not available anyway**, and this
# is a comment for the reason `BookFormat`'s own comment gives: a docstring here
# is copied into `frontend/openapi.json`, so a maintenance note in one moves a
# committed document for no reader's benefit. `created_by_user_id` is provenance
# on both tables named below: no query may consult it and no schema may declare
# a field named for it, which `models.py` states at each column and
# `tests/test_house_rules.py::TestProvenanceColumnsAreNeverRead` enforces with
# one instrument per half. So this value is the only route to the question
# rather than the cheaper of two.
class AuthorityProvenance(StrEnum):
    """Who said an author's identifier is that author's.

    **Explicit on both sides, because a null would only be implicit.**
    `author_aliases.created_by_user_id` is nullable and a null there could mean
    a catalogue said so or that the member who said so has since been deleted.
    That ambiguity is affordable for a display name and is not affordable here:
    the question this column exists to answer is whether a curated list has
    quietly become a generated one, and it has to be answerable by reading one
    value rather than by inferring from the absence of another.

    A `CATALOGUE` row never names a person, and `ck_author_identifiers_asserter`
    enforces it. **The other direction is deliberately left unconstrained**, so
    that a `MEMBER` row whose author is gone still reads `member` rather than
    becoming indistinguishable from a machine's. That is slack for a change not
    yet made rather than a live case: no path deletes an account today, counted
    2026-08-27 over `backend/routers/` and `backend/*.py`, so the column is
    never nulled and never dangles.
    """

    #: A record the server itself fetched for this book's own ISBN asserted it.
    CATALOGUE = "catalogue"
    #: A member confirmed a candidate that arrived from a search rather than
    #: from this book's record.
    MEMBER = "member"


# **Beside `AuthorityProvenance`, not instead of it**, and the two answer
# different questions about one row. Provenance says who tied the number to
# this author: a record fetched for this book, or a person. This says which
# file the number itself came from and which other file named it too. A cross
# reference is `member` by provenance, because a person confirmed the record,
# and `lobid` or `viaf` by supplier, because that file carried the number.
# `ck_author_identifiers_supplier` couples them where they overlap: a
# `catalogue` row is supplied by the catalogue and by nothing else.
class AuthoritySupplier(StrEnum):
    """Which file supplied an author identifier, or checked it.

    `asserted_by` names the file the value came from and `checked_by` a
    second file that tied the same value to the same person, or null where
    none did: for a cross reference, a file whose own record carries the
    value; for a member's GND number, lobid, where its record for that number
    names the author. A reader can tell a number two files agree on from one
    that a single file carried, which looked identical before either was
    recorded.

    `unrecorded` is a row stored before the supplier was recorded. It is never
    a guess: the same scheme under the same provenance arrived by more than
    one route, so the row cannot say which.
    """

    #: The catalogue record fetched for this book's own ISBN.
    CATALOGUE = "catalogue"
    #: A member's request named the value.
    MEMBER = "member"
    #: The GND, read through lobid.
    LOBID = "lobid"
    WIKIDATA = "wikidata"
    VIAF = "viaf"
    #: The Library of Congress name authority file.
    LOC = "loc"
    ORCID = "orcid"
    #: The Biblioteca Nacional de Portugal.
    BNP = "bnp"
    #: Stored before the supplier was recorded.
    UNRECORDED = "unrecorded"


class ExportFormat(StrEnum):
    """What `GET /api/books/export` may write.

    Three of these are for a person and one is for another institution, and the
    difference decides who may ask for it. CSV carries a household's own
    columns (what a book cost, which room it is in, who added it) and goes to a
    spreadsheet; plain text carries fewer and goes to an editor. HTML is a page
    a person opens offline or hands to somebody, with the narrower set of
    columns `routers/books._html_chunks` names. MARCXML carries the catalogue record and goes
    to another library's system, so it is offered only in library mode: see
    `routers/books.export_books`.
    """

    CSV = "csv"
    TXT = "txt"
    #: One self contained page: inline CSS, no script, nothing fetched. Every
    #: value is escaped, because titles arrive from outside catalogues.
    HTML = "html"
    #: MARC21 in XML, and deliberately not ISO 2709. The binary serialisation
    #: needs a directory of byte offsets that has to agree with the field data
    #: after every change, and every system that reads it reads this too.
    MARCXML = "marcxml"


#: What each export format is sent as, and the **only** home for these strings.
#:
#: Read twice and that is the whole reason it exists: `routers/books.export_books`
#: puts one of them on the `StreamingResponse`, and the same route's `responses`
#: declares all of them so the published schema says what the route sends rather
#: than `application/json`. A literal at each site is one promise and one delivery
#: that can disagree, which is the defect the declaration was added to close.
#:
#: The charset rides along, because it is part of what the route actually sends
#: and a declaration that dropped it would be a second, smaller version of the
#: same disagreement.
#:
#: `application/marcxml+xml` is the registered type for MARC21 in XML, per the
#: Library of Congress: a cataloguer's tools dispatch on it.
EXPORT_MEDIA_TYPES: dict[ExportFormat, str] = {
    ExportFormat.CSV: "text/csv; charset=utf-8",
    ExportFormat.TXT: "text/plain; charset=utf-8",
    ExportFormat.HTML: "text/html; charset=utf-8",
    ExportFormat.MARCXML: "application/marcxml+xml; charset=utf-8",
}

#: Refused at import rather than covered by a test, for `book_columns._MISFILED`'s
#: reason and one of its own: the route reads this map with `[]`, so a format added
#: without an entry is a `KeyError` on somebody's export, and the declaration would
#: quietly be short by one media type with nothing raising at all.
_FORMATS_WITHOUT_A_MEDIA_TYPE = set(ExportFormat) - set(EXPORT_MEDIA_TYPES)
if _FORMATS_WITHOUT_A_MEDIA_TYPE:
    raise RuntimeError(
        "Every member of ExportFormat is sent under a media type and these have "
        f"none: {sorted(_FORMATS_WITHOUT_A_MEDIA_TYPE)}. The export route reads "
        "this map to set the response's type and the same route declares its "
        "values in the published schema, so a missing entry is both a failed "
        "export and a document that is short a promise."
    )


class BookOrigin(StrEnum):
    """Accepted values for `GET /api/books?origin=`: who brought a Book in.

    **Two values rather than a boolean**, so the parameter names what it asks
    and the filter panel offers it as one select beside format and lending.
    Absent is every Book.

    HARVESTED is a Book an OAI-PMH harvest created, `books.harvest_id` set.
    ADDED is every other: a member's, a file import's, or a row with no
    recorded adder that no harvest wrote.
    """

    HARVESTED = "harvested"
    ADDED = "added"


class BookSort(StrEnum):
    """Accepted values for `GET /api/books?sort=`.

    TITLE_ASC is the default and is spelled out rather than left implicit, so
    the client can round-trip the current sort without a special empty case.
    """

    TITLE_ASC = "title_asc"
    TITLE_DESC = "title_desc"
    AUTHOR = "author"
    YEAR_ASC = "year_asc"
    YEAR_DESC = "year_desc"
    NEWEST = "newest"
    # Series order, for reading a shelf in the order it was written. Books with
    # no series sort last: mixing them in by a NULL index would scatter them
    # through the list rather than grouping them at the end.
    SERIES = "series"
    # Shelf order, one value per scheme that files a shelf, with the
    # unclassified last for the reason SERIES puts the un-serialised last.
    #
    # **Named for the scheme rather than for "classification", because a
    # scheme is what decides how its numbers sort.** `filing.py` holds one
    # rule per scheme and `shelf._SHELF_SORTS` pairs each of these with one.
    #
    # A DDC notation always carries exactly three leading digits
    # (`ddc._NOTATION` refuses anything else), so ordering the text orders the
    # numbers: `004` then `155.9042` then `830`. A Library of Congress call
    # number does not have that property. Its class letters are followed by a
    # number that sorts numerically, so `BF75` precedes `BF575` on a real
    # shelf and text order reverses them, measured against the live row
    # `BF575.S75 E64 2022` on 2026-08-29. That is why the two have different
    # filing rules and not why one of them has none: `filing.LccFiling` pads
    # the class number so text order reproduces the shelf.
    #
    # GND and LCSH get no value here. They are subject vocabularies with no
    # order at all, they file under `filing.GENERIC`, and that rule declares
    # `orders_a_shelf = False` so no listing can be ordered by one.
    DDC = "ddc"
    LCC = "lcc"


class AppEnv(StrEnum):
    """Deployment posture. `DEV` relaxes the startup secret check and makes the logs text
    by default, nothing else."""

    DEV = "dev"
    PROD = "prod"


class LogFormat(StrEnum):
    """How a log record is rendered: one JSON object per line, or a line for a person."""

    JSON = "json"
    TEXT = "text"


class AuthMode(StrEnum):
    """How members are authenticated.

    LOCAL   accounts and bcrypt hashes in this database (the default).
    LDAP    credentials are checked against a directory; no local signup.
    PROXY   an upstream (Authelia, oauth2-proxy, ...) has already authenticated
            the request and asserts who it is in a header. No login screen.
    """

    LOCAL = "local"
    LDAP = "ldap"
    PROXY = "proxy"


class SettingKey(StrEnum):
    """Keys in the runtime settings table.

    These are settings an admin changes from the UI and that must survive a
    restart. Anything an operator sets when deploying stays an environment
    variable instead: a container that behaves differently depending on
    database contents is much harder to reason about.
    """

    GOOGLE_BOOKS_API_KEY = "google_books_api_key"
    GOOGLE_BOOKS_ENABLED = "google_books_enabled"
    GOODREADS_LOOKUP_ENABLED = "goodreads_lookup_enabled"
    DEFAULT_LOCALE = "default_locale"
    TOKEN_EPOCH = "token_epoch"  # noqa: S105  a settings key name, not a secret

    # Where overdue reminders go, and how often. Settings rather than
    # environment variables because the library changes them: which channel
    # gets chased, and how much nagging it tolerates, are decisions made after
    # the container is running.
    OVERDUE_WEBHOOK_ENABLED = "overdue_webhook_enabled"
    OVERDUE_WEBHOOK_URL = "overdue_webhook_url"
    OVERDUE_WEBHOOK_SECRET = "overdue_webhook_secret"  # noqa: S105  a settings key name, not a secret
    OVERDUE_REMINDER_DAYS = "overdue_reminder_days"

    # Mail. The seven names match the standard `MAIL_*` environment variables a
    # deployment already carries, lowercased, so an operator setting
    # `MAIL_SERVER` and an admin filling in the same field are naming one fact.
    # The eighth standard name, `MAIL_DEBUG`, is deliberately absent: smtplib's
    # debug output writes the AUTH exchange to stderr, so a toggle for it is a
    # switch that puts the mail password in the container log.
    OVERDUE_MAIL_ENABLED = "overdue_mail_enabled"
    OVERDUE_MAIL_TO = "overdue_mail_to"
    MAIL_SERVER = "mail_server"
    MAIL_PORT = "mail_port"
    MAIL_USERNAME = "mail_username"
    MAIL_PASSWORD = "mail_password"  # noqa: S105  a settings key name, not a secret
    MAIL_USE_TLS = "mail_use_tls"
    MAIL_USE_SSL = "mail_use_ssl"
    MAIL_DEFAULT_SENDER = "mail_default_sender"

    # Telegram. No host key, and that absence is the control: see
    # `notifications.TELEGRAM_API` for why making it configurable would give
    # away the one property this sender has that the webhook does not.
    OVERDUE_TELEGRAM_ENABLED = "overdue_telegram_enabled"
    TELEGRAM_BOT_TOKEN = "telegram_bot_token"  # noqa: S105  a settings key name, not a secret
    TELEGRAM_CHAT_ID = "telegram_chat_id"

    # The in app notice. One toggle and nothing else: the channel is the app,
    # so there is no destination to store and no credential to hold, which is
    # the entire argument for its existence.
    OVERDUE_IN_APP_ENABLED = "overdue_in_app_enabled"

    # The patron's own overdue notice: one mail per patron, about the loans
    # that patron holds and nothing else, to the address on their record.
    OVERDUE_PATRON_MAIL_ENABLED = "overdue_patron_mail_enabled"
    # The patron's ready notice: one mail when a copy put aside for them
    # reaches the counter (`notifications.run_ready_notices`). Its own switch
    # (owner, Q250), so turning on the overdue notice does not send it.
    PICKUP_PATRON_MAIL_ENABLED = "pickup_patron_mail_enabled"
    # How many days before a ready copy lapses its patron is reminded to collect
    # it (`notifications.run_lapsing_notices`), under the ready notice's switch
    # (owner, Q251).
    PICKUP_LAPSING_LEAD_DAYS = "pickup_lapsing_lead_days"
    # The patron's due soon notice: one mail a few days before a loan falls due
    # (`notifications.run_due_soon_notices`). Its own switch, off by default
    # (owner, Q252), and how many days ahead.
    DUE_SOON_PATRON_MAIL_ENABLED = "due_soon_patron_mail_enabled"
    DUE_SOON_DAYS = "due_soon_days"
    # The patron's expiry notice: one mail as the registration nears its end
    # (`notifications.run_expiry_notices`), from `fees.CARD_FEE_DUE_DAYS` before
    # it. Its own switch, off by default.
    EXPIRY_PATRON_MAIL_ENABLED = "expiry_patron_mail_enabled"
    # How many days after today a hold's pause may end (`lending.hold_pause_max_days`;
    # owner, Q270): a paused hold keeps its place, so an uncapped pause parks
    # everyone behind it.
    HOLD_PAUSE_MAX_DAYS = "hold_pause_max_days"
    # How many hours a returned copy reads as being reshelved (`lending.reshelving_on`;
    # ticket 859). 0 is off.
    RESHELVING_HOURS = "reshelving_hours"
    # Whether the overdue digest carries the fetch inbox's and the holds
    # queue's counts, and the hourly tick sends them alone when they change
    # (`notifications._inbox`, `run_desk_line`; owner, Q247, Q287). Off by default.
    DIGEST_INBOX_LINE_ENABLED = "digest_inbox_line_enabled"
    # Whether switching library mode on has already turned on the patron
    # notice and the service digest. Not a preference: written once, by the
    # settings router, so a later switch on finds it set and changes nothing.
    LIBRARY_MODE_NOTICES_DEFAULTED = "library_mode_notices_defaulted"

    # Library mode and the public catalogue. Two switches, nested, never one:
    # library mode changes what a **cataloguer** sees and publishes nothing,
    # and a library running it internally without publishing is the common
    # case. One switch would force an institution to put its catalogue on the
    # internet to get the cataloguer's column set.
    #
    # Nesting them also gives "hard to trip by accident" a structural meaning
    # rather than a UI one: publishing takes two deliberate acts, and the
    # second says only that. `settings_store.public_catalogue_is_published` is
    # the single answer to whether anything is actually served, and it reads
    # both rows, so flipping library mode off cannot leave a catalogue public.
    #
    # Settings rather than environment variables, deliberately: an environment
    # variable takes a redeploy to correct, which is the wrong property for the
    # switch most likely to be turned on by mistake. None of the three is in
    # `config._ENV_OVERRIDES`, and
    # `TestLibraryModeAndThePublicCatalogue` in `tests/test_settings_store.py`
    # keeps it that way, in its `not_pinnable_from_the_environment` case.
    LIBRARY_MODE = "library_mode"
    PUBLIC_CATALOGUE_ENABLED = "public_catalogue_enabled"
    # Publishing a catalogue and inviting a search engine to crawl it are
    # different decisions, so the second is its own row. Off by default, which
    # is what makes the public routes send `X-Robots-Tag: noindex`.
    PUBLIC_CATALOGUE_INDEXING_ENABLED = "public_catalogue_indexing_enabled"
    # The library's own web address, typed by an admin, which a patron's
    # invite mail builds its link from (owner, Q49). **Never read off a
    # request**: the `Host` header is the client's, so a link built from it
    # mails an attacker's site to a patron (`accounts.py`, module docstring).
    # Empty is the default and means a mail carries the code alone.
    LIBRARY_WEB_ADDRESS = "library_web_address"
    # The contact address Unpaywall requires of every caller, and the `mailto`
    # that moves a Crossref lookup into its polite pool (ticket 895). An admin's
    # setting, never a member's own address: it leaves this server with every
    # open access lookup. Empty is the default and means Unpaywall is not asked.
    OPEN_ACCESS_EMAIL = "open_access_email"
    # A library's OpenURL link resolver: the base address a book page links out
    # to as "find it at my library" (ticket 895). Empty is the default and means
    # no link. `openurl.is_resolver_base` is the rule a value keeps.
    LINK_RESOLVER_URL = "link_resolver_url"
    # Whether the SRU server answers, as a third switch under the two above.
    # Publishing a catalogue to people and serving it to another library's
    # software are separate decisions: an archive may want the first without
    # the second. `settings_store.sru_is_served` reads it together with the
    # publish state, so it can never publish a catalogue on its own. Each
    # export protocol gets a row of its own beside this one rather than a
    # shared one, because a shared row is where two switches become one.
    SRU_SERVER_ENABLED = "sru_server_enabled"
    # Whether the OAI-PMH provider answers, the second export protocol's own
    # switch beside SRU's and for the same reasons. `settings_store.oai_is_served`
    # reads it with the publish state. No migration writes it on: nothing was
    # ever harvested over OAI-PMH, so off is the default for a fresh deployment
    # and an upgraded one alike.
    OAI_PROVIDER_ENABLED = "oai_provider_enabled"
    # The repository contact address `Identify` serves as `adminEmail`. Its own
    # setting rather than a member's address, so nobody's personal address is
    # published by accident; the switch above cannot be turned on while it is
    # empty (owner's decision on issue #176).
    OAI_ADMIN_EMAIL = "oai_admin_email"
    # When the OAI-PMH provider first answered a request, in ISO form, or empty
    # for never. Not a preference: `harvest.py` writes no tombstone before it,
    # since no harvester could have seen a record that left earlier.
    OAI_FIRST_SERVED = "oai_first_served"
    # The OAI-PMH harvester's switch and the repository it reads, the import
    # half of issue #178. One setting in two rows: the switch cannot be stored
    # on while the address is empty, which `routers/settings.py` refuses and
    # `settings_store.harvest_repository` reads again. No migration: nothing
    # was ever harvested, so off is the default everywhere.
    OAI_HARVEST_ENABLED = "oai_harvest_enabled"
    OAI_HARVEST_BASE_URL = "oai_harvest_base_url"
    # Whether a public record says if the book is on the shelf or on loan.
    # Its own row, off by default: a loan is a member's activity, and showing
    # a stranger that one is open is a decision of its own rather than part of
    # publishing. `settings_store.availability_is_shown` reads it with the
    # publish state, so it can never publish anything on its own. No migration:
    # nothing showed availability before, so off is the default for a fresh
    # deployment and an upgraded one alike.
    PUBLIC_AVAILABILITY_ENABLED = "public_availability_enabled"
    # Whether the public catalogue serves "the library in numbers": each closed
    # year's totals from its yearly return (ticket 930, owner Q225 B). Off by
    # default, read with the publish state by `settings_store.numbers_are_published`.
    # No migration: nothing published them before.
    PUBLIC_NUMBERS_ENABLED = "public_numbers_enabled"
    # Whether the public catalogue serves "new on the shelf": the latest publicly
    # visible titles, newest id first and undated (ticket 883, owner Q385). On by
    # default, and read with the publish state by
    # `settings_store.new_arrivals_are_published`, so nothing answers outside a
    # published library. No migration: the order it shows is the published id's.
    PUBLIC_NEW_ARRIVALS_ENABLED = "public_new_arrivals_enabled"
    # The patron category whose loan terms members and admins borrow under in
    # library mode, as its id, or empty for the default terms (ticket 841,
    # design section 3). A setting rather than a column on `users`, so one set
    # of terms covers every member. `circulation.member_category` reads it, and
    # retiring the category it names is refused (`routers/fees.py`).
    MEMBER_LOAN_CATEGORY = "member_loan_category"
    # Whether a vendor record set's licensed Books are listed on Home without the
    # `licensed` ownership filter (ticket 896, owner Q383). Off by default: a
    # package of tens of thousands of ebooks would bury the physical stock staff
    # work with. `routers/books.list_books` reads it. No migration: the row
    # defaults off.
    HOME_LISTS_RECORD_SETS = "home_lists_record_sets"

    # The last outcome of each reminder sender, as one JSON object keyed by
    # sender. A settings row rather than a table because a table would need a
    # migration, a retention rule and a `backup._TABLES` entry, and this holds
    # one record per sender rather than a history. `settings` is already in
    # `backup._TABLES`, so the record survives a restore with everything else.
    #
    # Written by `notifications.record_run`, read by `notifications.health`.
    # Never edited from the settings screen: it is a measurement, not a
    # preference, which is why it has no field in `SettingsUpdate`.
    SENDER_HEALTH = "sender_health"

    # When each chore on the hourly ticker last ran and whether it succeeded,
    # as one JSON object keyed by `Ticker` (design SYS3), for SENDER_HEALTH's
    # reason: one record per chore rather than a history. Written by
    # `settings_store.record_beat`, read by `settings_store.heartbeats`.
    TICKER_HEARTBEAT = "ticker_heartbeat"

    # When an archive was last built and how large it was, and when one was
    # last restored (design SYS2), as one JSON object for TICKER_HEARTBEAT's
    # reason. Written by `settings_store.record_archive` and
    # `settings_store.restore_record`, read by `settings_store.backups`.
    BACKUP_RECORD = "backup_record"

    # The desk counts the channels were last told, as one JSON object
    # (`{"to_fetch": n, "to_fill": n}`, or `{}` once both fall to zero), so the
    # hourly ticker sends the line alone only when they change (owner, Q287).
    # Written by `notifications` after a send that reached a channel; never a
    # preference, so no field in `SettingsUpdate`.
    DESK_LINE_SENT = "desk_line_sent"

    # The door counter's token in force, as one JSON object: the SHA-256 of the
    # token, never the token, when it was issued and ends, and the admin who
    # issued it (`auth.issue_counter_token`, owner Q289). `{}` is none in force.
    # Never a preference, so no field in `SettingsUpdate`.
    VISIT_COUNTER = "visit_counter"
    # The period each scheduled report was last claimed for, as one JSON object
    # keyed by `ReportKind`: the period's first day, the day it was claimed and
    # the admins put back after a failed send (`reports`, which spells the
    # shape), so the hourly ticker sends each admin each period once (ticket
    # 908). Written by `reports.run` before it sends; never a preference.
    REPORT_MAIL_SENT = "report_mail_sent"

    # The provider list: which catalogues are asked, and in what order. One
    # JSON object rather than a row per source, for the reason SENDER_HEALTH is
    # one: a table would need a migration, a `backup._TABLES` entry and a
    # restore path to hold seven booleans and an order.
    #
    # **Never read directly.** `sources.parse` turns whatever the row holds
    # into a full roster, so a hand edit or a restore cannot produce a name
    # `targets.SEEDED` has no entry for. See `settings_store.catalogue_sources`.
    CATALOGUE_SOURCES = "catalogue_sources"

    # Which entries of the curated registry this library has picked, as
    # `RegisteredCatalogue` names and nothing else. **Names, never addresses**:
    # an entry's address is always `registry.ENTRIES`, so no row holds one and
    # nothing reads one back. See `registry.picked`.
    PICKED_CATALOGUES = "picked_catalogues"

    # A library's own label stocks and its printer profiles, each one JSON
    # object holding a list, for the reason CATALOGUE_SOURCES is one: a few
    # dozen small records need no table. Written by an admin through
    # `routers.labels`, read by any member who prints; an entry that no longer
    # passes `labels.stock_refusals` or `labels.PrinterProfile` is left out on
    # read rather than raising.
    LABEL_STOCKS = "label_stocks"
    PRINTER_PROFILES = "printer_profiles"

    # How each print role's jobs are timed (ticket 825, second design section
    # 4, Q127): at once or in batches, the batch size in sheets, and the waits
    # while open and while closed. One JSON object keyed by `PrintRole`,
    # `schemas.printing.PrintTiming` each, for LABEL_STOCKS's reason; a role
    # left out, or an entry that no longer passes the schema, reads as the
    # defaults (`printing.timings`). Written only through `routers.printing`.
    PRINT_TIMING = "print_timing"

    # The print outage the channels were last told of, as one JSON object:
    # when jobs were first seen waiting with no holder online, and whether the
    # line went out (`notifications.run_print_outage_line`), so it is sent once per
    # outage. `{}` while none is. Bookkeeping, never a preference.
    PRINT_OUTAGE_TOLD = "print_outage_told"

    # The library's name and its opening hours, read by whatever shows either
    # (the Lectern's welcome screen first). The name is plain text, empty
    # until an admin gives one; the hours are one JSON object,
    # `schemas.library.OpeningHours`, `{}` until an admin enters a table.
    # Written only through `PUT /api/library/profile`; read by anybody, in
    # library mode alone, through `GET /api/library/public` (owner, Q53).
    LIBRARY_NAME = "library_name"
    OPENING_HOURS = "opening_hours"

    # The library's legal pages and its postal address (ticket 872, owner
    # Q232): an imprint, a privacy notice and an accessibility statement, each
    # a text and a link to where the library hosts it instead. One JSON object,
    # `schemas.library.LegalPages`, `{}` until an admin writes one. Written only
    # through `PUT /api/library/legal`; read by anybody, in library mode alone,
    # through `GET /api/library/legal/public`.
    LEGAL_PAGES = "legal_pages"

    # The Lectern's welcome screen: its three switches, the rotation interval,
    # the pattern of the template, and its images in order, each with its crop.
    # One JSON object, `schemas.welcome.WelcomeStored`, `{}` until an admin
    # writes one, for LABEL_STOCKS's reason. Written only through
    # `routers.welcome`; the files it names are `cover_store`'s.
    WELCOME_SCREEN = "welcome_screen"

    # Whether a library card prints the patron's registration end date, when
    # their record has one (owner, Q57: off unless an admin turns it on, for a
    # yearly fee). Written through `PUT /api/settings`.
    CARD_SHOWS_VALID_UNTIL = "card_shows_valid_until"

    # Whether a copy given its accession number queues a spine and an item
    # label, and whether a card number issued queues a library card
    # (`printing.queue_labels`, `printing.queue_card`; owner, Q128). Off by
    # default, so a library that prints weekly keeps doing so.
    PRINT_LABELS_AT_ACCESSION = "print_labels_at_accession"
    PRINT_CARD_AT_ISSUE = "print_card_at_issue"
    # Whether the patron overdue notice queues a printed notice for each patron
    # it finds with no usable email address (`printing.queue_notices`, ticket
    # 876). Off by default, so the run still reports them as `NO_ADDRESS`.
    PRINT_OVERDUE_NOTICES = "print_overdue_notices"

    # Overdue fees (ticket 831): the switch, the one currency, and the balance
    # at which the desk is asked first. Written only through
    # `PUT /api/fees/settings`, and read together with library mode by
    # `fees.in_force`, so a household meets none of them. The currency starts
    # empty, and fees cannot be switched on until an admin chooses one and the
    # library profile holds a zone: no default currency is right everywhere.
    FEES_ENABLED = "fees_enabled"
    FEE_CURRENCY = "fee_currency"
    FEE_BLOCK_AT_MINOR = "fee_block_at_minor"
    # A lost loan's charges (ticket 844, owner Q183 and Q184): the replacement
    # amount charged where the copy has no price in the library's currency, and
    # the processing fee charged beside every replacement, both in minor units
    # of `FEE_CURRENCY` and empty for none. Written only through
    # `PUT /api/fees/settings`, so `fees.currency_in_use` counts them.
    LOST_REPLACEMENT_MINOR = "lost_replacement_minor"
    LOST_PROCESSING_MINOR = "lost_processing_minor"
    # How many calendar days past due, in the library's zone, a patron's loan
    # is declared lost by the ticker (ticket 844, owner Q188), or empty for
    # never. Written through `PUT /api/fees/settings` beside the lost amounts.
    LOST_AFTER_DAYS = "lost_after_days"

    # The first instant the library statistics counted events as they happened
    # (`tallies.epoch`). Written once, by the revision that made the tallies;
    # a month before it is reconstructed or empty, and a figure says so.
    STATISTICS_EPOCH = "statistics_epoch"

    # The zone the opening hours are read in, so a late day, a due date moved
    # off a closed day and a reading room closing are dates and times in the
    # library (owner, Q239 of ticket 848). Written only through
    # `PUT /api/library/profile`, which always carries one; the editor offers
    # the server's zone (`fees.server_zone`) while none is stored.
    LIBRARY_TIME_ZONE = "library_time_zone"

    # Whether accounts here are held by people outside the household.
    #
    # **Its own row, deliberately, and derived from nothing.** It draws a line
    # the codebase did not draw: the auth mode says where credentials are
    # checked, library mode says how the catalogue is presented, and the public
    # catalogue switch is about readers rather than accounts. A verification
    # requirement hung on any of those would be found by somebody turning that
    # thing on for its own reason, which is the worst way to discover an account
    # policy. Owner's decision, 2026-09-06, recorded in `docs/decisions.md`.
    #
    # Gating on whether registration is open was refused separately and it is
    # the near miss: closing signups would silently admit every account that
    # registered while it was open and never verified.
    #
    # A setting rather than an environment variable, like the two switches
    # above and for the same reason: an account policy turned on by mistake has
    # to be correctable without a redeploy.
    ACCOUNTS_OPEN_TO_OUTSIDERS = "accounts_open_to_outsiders"

    # Whether an admin has put away the library page's offer of a local
    # vocabulary copy. Per installation rather than per browser, by the owner's
    # decision of 2026-11-20 on issue #139: one admin dismissing it answers for
    # the library, and a browser preference would bring it back on every
    # other device. Loading a copy ends the offer anyway; this row only ends
    # it sooner.
    VOCABULARY_OFFER_DISMISSED = "vocabulary_offer_dismissed"

    # Whether a book's heading field offers headings from the local vocabulary
    # copies as a cataloguer types (#135). On by default and read with library
    # mode, so a household never meets it: `settings_store.headings_from_vocabulary`.
    HEADINGS_FROM_VOCABULARY = "headings_from_vocabulary"

    # Whether a signed in patron may suggest a title for the library to buy, and
    # staff read the suggestions (ticket 879, owner Q401). Off by default and read
    # with library mode by `settings_store.suggestions_are_taken`. No migration:
    # nothing took suggestions before.
    PURCHASE_SUGGESTIONS_ENABLED = "purchase_suggestions_enabled"

    # The patron lifecycle (ticket 875, owner Q400): whether a lapsed patron
    # is locked, anonymised and deleted on the ticker, and after how many
    # months with no loan or sign in each stage comes. Off by default and read
    # with library mode by `lifecycle.periods`. No migration: nothing ran it before.
    PATRON_LIFECYCLE_ENABLED = "patron_lifecycle_enabled"
    PATRON_LOCK_MONTHS = "patron_lock_months"
    PATRON_ANONYMISE_MONTHS = "patron_anonymise_months"
    PATRON_DELETE_MONTHS = "patron_delete_months"

    # How many days a returned loan is kept, as whole days; `forever` keeps it,
    # and empty means nobody chose, so the mode's default reads
    # (`circulation.retention`). Written only through `PUT
    # /api/loans/circulation/retention`, which asks for the count of loans a
    # period deletes when it is shorter than the one in force.
    LOAN_RETENTION = "loan_retention"
    # Whether an admin has applied a retention period through that route. Until
    # then nothing is pruned, so a mode's default deletes nothing (ticket 25).
    LOAN_RETENTION_CONFIRMED = "loan_retention_confirmed"

    # How many days a loan of a file runs (owner, Q152): its own setting
    # rather than the desk's loan rule, because a file loan is usually shorter
    # than a book loan and is never renewed. Written through `PUT
    # /api/digital-loans/rule`, read by `digital_loans.period_days`.
    DIGITAL_LOAN_DAYS = "digital_loan_days"

    # A library's own Readium LCP servers (ticket 842, phase L1). Written only
    # through `PUT /api/lcp/settings` and read by `lcp.servers`, which answers
    # none outside library mode or while one is missing. Experimental: verified
    # against the test profile only. The password is sealed (`SECRET_KEYS`), and
    # named `LCP_CREDENTIAL` because a name holding "password" beside a string
    # literal is a hard coded password to bandit.
    LCP_SERVER_VERSION = "lcp_server_version"
    LCP_LICENSE_SERVER_URL = "lcp_license_server_url"
    LCP_STATUS_SERVER_URL = "lcp_status_server_url"
    LCP_USERNAME = "lcp_username"
    LCP_CREDENTIAL = "lcp_password"
    LCP_PROVIDER_URI = "lcp_provider_uri"

    # A library's OpenAthens API connector (ticket 916). Written only through
    # `PUT /api/openathens/settings` and read by `openathens.connection_in_force`, which
    # answers none outside library mode or while one is missing. Experimental:
    # verified against OpenAthens' documentation only. Both secrets are sealed
    # (`SECRET_KEYS`). The pseudonym key is 32 random bytes Endpaper draws
    # itself, never sent anywhere, so OpenAthens cannot turn a patron's
    # pseudonym back into the patron.
    OPENATHENS_CONNECTION_URI = "openathens_connection_uri"
    OPENATHENS_CONNECTION_ID = "openathens_connection_id"
    OPENATHENS_API_KEY = "openathens_api_key"
    OPENATHENS_PSEUDONYM_KEY = "openathens_pseudonym_key"

    # Whether the patron validation door answers (owner, Q206): EZproxy asks
    # whether a patron's card and password are valid. Off by
    # default, read with patron accounts being offered, so it answers nothing
    # outside library mode, over plain HTTP or under proxy auth. Written
    # through `PUT /api/patron-validation`, read by `patron_access.door_open`.
    PATRON_VALIDATION_ENABLED = "patron_validation_enabled"
    # Whether SIP2 answers a vendor asking the same question over its own TLS
    # port, with the same callers. Off by default, and off outside library mode
    # or under proxy auth. Written through `PUT /api/patron-validation`, read by
    # `patron_access.sip2_open`.
    SIP2_ENABLED = "sip2_enabled"


class LcpServerVersion(StrEnum):
    """Which Readium LCP server a library runs, since the two speak different APIs.

    `v1` is the pair `lcpserver` and `lsdserver`, each at its own address. `v2` is
    the single server that answers both, so its status address is its own.
    """

    V1 = "v1"
    V2 = "v2"


class OverdueSender(StrEnum):
    """Which channel a reminder went out on.

    A closed set because the result reports one outcome per sender and the
    client renders each: a string would let a new sender arrive on screen with
    no label and no test noticing.
    """

    #: The app itself. Listed first because it is the one channel that needs
    #: nothing from the household: no receiver, no mailbox, no bot token.
    #:
    #: **It does not push, and `notifications.pushes_outward` is where that is
    #: decided.** Nothing is handed to anything: the notice is read from
    #: `GET /api/loans/overdue/mine` by the member it concerns. That is why it
    #: is the one sender whose audience has a viewer, and so the one that can
    #: carry a member's own private books without disclosing them.
    IN_APP = "in_app"
    WEBHOOK = "webhook"
    EMAIL = "email"
    TELEGRAM = "telegram"
    #: One mail per patron, about that patron's own overdue loans, to the
    #: address on their record. The one pushing sender whose audience is a
    #: person rather than a channel, so the one that names a private Book: the
    #: borrower holding it (owner, 2026-11-22). Its loans are its own selection,
    #: `notifications.due_for_patrons`, not the digest the other three share.
    PATRON_MAIL = "patron_mail"
    #: The patron notices of ticket 845, one each, so each has its own health
    #: row and tally (owner, Q253). **Never a channel of the digest**: each is
    #: its own pass on the tick, and `notifications._NOTICES` keeps them out of
    #: `run_digest`.
    PICKUP_READY = "pickup_ready"
    PICKUP_LAPSING = "pickup_lapsing"
    DUE_SOON = "due_soon"
    #: The expiry notice of ticket 877: one patron told their registration ends
    #: soon. Kept out of the digest by `notifications._NOTICES` like the three above.
    EXPIRY = "expiry"
    #: The automatic renewal digest of ticket 854: one mail per patron per run,
    #: what renewed by itself and what did not. A notice of `_NOTICES` too.
    AUTO_RENEWAL = "auto_renewal"


class PatronBlockKind(StrEnum):
    """Why a stored block stops a patron borrowing (ticket 851, owner Q390).

    The two blocks a computation cannot find: the overdue count and the fee
    blocks are read at the lend and never stored (`circulation.restriction`).
    Constrained by `ck_patron_blocks_kind`.
    """

    #: Placed by staff at the record, with a reason and an optional end date.
    MANUAL = "manual"
    #: Days without borrowing for a late return (ticket 858, Q394), written at
    #: a return, a late renewal or a declare lost by `circulation.suspend`
    #: where the borrower's terms suspend (Q411, Q412).
    SUSPENSION = "suspension"


class PatronMessageKind(StrEnum):
    """Which mail went to a patron, as their message log keeps it (ticket 891, owner Q353).

    **Every mail sent to a patron**, so the record's list is complete and a desk
    member never wrongly tells a patron nothing was mailed. A closed set for
    `OverdueSender`'s reason. The five tick notices share their sender's value,
    so `notifications` logs a sender by it.
    """

    PATRON_MAIL = "patron_mail"
    PICKUP_READY = "pickup_ready"
    PICKUP_LAPSING = "pickup_lapsing"
    DUE_SOON = "due_soon"
    EXPIRY = "expiry"
    #: Which contact details changed (Q134, Q299): one row per address it went to.
    CONTACT_CHANGED = "contact_changed"
    #: A confirmed change of address, told to the address it replaced.
    EMAIL_CHANGED = "email_changed"
    #: The code that confirms a new address, mailed to that address.
    EMAIL_CODE = "email_code"
    INVITE_CODE = "invite_code"
    #: A reset code: the desk's, or one asked for as a forgotten password.
    RESET_CODE = "reset_code"
    PASSWORD_CHANGED = "password_changed"  # noqa: S105  a kind of mail, not a secret
    #: A request typed with the patron's card at a Lectern (Q131, Q291).
    TYPED_REQUEST = "typed_request"
    #: A printed overdue notice (ticket 876), logged when an admin marks its job
    #: printed: paper counts as mail here, so the list stays complete.
    OVERDUE_LETTER = "overdue_letter"
    #: The automatic renewal digest (ticket 854), under its sender's value.
    AUTO_RENEWAL = "auto_renewal"


class OverdueNotifyReason(StrEnum):
    """Why the overdue digest sent nothing.

    A closed set rather than the prose in `detail`, because the client has to
    *render* the difference and a sentence is not something it can branch on.
    Without it a broken webhook and a quiet week were the same string on the
    screen, which is the exact confusion the "send now" button exists to clear
    up.

    `detail` stays beside it, and the two are not the same thing: this is what
    happened, in a form code can test; that is a sentence for a log or an API
    caller with no message catalogue of its own.
    """

    #: The toggle is off.
    DISABLED = "disabled"
    #: No webhook address is stored, or the stored one is not http(s).
    NO_URL = "no_url"
    #: Nothing is overdue, or everything overdue was chased recently enough.
    NOTHING_DUE = "nothing_due"
    #: The request was made and failed. The loans are left to be retried.
    UNREACHABLE = "unreachable"
    #: The sender is switched on and its configuration cannot be used. Distinct
    #: from `NO_URL`, which is the webhook's own empty-destination case: this
    #: one covers a mail server with no host, credentials that would cross the
    #: wire in the clear, and a Telegram chat id that is not a chat id. A
    #: refusal an operator can act on reads differently from a receiver that
    #: was tried and did not answer.
    MISCONFIGURED = "misconfigured"
    #: The in app notice is the only channel switched on, so nothing was sent
    #: anywhere and nothing was meant to be. Distinct from `DISABLED`, which
    #: says reminders are off: here they are on and every member reads them in
    #: the app. It is also the reason `notified_at` is not stamped on such a
    #: run, because no reminder went out to be stamped for.
    IN_APP_ONLY = "in_app_only"
    #: A sender raised something that is neither a refusal nor a transport
    #: failure: a case the code does not anticipate. Distinct from
    #: `UNREACHABLE`, because nothing says a request was made, and from
    #: `MISCONFIGURED`, because nothing says a setting is wrong. It is that
    #: channel's failure, so the others still run, and it is broken at once,
    #: because nothing says it is transient either. The server log names the
    #: exception's type and where it was raised; the loans are left to retry.
    UNEXPECTED = "unexpected"
    #: A patron a notice is for has no usable email address, so their notice
    #: was not sent. Reported rather than skipped, so a notice nobody could
    #: address is never a notice nobody hears about. Decided before any socket
    #: is opened, like `MISCONFIGURED`, and cleared by a person (an address on
    #: the record, or the switch off) or, for the ready, lapsing and due soon
    #: notices, by a run that selects nothing (`notifications._nothing_to_send`).
    NO_ADDRESS = "no_address"


class Locale(StrEnum):
    EN = "en"
    DE = "de"


class WelcomeFit(StrEnum):
    """How a welcome image meets a screen of another shape.

    `fill` covers the screen and crops around the focus point, `fit` shows the
    whole image with the template's pattern in the bars, and `stretch` distorts
    it to the screen. The frontend draws all three; the server only stores which.
    """

    FILL = "fill"
    FIT = "fit"
    STRETCH = "stretch"


class ThemeMode(StrEnum):
    """Light, dark, or whatever the reader's operating system is asking for.

    A closed set, so the server owns it: unlike the palette and the wallpaper,
    which are a stylesheet and a drawing routine the frontend can add to
    without redeploying anything here, these three are the only answers there
    will ever be.
    """

    LIGHT = "light"
    DARK = "dark"
    SYSTEM = "system"


class BulkAction(StrEnum):
    """What a bulk selection does to the books in it.

    One endpoint per verb would be a near-identical handler per member below,
    each repeating the same permission walk and the same three-way result. The
    verb is a field instead.
    """

    # No count in the docstring above, deliberately: a number beside the list it
    # counts goes stale in silence, and this one did.
    ADD_TAG = "add_tag"
    REMOVE_TAG = "remove_tag"
    SET_STATUS = "set_status"
    SET_OWNERSHIP = "set_ownership"
    SET_LOCATION = "set_location"
    # File a selection into a collection, or out of one: an empty value clears
    # it, the same way SET_LOCATION's empty string unpacks a box.
    SET_COLLECTION = "set_collection"
    DELETE = "delete"
    # Give each owned copy in the selection an accession number, minted from
    # its row. Idempotent: a copy that has one keeps it.
    ASSIGN_ACCESSION = "assign_accession"
    # The copy details a batch edit sets (ticket 864). Each clears on an empty
    # value, as SET_LOCATION does, since a blank is a real answer for every one.
    SET_CONDITION = "set_condition"
    SET_LENDING = "set_lending"
    SET_FORMAT = "set_format"
    SET_PURCHASE_SOURCE = "set_purchase_source"
    # An ISO date, `2024-05-01`.
    SET_PURCHASED_AT = "set_purchased_at"


class CustomFieldKind(StrEnum):
    """What a Library said one of its own fields holds.

    **Declared per field, never detected from the value**, and the difference
    matters at exactly one place: whether the Book page renders the value as a
    link. Detection reads a member typing prose that happens to start with
    `http` as a URL, and it reads a URL somebody meant as text the same way.
    The Library already has to name the field, so it can say what goes in it.

    TEXT is the default and the safe one: nothing is ever linked from a TEXT
    field, whatever the value looks like.

    URL is a link out to another system, which is the requirement this feature
    exists for: a Book's page in a calibre-web instance. **The declaration is
    not the permission.** `custom_fields.link_target` re-reads the value on
    every serialisation and returns a target only for `http` and `https`, so a
    row that reached the table without passing the write check (a restore, a
    hand edit) is served as text rather than as a link.
    """

    TEXT = "text"
    URL = "url"


class CatalogueSource(StrEnum):
    """A catalogue this build can ask about a book.

    **The values are the strings `metadata.py` already used**, because they are
    not only a settings vocabulary: `catalogue.Record.source` and
    `Record.sources` carry them, `targets.SEEDED` is keyed on them, and
    `metadata._MATCH_PRECEDENCE` names them. Declaring the set changes nothing
    downstream and buys two things: a closed union in the generated client, and
    a roster `sources.parse` can validate a stored row against.

    **Not every source answers every question**, and the split is real rather
    than incidental. BNF and LOC are title search only, because neither was
    worth an ISBN request. NKP, BNE, BNA, BNU, BN_PL, LIBRIS, KB_DK, BIBSYS,
    MELINDA, SBN, PORBASE, OSZK and SNK are the other way round, **lookup only**, and
    for two different reasons. The NKP's,
    the BNA's and the BNU's is the server's: each renders one populated record
    per response whatever page size is asked for, so a search for ten
    candidates would be ten requests. The rest is ours: nobody has measured
    what a search at any of them would find, so each holds the conservative
    default. See `sources.LOOKUP_SOURCES` and
    `SEARCH_SOURCES`, which is why those are two sets and not one.

    **Two members need a credential and are free**: the BNA and the BNU. What
    that costs the roster's rules is on `sources.NEEDS_A_KEY`.
    """

    OPEN_LIBRARY = "open_library"
    GOOGLE_BOOKS = "google_books"
    DNB = "dnb"
    K10PLUS = "k10plus"
    OENB = "oenb"
    NLG = "nlg"
    NKP = "nkp"
    BNF = "bnf"
    LOC = "loc"
    #: The Biblioteca Nacional de España. Alma SRU on the OPAC hostname, MARC21,
    #: and the ÖNB's profile exactly. #91.
    BNE = "bne"
    #: The Biblioteca Nacional Argentina. The NKP's profile exactly, over the
    #: same bare Dublin Core, and the first source here that is free and
    #: credentialled at once: see `sources.NEEDS_A_KEY`. #116.
    BNA = "bna"
    #: The Biblioteca Nacional de Uruguay. The BNA's profile exactly: another
    #: Aleph behind the same YAZ front end, the same bare Dublin Core, and a
    #: login its library publishes. #117.
    BNU = "bnu"
    #: The Biblioteka Narodowa, Poland's national library. Alma SRU and MARC21,
    #: the BNE's profile exactly. `BN_PL` rather than `BNP`, which is the
    #: Portuguese national library's own abbreviation and a candidate here.
    BN_PL = "bn_pl"
    #: LIBRIS, the Swedish union catalogue the National Library of Sweden runs.
    #: SRU and MARC21 on its own server rather than on Alma, and a union
    #: catalogue like K10plus rather than a legal deposit one.
    LIBRIS = "libris"
    #: Det Kgl. Bibliotek, the Royal Danish Library. Alma SRU and MARC21, the
    #: BNE's profile at a third Alma tenant. `KB_DK` rather than `KB`, which is
    #: also the National Library of Sweden's and the Dutch one's own name.
    KB_DK = "kb_dk"
    #: The BIBSYS network, the Norwegian union catalogue of research and public
    #: libraries, which the National Library of Norway's records join. Alma's
    #: network zone over SRU and MARC21, so the BNE's profile once more.
    BIBSYS = "bibsys"
    #: Melinda, the Finnish union catalogue the National Library of Finland
    #: runs. SRU and MARC21 on its own server rather than on Alma, LIBRIS's
    #: shape.
    MELINDA = "melinda"
    #: The Servizio Bibliotecario Nazionale, Italy's union catalogue, which the
    #: ICCU runs. Z39.50, asked for its MARC21 view of records it keeps in
    #: UNIMARC.
    SBN = "sbn"
    #: PORBASE, the Portuguese union catalogue the Biblioteca Nacional de
    #: Portugal runs. Z39.50 and UNIMARC, the only syntax it answers in.
    PORBASE = "porbase"
    #: The Országos Széchényi Könyvtár, Hungary's national library. Z39.50 and
    #: MARC21.
    OSZK = "oszk"
    #: The Slovenská národná knižnica, Slovakia's national library. Z39.50 and
    #: MARC21.
    SNK = "snk"


class RegisteredCatalogue(StrEnum):
    """A catalogue in the curated registry this build ships: `registry.ENTRIES`.

    **Closed, and a second enum rather than more `CatalogueSource` members.** A
    `CatalogueSource` is asked by default and has a measured place in
    `sources.DEFAULT_ORDER`; one of these is asked by nobody until an admin
    picks it, and has no measurement to place it by, so a pick is asked only
    after the whole chain missed: `sources.Plan.picked`. Folding them would put
    an unmeasured catalogue into every household's roster on upgrade.

    **Closed because the registry is vendored**: a member is a reachable host
    this build ships, so adding one is a diff somebody reads, which is the
    property ticket 148 exists for. `registry` refuses at import a member with
    no entry and an entry with no member, and a value one `CatalogueSource`
    already spells: the test route tries `CatalogueSource` first, so the entry
    could not be named, and logins and `sources.Plan` key on the same string.
    """

    #: The National Library of Scotland. Alma SRU, MARC21.
    NLS = "nls"
    #: The National Library of Israel. Alma SRU, MARC21.
    NLI = "nli"
    #: The CSIC library network, the union catalogue of Spain's National
    #: Research Council. Alma SRU, MARC21.
    CSIC = "csic"


class Disposition(StrEnum):
    """How one catalogue answered one question, and nothing about what it said.

    **The vocabulary `z3950.py` names**, refused, unreachable and answered
    nothing, plus the case those three are the failures of. A registry entry's
    evidence and an admin's test of a source both report one, so a curation
    record and a probe result are one shape (owner, 2026-09-05).
    """

    #: It returned a record for the ISBN asked that the reader believed.
    ANSWERED = "answered"
    #: It replied and returned nothing this build believes: no record, or one
    #: whose identity check failed.
    ANSWERED_NOTHING = "answered_nothing"
    #: It replied, and the reply was a no: a diagnostic, an error status, a
    #: rate limit, or bytes no reader could take.
    REFUSED = "refused"
    #: Nothing replied inside the bound: no connection, or no answer in time.
    UNREACHABLE = "unreachable"


# A member per `CatalogueSource` is checked below the class rather than
# generated: a `StrEnum` cannot extend another, and a functional `StrEnum(...)`
# call is a type mypy cannot read members off. No migration for a new member:
# the column is a plain `String(20)` behind `models.DegradingEnum`.
class RecordOrigin(StrEnum):
    """Where a Book's record came from: a catalogue, a file, an import, or a person.

    **A closed set rather than a free string**, so every surface can label each
    value and a stored value nobody can name degrades to unknown rather than
    arriving on screen untranslated. Every `CatalogueSource` is a member under
    its own value, and so is every `RegisteredCatalogue`; the rest are the
    origins that are not a catalogue.

    **Closed across a registry refresh because a refresh is a commit.** A new
    `RegisteredCatalogue` member without an origin is refused at import below,
    and the frontend's catalogue name test then refuses a frontend with no
    label for it. An entry a later snapshot drops may keep its member here,
    so the books it supplied keep their label; removing it is safe too, since
    a stored value nobody names reads as unknown.

    **Where the record came from, never whether it was changed since.** That is
    `books.record_modified_here`, and why the two are two columns is on
    `models.Book`.
    """

    OPEN_LIBRARY = "open_library"
    GOOGLE_BOOKS = "google_books"
    DNB = "dnb"
    K10PLUS = "k10plus"
    OENB = "oenb"
    NLG = "nlg"
    NKP = "nkp"
    BNF = "bnf"
    LOC = "loc"
    BNE = "bne"
    BNA = "bna"
    BNU = "bnu"
    BN_PL = "bn_pl"
    LIBRIS = "libris"
    KB_DK = "kb_dk"
    BIBSYS = "bibsys"
    MELINDA = "melinda"
    SBN = "sbn"
    PORBASE = "porbase"
    OSZK = "oszk"
    SNK = "snk"
    #: The registry's entries, `RegisteredCatalogue`, asked on a scan once picked.
    NLS = "nls"
    NLI = "nli"
    CSIC = "csic"
    #: Typed by a member, or sent by a client that named no other origin.
    MANUAL = "manual"
    #: Read off the book's own file, or its name, on the scan page.
    FILE = "file"
    #: A reading history export, `importing.Import`.
    CSV_IMPORT = "csv_import"
    #: Another institution's MARCXML file, `importing.MarcImport`.
    MARC_IMPORT = "marc_import"
    #: A member's own library server, `importing.OpdsImport`.
    OPDS_IMPORT = "opds_import"
    #: A Calibre library read in the browser.
    CALIBRE_IMPORT = "calibre_import"
    #: A store's export or a reading device's database, read in the browser.
    STORE_IMPORT = "store_import"
    #: Another repository's records, harvested over OAI-PMH: `harvester.py`.
    OAI_HARVEST = "oai_harvest"
    #: A catalogue an admin typed, `added.py`. Which one is
    #: `instances.record_typed_catalogue`, null once that catalogue is removed.
    TYPED_CATALOGUE = "typed_catalogue"
    #: A vendor's record set, `models.RecordSet`: which one is `books.record_set_id`.
    RECORD_SET = "record_set"

    @classmethod
    def of_catalogue(cls, name: str) -> RecordOrigin | None:
        """The origin a catalogue's record carries, or None for a name no catalogue has.

        A name rather than a `CatalogueSource`, because `catalogue.Record.leading`
        is a string: a record a test or a file reader labels `marc` is no
        catalogue's, and answers None rather than raising. A picked registry
        entry is a catalogue: without it, a book a pick supplied would read as
        having no origin, and a refresh from one would flag the book as changed
        here rather than say where the record came from.

        **A typed catalogue's key answers `TYPED_CATALOGUE`**, the same for every
        one of them: which one is `instances.record_typed_catalogue`, written
        beside it, because the set is open and an enum is not.
        """
        if ADDED_KEY.fullmatch(name):
            return cls.TYPED_CATALOGUE
        return cls(name) if name in _CATALOGUES else None


#: A typed catalogue's key: `added_` and eight lower case hex digits. Here rather
#: than in `targets`, whose `AddedCatalogue` reads it, so `RecordOrigin.of_catalogue`
#: tells one without importing what builds a target. `fullmatch`, so a trailing
#: newline is refused too.
ADDED_KEY: Final = re.compile(r"added_[0-9a-f]{8}")

#: Every name a catalogue's record can lead with: the roster and the registry.
_CATALOGUES: Final[frozenset[str]] = frozenset(map(str, CatalogueSource)) | frozenset(
    map(str, RegisteredCatalogue)
)

#: Refused at import, for `book_columns._MISFILED`'s reason: a catalogue added to
#: the roster or the registry without an origin of its own would answer a lookup
#: whose record then reads as coming from nowhere.
_SOURCES_WITHOUT_AN_ORIGIN = _CATALOGUES - set(map(str, RecordOrigin))
if _SOURCES_WITHOUT_AN_ORIGIN:
    raise RuntimeError(
        "Every CatalogueSource and RegisteredCatalogue is a RecordOrigin under the same value, and these "
        f"are not: {sorted(_SOURCES_WITHOUT_AN_ORIGIN)}. Add each to RecordOrigin."
    )


class HarvestFormat(StrEnum):
    """The serialisation a harvest read a repository in: `harvester.py` chooses it.

    MARCXML wherever a repository offers it, and Dublin Core only where it does
    not, since that is the protocol's mandatory format and carries less: no
    heading, no series, no role on a name. The preview and the result name it so
    an admin knows a Dublin Core run brings thinner Books.
    """

    MARCXML = "marcxml"
    DUBLIN_CORE = "dublin_core"


class RecordSetLoadKind(StrEnum):
    """What a record set's file says about the set (ticket 896).

    The three kinds a vendor ships, as Koha and Evergreen load them.
    """

    #: The whole set: a record the file leaves out is withdrawn once it is read to its end.
    FULL = "full"
    #: Changes only: new and changed records, and each record whose leader/05 is `d` withdrawn.
    DELTA = "delta"
    #: Withdrawals only: every record the file names is withdrawn.
    DELETES = "deletes"


class RecordSetSerialisation(StrEnum):
    """How a record set's file is written: binary MARC or MARCXML."""

    ISO2709 = "iso2709"
    MARCXML = "marcxml"


class RecordSetSource(StrEnum):
    """Where a record set's file was read from: sent with the request, or a
    file in the folder the operator mounts (owner Q329)."""

    UPLOAD = "upload"
    FOLDER = "folder"


class SourceFamily(StrEnum):
    """Which kind of thing a source is, and there are two of them.

    **The consequence, which is what belongs here.** Each family has its own
    registry, and one registry would let a member's imported library be selected
    as a source answering another member's ISBN scan. `CatalogueSource` is the
    catalogue registry's key space and every door onto the lookup path is keyed
    on it, so the refusal is by construction rather than by a check.
    `targets.FAMILY` names which family that registry is, and
    `tests/test_decoders.py::TestTwoFamiliesMeanTwoRegistries` is the guard.

    **What the two families share is a contract rather than a registry**: one
    output type, `catalogue.Record`; one failure rule, that a bad record fails
    alone and never the batch; and one capability vocabulary, `Capability`.

    Why they are two rather than one, on trust, direction, where they run and
    cardinality, is in `docs/decisions.md`.
    """

    CATALOGUE = "catalogue"
    IMPORT = "import"


class Capability(StrEnum):
    """What a source can be asked for, in one vocabulary across both families.

    **One vocabulary and not one per family**, because a catalogue that answers
    no ISBN and an OPDS server that serves no ISBN are the same statement. A
    member only one family could ever have is a sign the split is being papered
    over rather than a reason to add one.

    **Declared as a set rather than grown one boolean at a time**, which is the
    shape taken from Calibre's metadata `Source`: capabilities are a frozenset
    on the provider there, and have been across a large number of providers for
    years. The test of the shape is that a reader of one row can answer "what is
    this source for" without consulting five other constants, and that a fifth
    member does not mean touching every call site. `targets.Target.capabilities`
    is where a catalogue row answers it.

    **Not a declaration of which fields a source can supply**, and that is a
    deliberate split rather than an omission. Calibre keeps `touched_fields`
    separate from `capabilities` for the same reason: they answer different
    questions. Here the field question is already answered by the output type
    both families share, `catalogue.Record`, whose optional fields are exactly
    "what this record carried"; a second set naming the same thing would be a
    fact stored twice and nothing reads it today.
    """

    #: Answers a lookup by ISBN: one identifier in, at most one record out.
    ANSWERS_ISBN = "answers_isbn"
    #: Answers a search by title terms: several candidates out, ranked here.
    ANSWERS_TITLE_SEARCH = "answers_title_search"
    #: Costs money per request, so asking it about a book something else already
    #: answered is a bill for nothing. See `sources.Plan.lookup_together`.
    METERED = "metered"
    #: Needs a credential the household supplies, so an install without one has
    #: a source in the list that can never answer.
    NEEDS_A_CREDENTIAL = "needs_a_credential"


class Transport(StrEnum):
    """Which door a catalogue target's request goes out of.

    **A field of the row, read by one dispatcher**: `metadata._DOORS` holds one
    door per member and refuses at import to hold fewer, so nothing above it
    asks which protocol answered. What a row on each transport must carry is
    `targets.Target`'s to refuse.

    **Here rather than in `targets.py`** because `models.py` derives
    `ck_catalogue_targets_transport` from it, and a foundation importing the
    catalogue layer would point up the stack. `targets.Transport` is this
    class, re-exported.
    """

    SRU = "sru"
    #: Z39.50 through `z3950.py`'s seam: no HTTP, no redirect, no content
    #: encoding, and its own byte and time bounds.
    Z3950 = "z3950"
    #: Not SRU and not Z39.50: a JSON API of the target's own design, with its
    #: own adapter. Open Library and Google Books, and nothing else. A row here
    #: carries an address and its capabilities and no query fields at all,
    #: because there is no query grammar to name.
    BESPOKE = "bespoke"


class RecordCharset(StrEnum):
    """The character set a Z39.50 target's records arrive in, which the client converts from.

    **Data on the row, because the record cannot be trusted to say.** A MARC21
    record declares its set in leader/09 and a UNIMARC one in `100 $a/26-29`,
    but the client renders text before any reader sees a leader, and a set read
    wrongly is every accented letter wrong with nothing raised. So each row
    names what its target was measured sending, and the client converts from
    that to UTF-8.

    **The seam's spelling, not the client's**, for the reason `z3950.Syntax`
    gives: the client maps these to whatever its library calls them.
    """

    #: ISO 10646 as UTF-8, which needs no conversion.
    UTF8 = "utf8"
    #: MARC-8, the MARC21 default where leader/09 is blank.
    MARC8 = "marc8"
    #: ISO 5426, which a UNIMARC record declares as `0103` in `100 $a/26-29`.
    ISO5426 = "iso5426"


class VerificationProvenance(StrEnum):
    """Who said this account's address is that person's.

    The same shape as `AuthorityProvenance` and for the same reason: an admin
    marking an account verified is an assertion about a person, and a column
    holding only the assertion cannot afterwards say who made it. Owner's
    decision on issue #104.

    A closed set, so the settings screen and the member list can label each
    without a string arriving on screen with no translation.

    `email_verified_by_user_id` is set on `ADMIN` and on nothing else. That
    pairing is not a check constraint, because adding one to `users` forces a
    batch rewrite of a table that now carries a self referential foreign key;
    `accounts.record_verification` is the one writer and
    `tests/test_accounts.py::TestOnlyAnAdminAssertionNamesAnAdmin` is what keeps
    it true.
    """

    #: Nobody was asked. The account existed before the policy, or was created
    #: while it was off. Every row the migration backfilled reads this.
    NOT_REQUIRED = "not_required"
    #: The member returned a code sent to the address on the account.
    EMAIL = "email"
    #: An admin asserted it from the settings screen. The only value that names
    #: a person.
    ADMIN = "admin"
    #: A directory authenticated the account, so this app was never the one
    #: holding the credential and has nothing of its own to verify.
    DIRECTORY = "directory"


class CredentialProvenance(StrEnum):
    """Which of the four levels supplies a catalogue's login, if any.

    **One field rather than a booleans per level, because the levels are ordered
    and a set of booleans is not.** `credential_from_env` and `has_credential`
    were two of the four answers spelled as two flags, which admits combinations
    the ladder cannot produce and leaves a screen deciding which flag to believe.
    `credentials._resolve` walks the ladder once and this is what it answers.

    **Not a claim that the credential works.** `unreadable` beside it is that,
    and the two are separate axes: a level in force can be in force and broken,
    which is what a pinned variable set to nonsense and a stored login under a
    rotated key both are.
    """

    #: Nothing supplies one. The source cannot authenticate.
    NONE = "none"
    #: The deployment pinned it, `CATALOGUE_CREDENTIAL_<SOURCE>`. Wins over
    #: everything and cannot be edited from a screen.
    ENV = "env"
    #: An admin entered it and it is sealed in `catalogue_credentials`.
    STORED = "stored"
    #: The catalogue publishes its own login and this build carries it. The
    #: bottom of the ladder by construction: see `targets.ShippedCredential`.
    SHIPPED = "shipped"


class CredentialKind(StrEnum):
    """What a catalogue wants before it answers, as a compliance reader names it.

    **Two kinds and not one flag**, because a policy is written about them
    separately: an API key is this deployment's own account at a commercial
    service, sent in a query string; a login is the institution's account at
    another library's server. `targets.Target.credential_kind` derives it from
    the row's `needs_key` and `secret`.
    """

    #: Answers anybody.
    NONE = "none"
    #: The deployment's own key at a metered commercial API. Google Books.
    API_KEY = "api_key"
    #: A username and password at the catalogue's own server.
    LOGIN = "login"


class HighlightSource(StrEnum):
    """Where a highlight came from, which is half of what names it there.

    `highlights.source_key` is only unique within one source, so the pair is
    the identity an import re-finds a row by: `models.Highlight` says what each
    source's key is.
    """

    #: A KOReader sidecar, `metadata.<ext>.lua`, read in the member's browser.
    KOREADER = "koreader"
    #: Readwise's own highlight id, written by the pull in `readwise.py`.
    READWISE = "readwise"


class ImageExtension(StrEnum):
    """An image format a cover, a further image or the login background is
    stored in. `config.ALLOWED_IMAGE_EXTENSIONS` is these values.

    **SVG is deliberately absent**: these files are served back from the
    app's own origin, and an SVG can carry script, which would make it a
    stored XSS vector. A member here is also a value
    `ck_cover_images_extension` admits, so adding one needs a revision.
    """

    JPEG = "jpeg"
    JPG = "jpg"
    PNG = "png"
    WEBP = "webp"


class MemberLoginService(StrEnum):
    """A service where a member holds a login of their own, sealed in
    `member_logins`.

    `models.MemberLogin` says why this kind of secret has a table to itself.
    """

    #: An access token from `readwise.io/access_token`, read by `readwise.py`.
    READWISE = "readwise"


class ReadwiseOutcome(StrEnum):
    """How the last pull of one member's Readwise highlights ended.

    Stored on the member's login so the account page can say it, and so the
    daily job can tell a member who needs to act from one who does not.
    """

    #: Every page was read and applied, so the cursor moved.
    SYNCED = "synced"
    #: A bound ended the walk early. What was read is kept; the cursor stays,
    #: so the next run reads those pages again.
    INCOMPLETE = "incomplete"
    #: Readwise answered 401: the token was revoked or mistyped.
    REFUSED = "token_refused"
    #: Readwise answered 429. The next run tries again.
    RATE_LIMITED = "rate_limited"
    #: Readwise could not be reached or answered something unreadable.
    UNAVAILABLE = "unavailable"
    #: The sealed token cannot be opened here: no key, or a different one.
    UNREADABLE = "unreadable"


@overload
def member_or[E: StrEnum](enum: type[E], stored: object, default: E, *, context: str | None = None) -> E: ...


@overload
def member_or[E: StrEnum](
    enum: type[E], stored: object, default: None, *, context: str | None = None
) -> E | None: ...


def member_or[E: StrEnum](
    enum: type[E], stored: object, default: E | None, *, context: str | None = None
) -> E | None:
    """The member this stored value names, or the default, never an exception.

    **The read end of the bargain every unconstrained enum column strikes.** A
    column holding one of these is a plain VARCHAR, so the set is enforced by a
    `CheckConstraint` or by nothing: `backup.restore` inserts through Core,
    where no Pydantic model and no `@validates` hook fires, so an archive older
    than a constraint decides the value. `enum(stored)` on a value outside the
    set raises `ValueError`, and it raises where the row is read rather than
    where it was written, which for a listing is a 500 on the whole page
    instead of one wrong card.

    SQLite cannot ALTER a CHECK, so a constraint costs a table rebuild in a
    migration every time the enum grows. That is a fair price for a closed enum
    and a recurring tax on one that is not, and this is what the second kind
    pays instead.

    **It logs, because the degrade is still data loss nobody can see.** The
    value that arrived is in the message: the whole point of a restore going
    quiet is that nothing afterwards says which rows it changed the reading of.

    Pure, and takes the stored value rather than a row, so the rule is a table
    of `(enum, stored) -> member | default` with no session and no HTTP behind
    it. `models.DegradingEnum` is what puts a column behind it.
    """
    if isinstance(stored, enum):
        return stored
    if stored is None:
        return default
    try:
        # **`str(stored)` and not `stored`**, because the parameter is `object`
        # on purpose: a column can hand back an integer or a blob, and
        # `StrEnum` takes a `str`. A member's value is a string, so this can
        # only ever succeed on something that was already one, and everything
        # else falls to the `ValueError` below with its value in the log.
        return enum(str(stored))
    except ValueError:
        logger.warning(
            "%s holds %s, which is not a %s; reading it as %r",
            # The enum's name when the caller has nothing more specific. A
            # column cannot say which row it was reading, and the one caller
            # that can say so passes it.
            context or enum.__name__,
            # **Clipped, and that is not tidiness.** This fires once per row per
            # column on every read, the column's declared length bounds nothing
            # in SQLite, and the reader can be the unauthenticated public
            # catalogue. `logvalues` holds the measurement.
            clipped(stored),
            enum.__name__,
            default,
            # Spelled as `logs.event` returns it, since `logs` imports this module.
            extra={
                "event": "stored_value.degraded",
                "fields": {"read_as": context or enum.__name__, "enum": enum.__name__, "default": default},
            },
        )
        return default


class VocabularyLoadPhase(StrEnum):
    """Where a background load of a vocabulary's local copy stands.

    Held in memory by `vocabulary_copy` and never stored: a load that finished
    is a `vocabulary_copies` row, and one under way when the process stopped is
    simply not running any more.
    """

    #: Waiting for another vocabulary's load to finish.
    QUEUED = "queued"
    #: Downloading the release from its source.
    FETCHING = "fetching"
    #: Turning the release into entries.
    CONVERTING = "converting"
    #: Writing the entries beside the copy in use.
    LOADING = "loading"
    #: Stopped. The copy in use, or none, still answers.
    FAILED = "failed"


class StaffAction(StrEnum):
    """One kind of staff action the staff action log keeps (ticket 890, owner Q404).

    `staff_log` is the one writer and `models.StaffActionEntry` the row.
    **Behind `models.DegradingEnum` rather than a CHECK**, for `RosterAction`'s
    reason: the set grows with what staff may change.
    """

    #: A due date typed on an open loan (`lending.redate`; owner, Q389).
    DUE_DATE_EDITED = "due_date_edited"
    #: A patron's record changed: a field, the card, the guarantor, the
    #: registration renewed.
    PATRON_EDITED = "patron_edited"
    #: A patron erased (`patrons.erase`), from their record.
    PATRON_ERASED = "patron_erased"
    #: A patron registered, by an admin or a member at the desk (Q231).
    PATRON_CREATED = "patron_created"
    #: A patron's account closed, and any code still waiting withdrawn.
    ACCOUNT_CLOSED = "account_closed"
    #: A loan taken back by staff, naming the loan and never its borrower (Q406).
    LOAN_RETURNED = "loan_returned"
    #: A loan renewed by staff, its due date before and after (Q406).
    LOAN_RENEWED = "loan_renewed"
    #: A setting changed, by its name.
    SETTING_CHANGED = "setting_changed"


class RosterAction(StrEnum):
    """One change to this library's catalogue configuration, as the history records it.

    Owner, 2026-11-25: every source configuration change is recorded, so an
    institution can justify its configuration to somebody else.
    `roster_log.record` is the one writer and `models.CatalogueRosterEvent` the
    row. **Behind `models.DegradingEnum` rather than a CHECK**, because the set
    grows with what an admin can change, and a member an older build does not
    know reads as unknown rather than failing the history panel.
    """

    #: A seeded source gained the library's own overlay (`forks.fork`).
    FORKED = "forked"
    #: An existing overlay was changed.
    FORK_EDITED = "fork_edited"
    #: An overlay was dropped, so the source runs on the shipped row again.
    FORK_REVERTED = "fork_reverted"
    #: The whole list went back to the measured default: the shipped order and
    #: switches, and every overlay dropped.
    LIST_RESET = "list_reset"
    #: The seeded sources' order or switches changed.
    PLAN_CHANGED = "plan_changed"
    #: A registry entry was picked.
    PICKED = "picked"
    #: A registry entry was dropped.
    DROPPED = "dropped"
    #: A catalogue an admin typed was added.
    ADDED = "added"
    #: A typed catalogue was removed. Its fields stay on this record.
    REMOVED = "removed"
    #: A typed catalogue was switched on, which reran its address checks.
    ENABLED = "enabled"
    #: A typed catalogue was switched off.
    DISABLED = "disabled"
    #: An archive replaced the configuration.
    RESTORED = "restored"


class LabelKind(StrEnum):
    """A spine label carries the call number; an item label carries the copy's code."""

    SPINE = "spine"
    ITEM = "item"


class LabelRefusal(StrEnum):
    """Why a copy got no label (`labels.layout`), or a patron no card (`labels.layout_cards`)."""

    #: A wanted or unconfirmed book is not on a shelf (`models.Book.take_accession`).
    NOT_OWNED = "not_owned"
    #: A copy the library held and has taken out of stock (`OwnershipStatus.WITHDRAWN`):
    #: told apart from `NOT_OWNED` because it was once here, and a member told "not
    #: owned" of it would doubt the record.
    WITHDRAWN = "withdrawn"
    #: A copy declared or marked lost (`OwnershipStatus.LOST`): not on a shelf to label.
    LOST = "lost"
    #: No number in the sheet's scheme: a spine label with nothing on it.
    NO_CALL_NUMBER = "no_call_number"
    #: Printing never mints: the bulk action is the column's one writer.
    NO_ACCESSION = "no_accession"
    #: A text holds a character the embedded font has no glyph for.
    CANNOT_DRAW = "cannot_draw"
    #: The call number, a card's name, or the code at `labels.MIN_MODULE`, is wider or
    #: taller than the label.
    DOES_NOT_FIT = "does_not_fit"


class PatronCodePurpose(StrEnum):
    """What a one time code handed to a patron does when it is redeemed.

    A closed set, stored in `patron_codes.purpose` under a check constraint.
    """

    #: Opens the patron's account: they choose a username and a password.
    INVITE = "invite"
    #: Sets a new password on the account the patron already holds.
    RESET = "reset"


class CodeDelivery(StrEnum):
    """How a patron's code reached them, which the desk's Account box shows."""

    #: Mailed to the address on the patron's record.
    MAIL = "mail"
    #: Printed on a slip the desk hands over.
    SLIP = "slip"


class ContactNotice(StrEnum):
    """Whether the patron was told of an admin's edit to their contact details (Q134).

    The edit saves in every case; this says whether the notice went, so the
    admin's screen can say when it did not.
    """

    #: Queued for the mail server, at each address on file before and after that it takes.
    SENT = "sent"
    #: No mail server is configured.
    NO_MAIL = "no_mail"
    #: No address on file before or after that the mail server takes.
    NO_ADDRESS = "no_address"


class PasswordSetVia(StrEnum):
    """How a patron's password was last set, shown to the patron.

    So a reset they did not ask for is visible to them: "set at the desk on
    20 Nov" is how a patron notices one.
    """

    #: Chosen when redeeming the desk's invite.
    INVITE = "invite"
    #: Reset by a code mailed to the patron.
    MAIL = "mail"
    #: Reset by a code the desk printed.
    DESK = "desk"
    #: Changed by the patron while signed in.
    SELF = "self"


class StationKind(StrEnum):
    """What a joined device is, which decides the token it holds and what it reaches.

    One table for both, because enrolment, the one time secret, the epoch and
    revocation are the same machine; `auth._live_device` refuses a row whose
    kind is not the token's, so neither token is ever accepted as the other.
    """

    #: A scanning station: acts as the member it was joined for, on the routes
    #: marked `station_route`.
    STATION = "station"
    #: A Lectern, the catalogue terminal for visitors: acts as nobody and
    #: reaches `/api/visit` alone.
    VISITOR = "visitor"


class PaperSize(StrEnum):
    """A plain paper a declared printer is loaded with, rather than a label stock.

    The office sheets and the two thermal rolls Q115 names; a slip format
    (`SlipFormat`) is drawn onto one of these. A printer loaded with labels
    names a stock instead (`models.Printer`).
    """

    A4 = "a4"
    A5 = "a5"
    #: An 80 mm thermal roll, cut by the printer after each slip.
    ROLL_80 = "roll_80"
    #: A 58 mm thermal roll, cut by the printer after each slip.
    ROLL_58 = "roll_58"


class SlipFormat(StrEnum):
    """How pickup slips are cut from their paper (ticket 825, Q115: all ten sizes).

    Each names the paper and how many slips it parts into; `slips.FORMATS`
    holds the geometry. The names follow the first design's ids.
    """

    #: F1: one slip on a whole A4 page, nothing to cut.
    A4_ONE = "a4_one"
    #: F2: A4 cut once across, two A5 slips.
    A4_TWO_ACROSS = "a4_two_across"
    #: F3: A4 cut once lengthwise, two long strips of 105 x 297 mm.
    A4_TWO_STRIPS = "a4_two_strips"
    #: F4: A4 cut into four long strips of 52.5 x 297 mm.
    A4_FOUR_STRIPS = "a4_four_strips"
    #: F5: A4 cut once each way, four A6 slips.
    A4_FOUR = "a4_four"
    #: F4b: A4 cut into four strips and once across, eight of 52.5 x 148.5 mm.
    A4_EIGHT = "a4_eight"
    #: F5a: A5 cut once lengthwise, two strips of 74 x 210 mm.
    A5_TWO_STRIPS = "a5_two_strips"
    #: F5b: A5 cut once each way, four of 74 x 105 mm.
    A5_FOUR = "a5_four"
    #: F6: an 80 mm roll, one slip of 80 x 120 mm each.
    ROLL_80 = "roll_80"
    #: F7: a 58 mm roll, one slip of 58 x 150 mm each.
    ROLL_58 = "roll_58"


class SlipLayout(StrEnum):
    """Where a pickup slip's two parts sit (Q116): three for strips, one for wider slips."""

    #: The copy on top, the patron part upright at the bottom edge. The default.
    TAIL = "tail"
    #: The surname large and turned along the bottom edge, read with books spine out.
    FLAG = "flag"
    #: The patron part at the bottom and again, turned over, at the top.
    BOTH_ENDS = "both_ends"
    #: Wide and short: the copy left, the patron right, for books laid flat.
    CARD = "card"


class PrintRole(StrEnum):
    """What a print job carries, which decides who may receive it (ticket 825, Q122).

    **Held by printers, not by devices**: a printer an admin declared on a
    station holds a role through `models.RoleHolder`, several printers may hold
    one role, and whichever claims a job first prints it. Spine and item labels
    are two roles because a library often loads them on different stocks.
    """

    #: A slip for a copy to fetch: a surname, an initial, the last four of a card.
    PICKUP_SLIP = "pickup_slip"
    SPINE_LABEL = "spine_label"
    ITEM_LABEL = "item_label"
    #: A library card, which carries the full card number: only a station
    #: acting as an admin receives it (Q124), and only an admin by hand.
    LIBRARY_CARD = "library_card"
    #: An overdue notice on paper for a patron with no email address (ticket
    #: 876): a name, a postal address and what they borrowed, so an admin alone
    #: prints it, by hand, since no layout is offered for it.
    OVERDUE_NOTICE = "overdue_notice"


class PrintJobState(StrEnum):
    """Where one print job stands (`models.PrintJob`). Constrained by `ck_print_jobs_state`.

    A claim whose lease has run out reads as due again before anything stores
    it (`printing.claim`), so a printer that went offline mid job holds nothing.
    """

    #: Held for its role's batch (`printing.due`): no holder claims it until
    #: the minute ticker releases it, though a member may print it by hand.
    WAITING = "waiting"
    #: Waiting for a holder to claim it, or for a member to print it by hand.
    DUE = "due"
    #: Claimed by one printer until `lease_until`.
    CLAIMED = "claimed"
    #: Printed, by a holder's acknowledgement or a member's *Mark as printed*;
    #: deleted `printing.KEPT_AFTER_SENT` later.
    SENT = "sent"


class Conformance(StrEnum):
    """How far the site meets the accessibility standard, as an accessibility
    statement must say (EU directive 2016/2102, BITV 2.0 in Germany): the three
    statuses the model statement offers. Unset until an admin chooses one,
    since only an audit can say which."""

    FULL = "full"
    PARTIAL = "partial"
    NONE = "none"


class StatisticsPeriod(StrEnum):
    """The span the library statistics page reads, chosen on its period bar.

    Calendar spans in the library's time zone, ISO 8601 weeks from Monday
    (owner, 2026-11-30): the yearly return a German library files is the
    calendar year. `custom` takes its own first and last day.
    """

    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"
    CUSTOM = "custom"


class StatisticsComparison(StrEnum):
    """What a period figure is set beside: the span before it, the same span a year earlier, or nothing."""

    PREVIOUS = "previous"
    LAST_YEAR = "last_year"
    NONE = "none"


class LoanDoor(StrEnum):
    """Where a loan was issued, renewed or taken back: the door a library
    statistic splits them by (CIR8, design section 12).

    A station is a door of its own whichever route it called
    (`routers.loans._door`), and the station itself is a second key
    (`tallies.Dims.station_id`), so DEV3 reads each device.
    """

    #: The desk's checkout, by a member or an admin at their own session.
    DESK = "desk"
    #: A station: a shared device enrolled for a member.
    STATION = "station"
    #: An admin's approval of a request filed from an approval shelf.
    APPROVAL = "approval"
    #: The lend on a copy's own page, and the return on a loan's.
    BOOK_PAGE = "book_page"
    #: A patron renewing their own loan, signed in at home or at a Lectern.
    SELF_SERVICE = "self_service"
    #: A stocktake that sighted a copy claimed returned, which returns its loan.
    STOCKTAKE = "stocktake"
    #: The hourly run that renews a loan by itself before it falls due (ticket 854).
    AUTOMATIC = "automatic"


class BorrowerKind(StrEnum):
    """Who a loan was made to, by kind: one of the three a loan names (`ck_loans_one_borrower`)."""

    PATRON = "patron"
    MEMBER = "member"
    #: A typed name: somebody with neither a card nor an account.
    NAMED = "named"


class StatisticsMetric(StrEnum):
    """A library figure the statistics page shows. `analytics.METRICS` defines each one."""

    #: Owned copies the library holds.
    COPIES_HELD = "copies_held"
    #: Distinct titles among them.
    TITLES_HELD = "titles_held"
    #: Loans issued in the period.
    ISSUES = "issues"
    #: Open loans past their due date, now.
    OVERDUE_NOW = "overdue_now"
    #: Patrons whose card has not lapsed.
    VALID_CARDS = "valid_cards"
    #: Patrons who borrowed in the period (ISO 2789 active users).
    ACTIVE_BORROWERS = "active_borrowers"
    #: Patrons registered in the period.
    NEW_REGISTRATIONS = "new_registrations"
    #: Cards whose last valid day fell in the period, beside the cards renewed.
    CARDS_LAPSED = "cards_lapsed"
    #: Patrons erased in the period.
    ERASURES = "erasures"
    #: Valid cards by patron category, now.
    CARDS_BY_CATEGORY = "cards_by_category"
    #: Valid cards by postcode area, now.
    CATCHMENT = "catchment"
    #: Valid cards whose patron opened an account of their own, now.
    SELF_SERVICE = "self_service"
    #: Valid cards whose patron gave an email address, now.
    REACHABLE = "reachable"
    #: Valid cards exempt from fees, now.
    FEE_EXEMPT = "fee_exempt"
    #: Approval requests filed in the period, with how they were decided.
    APPROVAL_REQUESTS = "approval_requests"
    #: Copies put aside in the period, by the door that filed them.
    PICKUPS_FILED = "pickups_filed"
    #: Pickups closed in the period, by how: collected, cancelled, lapsed, not found.
    PICKUP_OUTCOMES = "pickup_outcomes"
    #: The mean minutes from filing to the counter, and on the counter until collected.
    PICKUP_TIMES = "pickup_times"
    #: Copies that reached the counter, were not collected and wait to go back, now.
    PUT_BACK = "put_back"
    #: Holds placed in the period, with how many filled, were cancelled and expired.
    HOLDS = "holds"
    #: Holds waiting now, over the titles they wait for.
    HOLD_QUEUES = "hold_queues"
    #: Requests refused at a patron's limit of open requests, by door.
    REQUEST_LIMIT_HITS = "request_limit_hits"
    #: Holds waiting now per copy that could fill them, in hundredths.
    DEMAND_PRESSURE = "demand_pressure"
    #: Titles whose waiting holds per lendable copy reach `analytics.BUY_RATIO`, now.
    BUY_SIGNALS = "buy_signals"
    #: Owned copies still missing a step of processing.
    PROCESSING_BACKLOG = "processing_backlog"
    #: Titles lacking a field a catalogue record should carry.
    MISSING_FIELDS = "missing_fields"
    #: Titles by where their record came from.
    RECORD_ORIGIN = "record_origin"
    #: Titles whose record was changed here after it came in.
    EDITED_HERE = "edited_here"
    #: Harvested headings nobody has confirmed yet, and authors no identifier names.
    AUTHORITY_WORK = "authority_work"
    #: Groups of titles that look like one work under two records.
    DUPLICATES = "duplicates"
    #: Physical copies without an accession number.
    COPY_IDENTITY = "copy_identity"
    #: Titles classified, by scheme.
    CLASSIFICATION_COVERAGE = "classification_coverage"
    #: Distinct shelf locations, and the ones that look like each other.
    LOCATION_HYGIENE = "location_hygiene"
    #: Titles added in the period, by the catalogue their record came from.
    CATALOGUE_RECORDS = "catalogue_records"
    #: Stocktakes closed in the period.
    STOCKTAKES = "stocktakes"
    #: Copies missing at the stocktakes closed in the period, of those expected.
    MISSING_AT_STOCKTAKE = "missing_at_stocktake"
    #: Copies a stocktake found where they were not expected.
    MISPLACED = "misplaced"
    #: Sightings a walker ticked by searching rather than by scanning a code.
    FOUND_BY_SEARCH = "found_by_search"
    #: Codes read at a stocktake that named no copy.
    UNKNOWN_CODES = "unknown_codes"
    #: Shelf locations with no stocktake closed lately.
    NOT_CHECKED_LATELY = "not_checked_lately"
    #: Joined devices whose pass is live now.
    DEVICES = "devices"
    #: Labels printed in the period, and copies still without one.
    LABELS = "labels"
    #: What the database and the covers take on disk.
    STORAGE = "storage"
    #: Returned loans the retention in force would delete now.
    RETENTION = "retention"
    #: Titles held, by copies of each.
    COPIES_PER_TITLE = "copies_per_title"
    #: Copies held, by format.
    STOCK_BY_FORMAT = "stock_by_format"
    #: Copies held, by years since publication and since they came.
    STOCK_AGE = "stock_age"
    #: Copies held, by condition.
    CONDITION = "condition"
    #: Copies held that are not freely lent, by why.
    NOT_FOR_LOAN = "not_for_loan"
    #: The library's copies, by ownership.
    OWNERSHIP_STATES = "ownership_states"
    #: Loans issued over copies held, in hundredths.
    TURNOVER = "turnover"
    #: Copies held, by loans each in the period.
    LOANS_PER_COPY = "loans_per_copy"
    #: Copies held a year or more that were never lent.
    NEVER_LENT = "never_lent"
    #: Copies held not lent in two years, and at one and three.
    DEAD_STOCK = "dead_stock"
    #: Copies held out on loan now.
    ON_LOAN = "on_loan"
    #: Renewals granted in the period.
    RENEWALS = "renewals"
    #: Issues and renewals together.
    LOANS_WITH_RENEWALS = "loans_with_renewals"
    #: Loans returned in the period.
    RETURNS = "returns"
    #: Loans returned after their due date.
    LATE_RETURNS = "late_returns"
    #: The mean days a returned loan was out.
    LOAN_TIME = "loan_time"
    #: Renewals refused, by reason.
    RENEWALS_REFUSED = "renewals_refused"
    #: Loans issued in the period, by the door they were issued at.
    LOANS_BY_DOOR = "loans_by_door"
    #: Loans, returns and renewals in the period, by door: the desk's load,
    #: never by member (owner, Q217 A).
    LOAD_BY_DOOR = "load_by_door"
    #: Loans, returns and renewals in the period, by the station they were made at.
    STATION_TRANSACTIONS = "station_transactions"
    #: Reading room loans issued in the period: loans of a copy lent for the day.
    READING_ROOM_LOANS = "reading_room_loans"
    #: Uses recorded at the desk in the period: a copy read in the building and never lent.
    USES_HERE = "uses_here"
    #: Issues, renewals and recorded uses together: every use of the stock.
    USE_WITH_IN_HOUSE = "use_with_in_house"
    #: Fees charged in the period, by kind.
    FEES_CHARGED = "fees_charged"
    #: Fees settled in the period, by how: paid by method, a void made in it
    #: as a negative line, waived and written off.
    FEES_SETTLED = "fees_settled"
    #: What patrons owed at the end of the period, by days since each fee was charged.
    FEES_OUTSTANDING = "fees_outstanding"
    #: What open loans would owe if they came back now.
    FEES_ACCRUING = "fees_accruing"
    #: Collected against charged this period: payments in the period, net of its voids, as a whole
    #: percent of the fees charged in it, whatever month each payment settles.
    FEE_COLLECTION_RATE = "fee_collection_rate"
    #: The hours the library was scheduled to open in the period, in minutes,
    #: beside its open and closed days.
    SCHEDULED_HOURS = "scheduled_hours"
    #: Visits counted at the door in the period, by a counter or by hand.
    VISITS = "visits"
    #: Issues and renewals over the hours scheduled open, in hundredths.
    LOANS_PER_OPEN_HOUR = "loans_per_open_hour"
    #: Copies lost in the period, by how: a loan declared lost by hand or by
    #: the ticker, or a copy marked lost with no loan.
    LOST = "lost"
    #: Claims returned made in the period, beside how many ended in it: the copy
    #: back, declared lost, or the claim withdrawn.
    CLAIMS = "claims"
    #: Lost copies found again in the period.
    FOUND_AGAIN = "found_again"
    #: Replacement charges paid in the period, net of its voids and refunds,
    #: beside the replacements charged in it and those cancelled by a find.
    REPLACEMENT_RECOVERED = "replacement_recovered"
    #: Browsers that opened the public catalogue in the period.
    VIRTUAL_VISITS = "virtual_visits"
    #: Searches typed on the public catalogue or at a Lectern, beside the records opened.
    CATALOGUE_SEARCHES = "catalogue_searches"
    #: Searches that found nothing, beside the terms kept that keep finding nothing.
    EMPTY_SEARCHES = "empty_searches"
    #: Whether a title is in, asked on the public catalogue.
    AVAILABILITY_ASKS = "availability_asks"
    #: Requests at the SRU and OAI doors, beside how many were refused.
    PROTOCOL_USE = "protocol_use"
    #: Catalogues asked for an ISBN, by source, with what each found and where it failed.
    LOOKUPS = "lookups"
    #: File loans started in the period, beside those given back early and those that ran out.
    FILE_LOANS = "file_loans"
    #: Borrows of a file refused because every place its licence grants was taken.
    FILE_TURNAWAYS = "file_turnaways"
    #: Files whose every place was taken on at least one day of the period,
    #: beside the files with a limit and the days each was full.
    FILE_SATURATION = "file_saturation"
    #: Downloads of lent files in the period, beside the loans started and the
    #: links that closed unused.
    FILE_DELIVERY = "file_delivery"
    #: File loans started in the period, by the rights basis each was lent on.
    FILE_LOANS_BY_BASIS = "file_loans_by_basis"
    #: Requests reader apps made of the OPDS feed in the period, by document.
    READER_APP_USE = "reader_app_use"
    #: Readium LCP licences issued in the period, beside those closed and how.
    LCP_LICENCES = "lcp_licences"
    #: Lendable files held now, by rights basis: DBS 34.
    FILES_HELD = "files_held"
    #: The share of the months read each joined device was online, by its label.
    DEVICE_UPTIME = "device_uptime"
    #: Patron sign ins, catalogue searches and requests made at a Lectern.
    LECTERN_USE = "lectern_use"
    #: Print jobs sent, by role, beside those sent by hand, the lapsed leases
    #: and the mean wait in minutes.
    PRINT_VOLUME = "print_volume"
    #: Minutes each printer's station was away while the library was open.
    PRINTER_OFFLINE = "printer_offline"
    #: Lecterns joined in the period, beside those revoked and the passes that ended.
    VISITOR_DEVICES = "visitor_devices"


class StatisticsTab(StrEnum):
    """A tab of the library statistics page, which a figure's tile opens (design section 10)."""

    COLLECTION = "collection"
    CIRCULATION = "circulation"
    PATRONS = "patrons"
    REQUESTS = "requests"
    MONEY = "money"
    CATALOGUE = "catalogue"
    STOCKTAKE = "stocktake"
    DIGITAL = "digital"
    DEVICES = "devices"
    HOURS = "hours"
    SYSTEM = "system"


class VisitSource(StrEnum):
    """How a day's visits reached the statistics (owner, Q221 B)."""

    #: Typed in by an admin.
    HAND = "hand"
    #: Imported from a door counter's file.
    COUNTER = "counter"


class DbsCategory(StrEnum):
    """The German yearly return's print stock category an admin maps a
    collection to (owner, Q220 A). A copy's format decides the non print kinds,
    so only print is mapped; `yearly_return` holds the rules."""

    NON_FICTION = "non_fiction"
    FICTION = "fiction"
    CHILDREN = "children"
    MAGAZINES = "magazines"


class ReturnSheet(StrEnum):
    """Which yearly return a position belongs to (owner, Q219 B)."""

    #: The German library statistics (Deutsche Bibliotheksstatistik).
    DBS = "dbs"
    #: The ISO 2789 core sheet, for any other country's return.
    ISO = "iso"


class ReturnMark(StrEnum):
    """Where a yearly return's value came from (design section 5)."""

    COMPUTED = "computed"
    #: Typed in by an admin, over a computed value where there is one.
    ENTERED = "entered"
    NOT_AVAILABLE = "not_available"


class ReturnUnit(StrEnum):
    """What a yearly return's value counts."""

    COUNT = "count"
    HOURS = "hours"
    #: Whole units of the library's currency.
    MONEY = "money"
    SQUARE_METRES = "square_metres"
    #: Full time equivalents, in hundredths: 250 is 2.5 posts.
    FTE = "fte"
    #: 1 for yes, 0 for no.
    YES_NO = "yes_no"


class ReturnWhy(StrEnum):
    """Why a yearly return's position has no computed value."""

    #: No system here knows it: staff, money, population, events.
    BY_HAND = "by_hand"
    #: The month end snapshot for December was not taken.
    NO_YEAR_END = "no_year_end"
    #: Endpaper does not count it yet: digital lending, in house use.
    NOT_COUNTED = "not_counted"


class Till(StrEnum):
    """Where a receipt was taken, as the cash up totals it: at the desk in a
    session, or on a joined station (`Receipt.at_station`)."""

    DESK = "desk"
    STATION = "station"


class Ticker(StrEnum):
    """A chore on the hourly ticker whose last run is recorded (design SYS3).

    A purge `main.lifespan` hands the ticker is recorded under its module's
    name, so each one's module is a member here.
    """

    #: The overdue digest.
    OVERDUE = "overdue"
    #: The ready notice to patrons (`notifications.run_ready_notices`).
    PICKUP_READY = "pickup_ready"
    #: The lapsing notice to patrons (`notifications.run_lapsing_notices`).
    PICKUP_LAPSING = "pickup_lapsing"
    #: The due soon notice to patrons (`notifications.run_due_soon_notices`).
    DUE_SOON = "due_soon"
    #: The expiry notice to patrons (`notifications.run_expiry_notices`).
    EXPIRY = "expiry"
    #: The automatic renewal (`notifications.run_auto_renewals`, ticket 854).
    AUTO_RENEWAL = "auto_renewal"
    #: The loan history prune.
    PRUNE = "prune"
    #: `patron_access.purge`.
    PATRON_ACCESS = "patron_access"
    #: `snapshots.catch_up`, the month end snapshots.
    SNAPSHOTS = "snapshots"
    #: `circulation.declare_overdue_lost`, the automatic declare (ticket 844).
    LOST = "lost"
    #: `ageing.move_aged`, a copy leaving a New shelf by itself (ticket 869).
    AGEING = "ageing"
    #: `lcp_licences.poll`, the LCP licence status poll (ticket 842, experimental).
    LCP_LICENCES = "lcp_licences"
    #: `reports.run`, the scheduled report mail (ticket 908).
    REPORTS = "reports"
    #: `tallies.forget_search_terms`, the search term prune (owner, Q304 A).
    TALLIES = "tallies"
    #: `printing.purge`, the print jobs a week past sending (ticket 825, Q129).
    PRINTING = "printing"
    #: `lifecycle.run`, a lapsed patron locked, anonymised, deleted (ticket 875).
    LIFECYCLE = "lifecycle"
    #: `scheduled_backups.tick`, the daily archive into `BACKUP_DIR` (ticket 888).
    SCHEDULED_BACKUPS = "scheduled_backups"


class ReportKind(StrEnum):
    """One scheduled report an admin may opt in to (ticket 908, owner Q222 and Q294)."""

    #: The 1st, for the month closed.
    MONTHLY = "monthly"
    #: Monday, for the week closed.
    WEEKLY = "weekly"
    #: 2 January, for the year closed.
    YEARLY = "yearly"
