"""What erasure and the export do with every table about a patron.

**One declaration per table, and the set is derived, not listed.** A table is
about a patron when it has a foreign key to `patrons` or to a table already
found, read off the metadata to a fixed point, so a fee's settlements and an
account's sessions are found as their parents are. `PATRON_TABLES` declares
each one once, and this module refuses to import when that set and the derived
one disagree or a table is declared twice. Delete the check and a table added
about a patron is erased by nobody: the foreign key refuses the patron's
delete only where a test put a row there first, and a key that cascades
deletes it silently, by a rule nobody wrote down.

**The class decides erasure and export together**:

| Class | Erasure | Export |
|---|---|---|
| `PERSONAL` | deleted, by the loop in `patrons.erase` | a field of `PatronExportOut` |
| `LEDGER` | anonymised, by `patrons.erase`'s own statements | a field |
| `ACCOUNT` | deleted with the account, `patrons.forget_accounts` | a field, never a secret |
| `STATISTIC` | forgotten by `tallies.forget_borrowers` | a field |
| `TRANSIENT` | deleted, by the loop in `patrons.erase` | a line of `LEFT_OUT`, carried here |

**Tables only.** Erasure, export and backup all work on whole rows, so no
column is classified here; a column's display and edit are the schemas' and
the screens' (owner, Q372). The export builders, each table's titling rule
and the ledger's anonymising statements stay where they are: this module says
which tables there are and what becomes of each, not how a row is written out.

A foundation rather than a domain module, though it is about patrons:
`schemas/patron_record.py` renders `LEFT_OUT` from it, and a contract may only
import downward.
"""

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any, Final

from sqlalchemy import ColumnElement, MetaData, Table, or_, select
from sqlalchemy.orm import QueryableAttribute

from database import Base
from models import (
    BorrowerYear,
    DeskHoldCode,
    Fee,
    FeeSettlement,
    Hold,
    Loan,
    LoanDueEdit,
    LoanRequest,
    PatronAccount,
    PatronBlock,
    PatronCode,
    PatronFieldValue,
    PatronListEntry,
    PatronMessage,
    PatronNote,
    PatronSession,
    Pickup,
    PrintJobItem,
    PurchaseSuggestion,
    Receipt,
    RecordReport,
    Refund,
    RefusedRequest,
)


class Kind(Enum):
    """What erasure and the export do with one table's rows: the table above."""

    PERSONAL = "personal"
    LEDGER = "ledger"
    ACCOUNT = "account"
    STATISTIC = "statistic"
    TRANSIENT = "transient"


#: Which rows of a table are these patrons', given their ids.
type Rows = Callable[[Collection[int]], ColumnElement[bool]]

#: The export field a `TRANSIENT` table answers to: a line of `LEFT_OUT`.
LEFT_OUT_FIELD: Final = "left_out"


@dataclass(frozen=True)
class PatronTable:
    """One table about a patron, what erasure and the export do with it, and how its rows are found.

    `table` is the `Table` object, read out of `Base.metadata` by name, so a
    mistyped name is an import error rather than a silent disagreement.
    `rows` selects the patrons' rows: after an erasure it selects none, which
    is what the erasure tests ask of every class. `export` is the field of
    `PatronExportOut` the rows are exported as, or, for a `TRANSIENT` table,
    its line of `LEFT_OUT`, rendered as written. **The kind alone says which**:
    `exported_as` and `left_out` are read off it, so no declaration can be
    transient and exported, or left out and personal.
    """

    table: Table
    kind: Kind
    rows: Rows
    export: str

    @property
    def exported_as(self) -> str:
        """The field of `PatronExportOut` that carries the rows, or names the table."""
        return LEFT_OUT_FIELD if self.kind is Kind.TRANSIENT else self.export

    @property
    def left_out(self) -> str | None:
        """A `TRANSIENT` table's line of `LEFT_OUT`; None for every other kind."""
        return self.export if self.kind is Kind.TRANSIENT else None


def _table(name: str) -> Table:
    """The `Table` of that name, the same object the derivation sees."""
    return Base.metadata.tables[name]


def _declared(kind: Kind, model: type[Base], rows: Rows, export: str) -> PatronTable:
    return PatronTable(_table(model.__tablename__), kind, rows, export)


def _on(column: QueryableAttribute[Any]) -> Rows:
    """The rows whose `column` names one of the patrons."""
    return lambda ids: column.in_(ids)


