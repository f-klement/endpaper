"""Patrons: finding one, issuing and replacing their card, and erasing one so
that no loan keeps their name.

`models.Patron` says what the record is and the three rules that bind on it.
This module is where they are kept: the search an admin runs and the
narrower one a member runs at the desk, the erasure, and who learns which
patron holds a lent book. Who may search or erase is `routers/patrons.py`,
which takes `require_admin` on every route but the member's search;
`named_on_loans` is the one function here that reads a caller, because the
loan routes it serves are open to every member.

**One erasure, whatever asked for it** (owner, 2026-09-05). Deleting one
patron and any future bulk erasure, such as lapsed registrations, both call
`erase`, so there is one implementation to test rather than two that drift.

**Deleting a patron's account and codes is here too** (`forget_accounts`),
though `patron_access` writes them, so that the erasure needs nothing from the
identity layer and the desk's close and the erasure delete the same rows.
"""

import logging
import secrets
from collections import Counter
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Final, Literal, Self, cast

from sqlalchemy import (
    CursorResult,
    DateTime,
    String,
    Table,
    and_,
    bindparam,
    delete,
    func,
    insert,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

import accession
import fees
import logs
import patron_data
import staff_log
import tallies
from database import SessionLocal
from enums import PatronMessageKind
from models import (
    Fee,
    Loan,
    LoanRequest,
    Patron,
    PatronAccount,
    PatronCode,
    PatronField,
    PatronFieldValue,
    PatronListEntry,
    PatronMessage,
    PatronSession,
    Receipt,
    Refund,
    User,
    WithdrawnCardNumber,
    fold_category_name,
    fold_patron_name,
)

#: The most rows one search returns. A search is how staff find the patron in
#: front of them, so a long list is a term that was too short; a cap also means
#: no single request can page the whole register out.
SEARCH_LIMIT_MAX: Final = 50

#: How many numbers `issue_card_number` draws before it gives up. A billion
#: serials against a register of thousands makes a second draw rare and a
#: thirty second unheard of; the bound turns a broken draw into a 500 rather
#: than a request that never ends.
CARD_DRAWS_MAX: Final = 32

#: The LIKE escape character. SQLite has no default, so every pattern names it,
#: or a search for `50%` matches every card containing `50` (`shelf.py`,
#: `_searching`, states the same rule at its own site).
_LIKE_ESCAPE: Final = "\\"

logger = logging.getLogger(__name__)


def search(db: Session, term: str, limit: int) -> list[Patron]:
    """The patrons whose name, email or card number contains `term`, by surname.

    The name as `_names_contain` matches it; the email and the card case
    insensitive on each engine's own rule. `term` is matched as the characters
    it is: `%` and `_` are escaped rather than read as wildcards.
    """
    like = f"%{_escaped(term)}%"
    query = (
        select(Patron)
        .where(
            or_(
                _names_contain(term),
                Patron.email.ilike(like, escape=_LIKE_ESCAPE),
                Patron.card_number.ilike(like, escape=_LIKE_ESCAPE),
            )
        )
        .order_by(*_BY_SURNAME)
        .limit(min(limit, SEARCH_LIMIT_MAX))
    )
    return list(db.scalars(query))


#: The most rows a member's search returns (Q138), with no next page: paging
#: under a one letter term would list the whole register to anybody at the desk.
MEMBER_SEARCH_LIMIT: Final = 25
#: How many trailing characters of a card a member reads, and may search by.
CARD_TAIL: Final = 4


def find_for_member(db: Session, term: str) -> tuple[list[Patron], bool]:
    """The patrons a member at the desk finds by `term`, by surname, and whether more matched.

    **Narrower than `search`, on purpose** (Q138): the names by contains, and
    the card only whole, the full number or exactly its last four. Never the
    email, which a member is never shown, so matching it would tell them who
    uses an address; never a card prefix, from which a member could rebuild
    numbers they are only ever shown the tail of. `%` and `_` are literal, as
    in `search`.

    At most `MEMBER_SEARCH_LIMIT` rows; one more is read only to say that a
    narrower term is needed, and is never returned.
    """
    card = term.upper()
    matches = [_names_contain(term), Patron.card_number == card]
    # The typed term's length, not the upper cased one's: `ß` upper cases to
    # `SS`, so three typed letters would otherwise search as a card's tail.
    if len(term) == CARD_TAIL:
        matches.append(Patron.card_number.like(f"%{_escaped(card)}", escape=_LIKE_ESCAPE))
    query = select(Patron).where(or_(*matches)).order_by(*_BY_SURNAME).limit(MEMBER_SEARCH_LIMIT + 1)
    rows = list(db.scalars(query))
    return rows[:MEMBER_SEARCH_LIMIT], len(rows) > MEMBER_SEARCH_LIMIT


#: A patron with no given names reads as an empty string rather than null, so
#: the concatenations below are not null and the order is one on both engines,
#: which otherwise put a null first (SQLite) or last (Postgres).
_GIVEN: Final = func.coalesce(Patron.given_names_folded, "")
#: The register's order: surname, then given names, folded, then the id.
_BY_SURNAME: Final = (Patron.surname_folded, _GIVEN, Patron.id)


def names_searchable(term: str) -> bool:
    """Whether `term` leaves anything of a name to match once folded.

    False for a term the fold empties, such as a combining mark alone, or
    leaves blank, such as the spacing acute (U+00B4), which decomposes to a
    space and a mark; and for a comma alone. Each would otherwise reach
    `_names_contain` as a pattern every patron matches, so the search schemas
    refuse it as they refuse a blank term.
    """
    return any(_name_parts(term))


def _name_parts(term: str) -> tuple[str] | tuple[str, str]:
    """`term` folded; split at its first comma into surname and given names.

    **A comma means surname first**, the way a row of the register reads a
    name (`Müller, Anna`), so each part is matched against its own column.
    """
    folded = fold_patron_name(term)
    if "," not in folded:
        return (folded.strip(),)
    surname, _, given = folded.partition(",")
    return surname.strip(), given.strip()


def _names_contain(term: str) -> ColumnElement[bool]:
    """Whether the names contain `term`, folded, in the order it gives them.

    Both the term and the stored columns go through `fold_patron_name`, so
    "muller" finds "Müller" on SQLite, whose `ilike` folds ASCII alone. A term
    without a comma is read against the names as one line both ways round, so
    "anna mul" and "muller a" both find Anna Müller, and either name alone
    finds her too. A term with one (`Müller, Anna`, `muller,an`) is surname
    first: each part is contained in its own name.

    **Folded before escaped**: NFKD turns the full width percent sign and low
    line (U+FF05, U+FF3F) into LIKE's wildcards, which the escape then makes
    literal.
    """
    parts = _name_parts(term)
    if len(parts) == 2:
        surname, given = parts
        return and_(
            Patron.surname_folded.like(f"%{_escaped(surname)}%", escape=_LIKE_ESCAPE),
            _GIVEN.like(f"%{_escaped(given)}%", escape=_LIKE_ESCAPE),
        )
    like = f"%{_escaped(parts[0])}%"
    space = literal(" ")
    return or_(
        (_GIVEN + space + Patron.surname_folded).like(like, escape=_LIKE_ESCAPE),
        (Patron.surname_folded + space + _GIVEN).like(like, escape=_LIKE_ESCAPE),
    )


def _escaped(term: str) -> str:
    """`term` with LIKE's two wildcards and its escape character escaped."""
    for special in (_LIKE_ESCAPE, "%", "_"):
        term = term.replace(special, _LIKE_ESCAPE + special)
    return term


#: How many possible duplicates a registration is warned of: enough to tell
#: the one in front of the desk from a namesake, never a page of the register.
DUPLICATES_SHOWN: Final = 5


def possible_duplicates(
    db: Session, surname: str, given_names: str | None, email: str | None
) -> list[Patron]:
    """The patrons a new registration may repeat (ticket 880), by surname, at most `DUPLICATES_SHOWN`.

    The same surname and given names, folded as the search folds them, so
    "Muller" warns of "Müller"; or, where `email` is given, the same address
    in any case. **The member's door passes no address**, for
    `find_for_member`'s reason: a match would tell them who uses one.
    """
    folded_surname, given = _name_key(surname, given_names)
    given_column = _GIVEN
    same_name = and_(Patron.surname_folded == folded_surname, given_column == given)
    matches: list[ColumnElement[bool]] = [same_name]
    if email is not None:
        matches.append(Patron.id.in_(_same_address(db, email)))
    query = select(Patron).where(or_(*matches)).order_by(*_BY_SURNAME).limit(DUPLICATES_SHOWN)
    return list(db.scalars(query))


def _name_key(surname: str, given_names: str | None) -> tuple[str, str]:
    """A name as the duplicate rule compares it: surname and given names folded,
    no given names as an empty string, so `_GIVEN` matches it."""
    return fold_patron_name(surname), "" if given_names is None else fold_patron_name(given_names)


def _address_key(email: str) -> str:
    """An address as the duplicate rule compares it.

    Folded here and not in SQL, as `patron_access.request_reset` does: SQLite's
    `lower()` folds ASCII only, so `Ärzte@` would never warn of `ärzte@`.
    """
    return email.strip().lower()


def _same_address(db: Session, email: str) -> list[int]:
    """The ids of the patrons whose address is `email` by `_address_key`.
    Only the id and the address of each patron with one are read."""
    wanted = _address_key(email)
    rows = db.execute(select(Patron.id, Patron.email).where(Patron.email.is_not(None)))
    return [patron_id for patron_id, address in rows if _address_key(address or "") == wanted]


@dataclass
class DuplicateWatch:
    """`possible_duplicates`' rule over many registrations in one transaction,
    an import's: the register's names and addresses are read once, and each
    registration checked is remembered, so a later one repeating it is warned
    of too. Per registration, `_same_address` would read every address again.

    Its keys are `_name_key` and `_address_key`, the single rule's own, so a
    change to what counts as a duplicate binds both doors."""

    names: set[tuple[str, str]]
    addresses: set[str]

    @classmethod
    def read(cls, db: Session) -> Self:
        """The watch over the register as it stands."""
        rows = db.execute(select(Patron.surname_folded, Patron.given_names_folded, Patron.email)).all()
        return cls(
            names={(surname, given or "") for surname, given, _ in rows},
            addresses={_address_key(address) for _, _, address in rows if address},
        )

    def repeats(self, surname: str, given_names: str | None, email: str | None) -> bool:
        """Whether `possible_duplicates` would warn of this registration,
        earlier ones checked here included; then remember it."""
        name = _name_key(surname, given_names)
        address = _address_key(email) if email else None
        found = name in self.names or address in self.addresses
        self.names.add(name)
        if address:
            self.addresses.add(address)
        return found


class UnknownField(Exception):
    """A value was sent for a patron field that does not exist."""


def field_values(db: Session, patron_ids: Collection[int]) -> dict[int, list[tuple[PatronField, str]]]:
    """Each patron's values of the fields an admin defined, by field name, in one statement."""
    found: dict[int, list[tuple[PatronField, str]]] = {patron_id: [] for patron_id in patron_ids}
    rows = db.execute(
        select(PatronFieldValue.patron_id, PatronField, PatronFieldValue.value)
        .join(PatronField, PatronField.id == PatronFieldValue.field_id)
        .where(PatronFieldValue.patron_id.in_(found))
        .order_by(PatronField.name_folded, PatronField.id)
    )
    for patron_id, field, value in rows:
        found[patron_id].append((field, value))
    return found


def set_field_values(db: Session, patron_id: int, values: dict[int, str | None]) -> None:
    """Write one patron's values of these fields; None clears one. Flushes nothing.

    `UnknownField` for an id no field carries, before anything is written, so
    a form opened before an admin deleted a field saves nothing rather than half.
    """
    if not values:
        return  # an edit sending no values, so no empty IN select
    known = set(db.scalars(select(PatronField.id).where(PatronField.id.in_(values))))
    if known != set(values):
        raise UnknownField
    held = {
        row.field_id: row
        for row in db.scalars(
            select(PatronFieldValue).where(
                PatronFieldValue.patron_id == patron_id, PatronFieldValue.field_id.in_(values)
            )
        )
    }
    for field_id, value in values.items():
        _set_one_value(db, patron_id, field_id, value, held.get(field_id))


def _set_one_value(
    db: Session, patron_id: int, field_id: int, value: str | None, row: PatronFieldValue | None
) -> None:
    """Insert, change or delete one value, as `value` and the row held ask."""
    if value is None:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(PatronFieldValue(patron_id=patron_id, field_id=field_id, value=value))
    else:
        row.value = value


def field_name_taken(db: Session, name: str, *, other_than: int | None = None) -> bool:
    """Whether another field already carries this name, case folded."""
    query = select(PatronField.id).where(PatronField.name_folded == fold_category_name(name))
    if other_than is not None:
        query = query.where(PatronField.id != other_than)
    return db.scalar(query.limit(1)) is not None


def delete_field(db: Session, field: PatronField) -> None:
    """Delete a field and every patron's value of it. Flushes and does not commit."""
    db.execute(
        delete(PatronFieldValue)
        .where(PatronFieldValue.field_id == field.id)
        .execution_options(synchronize_session=False)
    )
    db.delete(field)


def card_number_taken(db: Session, card_number: str, *, other_than: int | None = None) -> bool:
    """Whether another patron already carries this card number.

    For a 409 that names the field. The unique index is what holds the rule
    against two requests racing; this only answers before it has to.
    """
    query = select(Patron.id).where(Patron.card_number == card_number)
    if other_than is not None:
        query = query.where(Patron.id != other_than)
    return db.scalar(query.limit(1)) is not None


def card_holder(db: Session, card_number: str) -> int | None:
    """The id of the patron carrying exactly this card number, or None.

    An id and nothing else, for the desk, which lends to the card and shows
    nobody's name on a screen the queue can read.
    """
    return db.scalar(select(Patron.id).where(Patron.card_number == card_number).limit(1))


#: The `detail.code` on a desk 409 for a card given up when it was replaced,
#: whichever desk field read it: checkout's and the guarantor's.
CARD_WITHDRAWN: Final = "card_withdrawn"


def scanned_card_holder(db: Session, scanned: str) -> int | Literal["unknown", "withdrawn"]:
    """The id of the patron a card scanned or typed at the desk names, or why nobody.

    **Read as checkout reads a card**, so every desk field agrees: the wedge's
    noise dropped and upper cased as the number was stored
    (`schemas.patron.CardNumber`), so `a12` finds `A12`. A number given up when
    its card was replaced is `withdrawn`, told apart from `unknown` because the
    counter keeps a lost card rather than hands it back.
    """
    number = accession.without_wedge_noise(scanned).upper()
    holder = card_holder(db, number)
    if holder is not None:
        return holder
    return "withdrawn" if card_number_withdrawn(db, number) else "unknown"


def named_on_loans(db: Session, viewer: User, loans: Iterable[Loan | LoanRequest]) -> dict[int, Patron]:
    """The patrons these loans went to, by id, for an admin; nobody for anyone else.

    **The one place a loan's patron is looked up for a reader** (owner,
    2026-11-20): an admin sees who holds a book and whom to chase, and a member,
    who reads the same loan, is told only that a registered patron has it. The
    badge, the loans and overdue pages and a lend or return all ask here, so the
    rule has one site and one test.

    **No statement at all for a member**, so a patron's row is never read on a
    member's request, and none when no loan went to a patron. Otherwise one, for
    the whole page.
    """
    if not viewer.is_admin:
        return {}
    ids = {loan.loaned_to_patron_id for loan in loans if loan.loaned_to_patron_id is not None}
    if not ids:
        return {}
    return {patron.id: patron for patron in db.scalars(select(Patron).where(Patron.id.in_(ids)))}


def erase(db: Session, patron_ids: Collection[int], now: datetime) -> int:
    """Delete these patrons, taking each off every loan first. Returns the loans changed.

    **The loans stay, with their dates and their book**, and lose the borrower:
    `loaned_to_patron_id` is cleared and `borrower_anonymised_at` is stamped
    with `now`, naive UTC like every loan column. `ck_loans_one_borrower` admits
    a loan naming nobody only beside that stamp, so a loan cannot be left
    pointing at nobody by any other path, and the foreign key refuses deleting
    a patron a loan still names. An open loan is anonymised too: the book is
    still out, and the archive still needs to know it.

    **Their fees stay, and lose them**: what is left of each is written off
    (`fees.write_off`), then `patron_id` and `loan_id` are cleared
    and `anonymised_at` stamped, so the amounts and dates still add up in the
    library's accounts and no fee names the person or the book. Their receipts
    and refunds lose `patron_id` the same way. Never refused
    over money (owner, Q69).

    The patron's account and codes go with the row (`forget_accounts`), and
    so does every row of a personal or transient table naming them: which
    tables those are, and why each goes, is `patron_data.PATRON_TABLES`.

    Flushes and does not commit, so the caller decides the transaction and the
    statements land together or not at all.
    """
    ids = sorted(set(patron_ids))
    if not ids:
        return 0
    anonymised = _off_their_loans(db, ids, now)
    # Counted after `_off_their_loans` holds each patron, not before: a read and
    # an upsert ahead of the hold meet a payment already holding one, and SQLite
    # refuses the erasure with `database is locked` rather than waiting.
    _count_erased(db, ids, now)
    _off_everything_else(db, ids, now)
    # The years they borrowed in (Q215 B): the one statistic keyed by them.
    tallies.forget_borrowers(db, ids)
    # A child whose guarantor goes stands alone again, keeping every loan and
    # fee: the debt was always the child's, and their notices go back to them.
    db.execute(
        update(Patron)
        .where(Patron.guarantor_id.in_(ids))
        .values(guarantor_id=None)
        .execution_options(synchronize_session=False)
    )
    db.execute(delete(Patron).where(Patron.id.in_(ids)).execution_options(synchronize_session=False))
    db.expire_all()
    return anonymised


def anonymise(db: Session, patron_ids: Collection[int], now: datetime) -> None:
    """Leave these patrons' rows with no person in them, for the lifecycle (ticket 875, Q400).

    **Everything `erase` takes, but the row and its years**: the loans and the
    ledger lose them, every personal and transient table and the account go,
    and the row keeps only what the statistics read (its category, enrolment
    and the years they borrowed in) and the lifecycle's own stamps, until
    `erase` deletes it. Their names, contact and expiry are cleared, the card
    number is withdrawn for a fresh one nobody holds, so neither a search nor
    a scan finds the row, and any guarantor link either way is cut. Not
    counted as an erasure: the deletion is. Flushes and does not commit.
    """
    ids = sorted(set(patron_ids))
    if not ids:
        return
    _off_their_loans(db, ids, now)
    _off_everything_else(db, ids, now)
    db.execute(
        update(Patron)
        .where(or_(Patron.id.in_(ids), Patron.guarantor_id.in_(ids)))
        .values(guarantor_id=None)
        .execution_options(synchronize_session=False)
    )
    db.expire_all()
    for patron in db.scalars(select(Patron).where(Patron.id.in_(ids))):
        _scrub(db, patron, now)


def _scrub(db: Session, patron: Patron, now: datetime) -> None:
    """Clear the person out of one row and withdraw its card number. Flushes."""
    patron.surname = ""
    for column in _PERSONAL_COLUMNS:
        setattr(patron, column, None)
    patron.anonymised_at = now
    replace_card(db, patron, now)


#: The columns of `patrons` that `_scrub` clears, beside the surname, which
#: may not be null and is emptied. Every one names, reaches or places the person.
_PERSONAL_COLUMNS: Final = (
    "given_names",
    "preferred_name",
    "email",
    "phone",
    "street",
    "house_number",
    "postcode",
    "city",
    "expires_on",
    "expiry_notified_on",
)


def _off_their_loans(db: Session, ids: list[int], now: datetime) -> int:
    """Take these patrons off every loan and write off what they owe. Returns the loans changed."""
    # A DML statement's result is a cursor result; the session types it wider.
    anonymised = cast(
        CursorResult[Any],
        db.execute(
            update(Loan)
            .where(Loan.loaned_to_patron_id.in_(ids))
            .values(loaned_to_patron_id=None, borrower_anonymised_at=now)
            .execution_options(synchronize_session=False)
        ),
    )
    fees.write_off(db, ids, now)
    return anonymised.rowcount


def _off_everything_else(db: Session, ids: list[int], now: datetime) -> None:
    """Take these patrons off the ledger and delete every other row about them but the statistic."""
    db.execute(
        update(Fee)
        .where(Fee.patron_id.in_(ids))
        .values(patron_id=None, loan_id=None, anonymised_at=now)
        .execution_options(synchronize_session=False)
    )
    db.execute(
        update(Receipt)
        .where(Receipt.patron_id.in_(ids))
        .values(patron_id=None, anonymised_at=now, payer_name=None)
        .execution_options(synchronize_session=False)
    )
    db.execute(
        update(Refund)
        .where(Refund.patron_id.in_(ids))
        .values(patron_id=None, anonymised_at=now)
        .execution_options(synchronize_session=False)
    )
    # Every personal and transient table, in the order `PATRON_TABLES` declares,
    # which keeps the holds and the print queue ahead of the pickups they may name.
    for declared in patron_data.DELETED_ON_ERASURE:
        db.execute(
            delete(declared.table).where(declared.rows(ids)).execution_options(synchronize_session=False)
        )
    # Their account and every code they were handed, in this transaction, so
    # erasure stays one function and leaves no sign in behind the record.
    forget_accounts(db, ids)


#: Why `guarantor_refusal` refuses a pair, each the `detail` of a 409.
GuarantorRefusal = Literal["own_guarantor", "guarantor_has_a_guarantor", "child_guarantees_others"]


def guarantor_refusal(db: Session, child: Patron, guarantor: Patron) -> GuarantorRefusal | None:
    """Why `guarantor` cannot answer for `child`, or None where they can (ticket 885).

    **One level, so no chain and no cycle**: a guarantor answers for nobody
    else's guarantor and a child answers for nobody. Without it a child of a
    child would show a grandparent loans the owner's ruling never gave them,
    and a pair naming each other would send each one's notices to the other.
    """
    if child.id == guarantor.id:
        return "own_guarantor"
    if guarantor.guarantor_id is not None:
        return "guarantor_has_a_guarantor"
    if children_of(db, child.id):
        return "child_guarantees_others"
    return None


def children_of(db: Session, guarantor_id: int) -> list[Patron]:
    """The patrons this one answers for, by surname then id."""
    return list(
        db.scalars(
            select(Patron).where(Patron.guarantor_id == guarantor_id).order_by(Patron.surname, Patron.id)
        )
    )


def repoint_lists(db: Session, from_instance_ids: Collection[int], to_instance_id: int) -> None:
    """Move every private list entry on these titles to `to_instance_id`, one per patron.

    **The carry of a merge, and of a relink emptying a title**
    (`folding._repoint_listed`): two rows were one edition, or the title kept
    went away under its last copy, so a patron who kept either keeps the
    survivor. Where one patron
    then keeps it twice, the earliest kept stays and the rest go, deleted
    before the move so `uq_patron_list_entries_patron_instance` never sees
    both. Ids in, nothing out.
    """
    if not from_instance_ids:
        return
    rows = db.execute(
        select(PatronListEntry.id, PatronListEntry.patron_id)
        .where(PatronListEntry.instance_id.in_([to_instance_id, *from_instance_ids]))
        .order_by(PatronListEntry.added_at, PatronListEntry.id)
    )
    seen: set[int] = set()
    later: list[int] = []
    for entry_id, patron_id in rows:
        if patron_id in seen:
            later.append(entry_id)
        seen.add(patron_id)
    if later:
        db.execute(
            delete(PatronListEntry)
            .where(PatronListEntry.id.in_(later))
            .execution_options(synchronize_session=False)
        )
    db.execute(
        update(PatronListEntry)
        .where(PatronListEntry.instance_id.in_(frozenset(from_instance_ids)))
        .values(instance_id=to_instance_id)
        .execution_options(synchronize_session=False)
    )


def _random_serial() -> int:
    """A card serial from `secrets`, since a predictable one lets anybody guess a neighbour's card."""
    return secrets.randbelow(accession.CARD_SERIAL_MAX + 1)


def card_number_withdrawn(db: Session, card_number: str) -> bool:
    """Whether this number was given up when its card was replaced, and so is refused for good."""
    return db.get(WithdrawnCardNumber, card_number) is not None


#: Why a number may not go on a patron. `copy_shaped`: it reads as a copy's
#: number or an ISBN (owner Q62, 2026-11-27), so a scan by shape would act on
#: a copy or a book rather than name the patron.
CardRefusal = Literal["taken", "withdrawn", "copy_shaped"]


def card_number_refusal(
    db: Session, card_number: str, *, other_than: int | None = None
) -> CardRefusal | None:
    """Why `card_number` may not go on a patron, or None where it may.

    **The one rule for a number typed and a number minted alike**, so a refusal
    added here binds both. `other_than` is the patron being edited, who may
    keep the number they carry.
    """
    if accession.classify(card_number) in ("accession", "isbn"):
        return "copy_shaped"
    if card_number_taken(db, card_number, other_than=other_than):
        return "taken"
    if card_number_withdrawn(db, card_number):
        return "withdrawn"
    return None


def issue_card_number(db: Session, draw: Callable[[], int] = _random_serial) -> str:
    """A new card number in `accession.card_code`'s shape, carried by nobody and never withdrawn.

    **The one minter.** `draw` is the serial's source, a parameter so a test
    can seed it; the application never passes one. The unique index on
    `patrons.card_number` still holds against two requests drawing the same
    number at once.
    """
    for _ in range(CARD_DRAWS_MAX):
        number = accession.card_code(draw())
        if card_number_refusal(db, number) is None:
            return number
    raise RuntimeError(f"no free card number in {CARD_DRAWS_MAX} draws")


def _count_erased(db: Session, ids: list[int], now: datetime) -> None:
    """Count each erasure under the category the patron was in, read before the row goes."""
    for category_id, erased in db.execute(
        select(Patron.category_id, func.count()).where(Patron.id.in_(ids)).group_by(Patron.category_id)
    ):
        tallies.count(db, tallies.Measure.ERASED, now, tallies.of_category(category_id), by=erased)


def register(db: Session, fields: dict[str, Any], by_user_id: int, now: datetime) -> Patron:
    """Store a patron from these fields, as registered by `by_user_id`: a card
    number issued where `fields` carry none, enrolled, and logged
    (`staff_log.patron_created`). Flushes, does not commit.

    **Every door that registers a patron comes through here**, the desk's
    form and the import alike, so a step added to registration binds both.
    What each door refuses first stays at the door, and so does queueing an
    issued card (`printing.queue_card`): the form queues one, an import one
    job for the file.
    """
    if fields.get("card_number") is None:
        fields = {**fields, "card_number": issue_card_number(db)}
    patron = Patron(**fields)
    enrol(db, patron, now)
    staff_log.patron_created(db, patron.id, by_user_id, now)
    return patron


def enrol(db: Session, patron: Patron, now: datetime) -> None:
    """Add a newly registered patron to the session and count the registration. Flushes, does not commit."""
    db.add(patron)
    db.flush()
    tallies.count(db, tallies.Measure.ENROLLED, now, tallies.of_category(patron.category_id))


def count_renewal(db: Session, patron: Patron, before: date | None, now: datetime) -> None:
    """Count a registration renewed where an edit moved its expiry later than `before`, its old one.

    A first expiry set where there was none renews nothing, and neither does
    one brought forward or cleared. Does not commit.
    """
    count_renewals(db, [(patron, before)], now)


def count_renewals(db: Session, edits: Iterable[tuple[Patron, date | None]], now: datetime) -> None:
    """`count_renewal` over many edits, each a patron and its old expiry, counted once per category.

    One count per category, not per patron: each count writes a day and a
    month row, so a batch of 500 would otherwise be a thousand upserts in one
    transaction. Does not commit.
    """
    renewed = Counter(
        patron.category_id
        for patron, before in edits
        if before is not None and patron.expires_on is not None and patron.expires_on > before
    )
    for category_id, by in renewed.items():
        tallies.count(db, tallies.Measure.RENEWED_CARD, now, tallies.of_category(category_id), by=by)


def change_card(db: Session, patron: Patron, number: str, now: datetime) -> None:
    """Put `number` on `patron` and withdraw the one their card carried, for good.

    **Every change of a patron's number withdraws the old one** (owner Q61,
    2026-11-27), an edit as much as a replacement: a printed card left free
    could be typed onto somebody else and lend in their name. The same number
    changes nothing. `now` is naive UTC. Flushes and does not commit, so the
    withdrawal and the new number land together or not at all.
    """
    if number == patron.card_number:
        return
    db.add(WithdrawnCardNumber(number=patron.card_number, withdrawn_at=now))
    patron.card_number = number
    db.flush()


def replace_card(db: Session, patron: Patron, now: datetime) -> None:
    """Give `patron` a newly issued number through `change_card`, for a lost or stolen card.

    The patron's loans name their id, never the number, so they stay with them.
    """
    change_card(db, patron, issue_card_number(db), now)


def forget_accounts(db: Session, patron_ids: Collection[int]) -> int:
    """Delete these patrons' accounts, their sessions and their codes. Returns the rows deleted.

    `erase` and the desk's close both come here, so the two cannot differ about
    what an account leaves behind. **The sessions first**, which also ends every
    patron signed in at once: a token naming a deleted row is refused
    (`patron_access.live_session`). Flushes and does not commit.
    """
    ids = sorted(set(patron_ids))
    if not ids:
        return 0
    accounts = select(PatronAccount.id).where(PatronAccount.patron_id.in_(ids)).scalar_subquery()
    ended = cast(
        CursorResult[Any],
        db.execute(
            delete(PatronSession)
            .where(PatronSession.account_id.in_(accounts))
            .execution_options(synchronize_session=False)
        ),
    )
    deleted = ended.rowcount
    for model in (PatronCode, PatronAccount):
        result = cast(
            CursorResult[Any],
            db.execute(
                delete(model).where(model.patron_id.in_(ids)).execution_options(synchronize_session=False)
            ),
        )
        deleted += result.rowcount
    return deleted


# ── The message log (ticket 891, owner Q353) ──────────────────────────────────


def log_messages(db: Session, patron_ids: Collection[int], kind: PatronMessageKind, now: datetime) -> None:
    """Log one `kind` mail sent to each of `patron_ids`, at `now`, naive UTC. Does not commit.

    **Only for a send the mail server accepted**, or a printed notice an admin
    marked printed: the caller logs after it, never before. **Selected from
    `patrons`, never added as an object**: a patron erased while the mail went
    out then logs nothing, where a row naming
    them would fail the foreign key at the commit and lose whatever else that
    transaction carries. `models.PatronMessage` says why the kind and the
    moment are all it keeps.
    """
    if patron_ids:
        rows = [{"patron_id": patron_id, "kind": kind.value, "sent_at": now} for patron_id in patron_ids]
        db.execute(_LOG_MESSAGE, rows)


#: `log_messages`' statement, built once: a row for the patron only where the
#: patron still exists, its values bound at the call. On the table, not the
#: model: handed an ORM insert, `Session.execute` reads the values as a bulk
#: insert's rows rather than as the select's binds.
_LOG_MESSAGE: Final = insert(cast(Table, PatronMessage.__table__)).from_select(
    ["patron_id", "kind", "sent_at"],
    select(Patron.id, bindparam("kind", type_=String), bindparam("sent_at", type_=DateTime)).where(
        Patron.id == bindparam("patron_id")
    ),
)


def log_sent(patron_id: int, kind: PatronMessageKind) -> None:
    """Log one `kind` mail just sent to the patron, in its own session, after the response. Never raises.

    For the mails a background task sends (`routers.auth.post_mail`), whose
    request's session has closed. **A failure is logged by type and goes no
    further**: the mail has gone, and nobody is left to answer.
    """
    try:
        with SessionLocal() as db:
            log_messages(db, [patron_id], kind, datetime.now(UTC).replace(tzinfo=None))
            db.commit()
    except Exception as error:  # noqa: BLE001  after the response, so it reaches nobody
        logger.error(
            "Could not log a mail sent to a patron: %s",
            type(error).__name__,
            extra=logs.event("patron_message.unlogged", patron_id=patron_id, error=type(error).__name__),
        )