def _print_items_of(ids: Collection[int]) -> ColumnElement[bool]:
    """Their card waiting to print, and the slip of any pickup of theirs."""
    of_their_pickups = select(Pickup.id).where(Pickup.loaned_to_patron_id.in_(ids))
    return or_(PrintJobItem.patron_id.in_(ids), PrintJobItem.pickup_id.in_(of_their_pickups))


def _due_edits_of(ids: Collection[int]) -> ColumnElement[bool]:
    return LoanDueEdit.loan_id.in_(select(Loan.id).where(Loan.loaned_to_patron_id.in_(ids)))


def _settlements_of(ids: Collection[int]) -> ColumnElement[bool]:
    return or_(
        FeeSettlement.fee_id.in_(select(Fee.id).where(Fee.patron_id.in_(ids))),
        FeeSettlement.receipt_id.in_(select(Receipt.id).where(Receipt.patron_id.in_(ids))),
    )


def _sessions_of(ids: Collection[int]) -> ColumnElement[bool]:
    return PatronSession.account_id.in_(select(PatronAccount.id).where(PatronAccount.patron_id.in_(ids)))


#: Every table about a patron. **The order is erasure's**: `patrons.erase`
#: deletes the `PERSONAL` and `TRANSIENT` tables in the order they appear here,
#: after its anonymising statements and before the account, the statistic and
#: the patron's own row.
#:
#: **Completeness is checked below, correctness is not.** A declaration in the
#: wrong class passes the check; the erasure tests in `tests/test_patron_data.py`
#: seed a row in every table of each class and ask that none is left.
PATRON_TABLES: Final[tuple[PatronTable, ...]] = (
    # The loans stay, with their dates and their book, and lose the borrower:
    # the archive needs them, and `ck_loans_one_borrower` admits a loan naming
    # nobody only beside `borrower_anonymised_at`.
    _declared(Kind.LEDGER, Loan, _on(Loan.loaned_to_patron_id), "loans"),
    # A due date staff typed names no patron, and stays with its loan, by
    # which it is theirs until the loan loses them (ticket 857).
    _declared(Kind.LEDGER, LoanDueEdit, _due_edits_of, "loans"),
    # Fees, receipts and refunds keep their amounts so the accounts still add up,
    # and lose the patron. Never refused over money (owner, Q69).
    _declared(Kind.LEDGER, Fee, _on(Fee.patron_id), "fees"),
    # Settlements name no patron; they are anonymised by their fee and receipt.
    _declared(Kind.LEDGER, FeeSettlement, _settlements_of, "fees"),
    _declared(Kind.LEDGER, Receipt, _on(Receipt.patron_id), "receipts"),
    _declared(Kind.LEDGER, Refund, _on(Refund.patron_id), "refunds"),
    # A hold naming them goes, waiting or closed: a place in a queue for
    # nobody, and a closed one a reading interest with a name on it. Before
    # the pickups, one of which a filled hold may name.
    _declared(Kind.PERSONAL, Hold, _on(Hold.patron_id), "holds"),
    # A refused typed card request is the same reading interest, never filed.
    _declared(Kind.PERSONAL, RefusedRequest, _on(RefusedRequest.patron_id), "refused_requests"),
    # A queued slip of one of their pickups, or their card waiting to print.
    # Before the pickups, though that key cascades, so erasure deletes what it
    # declares rather than leaning on a rule in the schema.
    _declared(
        Kind.TRANSIENT,
        PrintJobItem,
        _print_items_of,
        "The print queue: `print_job_items` holds only the id of a pickup, a copy or a patron's card "
        "waiting to print, for at most a week after it was sent, and an erasure deletes it with the patron.",
    ),
    # A pickup naming them is deleted, live or closed: a live one holds a copy
    # for nobody, and a closed one is a reading interest with a name on it.
    # The copy reads as in at once.
    _declared(Kind.PERSONAL, Pickup, _on(Pickup.loaned_to_patron_id), "pickups"),
    # A request naming them asks to lend to nobody, and unlike a loan it
    # records nothing the archive needs, so it goes rather than anonymised.
    _declared(Kind.PERSONAL, LoanRequest, _on(LoanRequest.loaned_to_patron_id), "requests"),
    # Staff notes are about the person and nothing else.
    _declared(Kind.PERSONAL, PatronNote, _on(PatronNote.patron_id), "notes"),
    # A block, its reason among it, is staff's judgement of the person (ticket 851).
    _declared(Kind.PERSONAL, PatronBlock, _on(PatronBlock.patron_id), "blocks"),
    # A desk hold code holding them would hold nobody, and its row names them.
    _declared(
        Kind.TRANSIENT,
        DeskHoldCode,
        _on(DeskHoldCode.patron_id),
        "Desk hold codes: `desk_hold_codes` holds only digests of the code a record showed and of the "
        "hold it gave one device, each ending ten minutes after it was made.",
    ),
    # The notices mailed to them say which loans ran late.
    _declared(Kind.PERSONAL, PatronMessage, _on(PatronMessage.patron_id), "messages"),
    # Their private list is a reading interest with their name on it.
    _declared(Kind.PERSONAL, PatronListEntry, _on(PatronListEntry.patron_id), "listed"),
    # A report of a problem with a record names them (Q358). Deleted here though
    # the key cascades, for the print queue's reason.
    _declared(Kind.PERSONAL, RecordReport, _on(RecordReport.patron_id), "record_reports"),
    # Their suggestions of a title to buy are their own words (ticket 879).
    _declared(Kind.PERSONAL, PurchaseSuggestion, _on(PurchaseSuggestion.patron_id), "purchase_suggestions"),
    # The values of the fields an admin defined are part of the record.
    _declared(Kind.PERSONAL, PatronFieldValue, _on(PatronFieldValue.patron_id), "record"),
    # Their account and every code they were handed go in erasure's transaction,
    # so no sign in outlives the record. `record` carries the account.
    _declared(Kind.ACCOUNT, PatronAccount, _on(PatronAccount.patron_id), "record"),
    _declared(Kind.ACCOUNT, PatronSession, _sessions_of, "sessions"),
    _declared(Kind.ACCOUNT, PatronCode, _on(PatronCode.patron_id), "codes"),
    # The years they borrowed in (Q215 B): the one statistic keyed by them.
    _declared(Kind.STATISTIC, BorrowerYear, _on(BorrowerYear.patron_id), "borrower_years"),
)

#: What `patrons.erase` deletes itself, in declared order.
DELETED_ON_ERASURE: Final = tuple(
    declared for declared in PATRON_TABLES if declared.kind in {Kind.PERSONAL, Kind.TRANSIENT}
)

#: The table lines of `LEFT_OUT`, in declared order (owner, Q373).
LEFT_OUT_LINES: Final = tuple(row.left_out for row in PATRON_TABLES if row.left_out is not None)


def _tables_about_a_patron(metadata: MetaData) -> set[Table]:
    """Every table with a foreign key to `patrons` or to a table this already found.

    Blind spot: a table naming a patron without a foreign key, as failed sign
    ins are keyed on a digest, is not found; `LEFT_OUT` names that one by hand.
    """
    root = metadata.tables["patrons"]
    found: set[Table] = set()
    while True:
        more = {
            table
            for table in metadata.tables.values()
            if table is not root and any(key.column.table in found | {root} for key in table.foreign_keys)
        } - found
        if not more:
            return found
        found |= more


def refuse_undeclared(declared: Sequence[PatronTable], metadata: MetaData) -> None:
    """Raise unless every table about a patron in `metadata` is declared exactly once.

    By name rather than identity, so a test can drive it against a schema it
    builds. Symmetric: a declaration left behind by a dropped table is a claim
    about an erasure nobody can read.
    """
    names = [row.table.name for row in declared]
    twice = sorted({name for name in names if names.count(name) > 1})
    about = {table.name for table in _tables_about_a_patron(metadata)}
    undeclared = sorted(about - set(names))
    gone = sorted(set(names) - about)
    if twice or undeclared or gone:
        raise RuntimeError(
            "PATRON_TABLES and the tables about a patron disagree, so an erasure either leaves a "
            "patron's rows behind or names a table that is not about one. "
            f"Undeclared: {undeclared}. Declared twice: {twice}. Not about a patron: {gone}. "
            "Give each table about a patron one entry in PATRON_TABLES in backend/patron_data.py."
        )


#: Refused at import, not at the first erasure: `Base.metadata` is built from
#: code, so this fires on the machine of whoever added the table and stops
#: every test run until they declare it.
refuse_undeclared(PATRON_TABLES, Base.metadata)
