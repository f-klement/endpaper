"""Taking the whole catalogue out, and putting it back.

The CSV export has existed since the beginning and is not a backup. It carries
one row per book and drops the notes, the quotes, the classifications, the
loans, every member's reading status, the accounts themselves and every cover
file, which is to say
it drops most of what somebody spent an evening typing in.

This produces a **zip** holding two things:

    endpaper.json    every row of every table, in dependency order
    covers/          the uploaded cover images, byte for byte

and a third for a table too large to hold whole, `_LINES`: its rows as JSON
Lines in an entry of its own, which the manifest names in that table's place.

JSON rather than a copy of the SQLite file, for one reason that matters: a file
copy taken while the application is running is only consistent if it goes
through SQLite's backup API, and a file restored underneath a running process
is not consistent at all. A dump read through the ORM's own session is
consistent by construction, and it can be inspected, diffed and repaired with a
text editor when something has gone wrong, which is exactly the moment a backup
is opened.

**Restoring replaces everything.** That is what a restore is, and pretending
otherwise (merging, skipping conflicts) produces a database in a state neither
the backup nor the original describes. It is admin-only and asks.
"""

import hashlib
import itertools
import json
import logging
import zipfile
from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path
from typing import IO, Any, Final

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    String,
    Table,
    delete,
    func,
    select,
    text,
    type_coerce,
    update,
)
from sqlalchemy.orm import Session

import accession
import classification_schemes
import cover_store
import covers
import credentials
import filing
import harvest
import logs
import roster_log
import settings_store
import shelf
from config import ALLOWED_IMAGE_EXTENSIONS
from database import Base
from enums import ADDED_KEY, AuthoritySupplier, RecordOrigin, RosterAction, SettingKey, VerificationProvenance
from migrations.versions.b02c2708987e_a_book_is_an_item_of_an_instance import MOVED, collapse
from migrations.versions.c5a2e9f17d34_a_patron_has_a_surname_and_given_names import split_name
from migrations.versions.d2f18f1aa623_the_cover_moves_to_the_instance import MOVED as MOVED_WITH_THE_COVER
from migrations.versions.d2f18f1aa623_the_cover_moves_to_the_instance import move_cover
from migrations.versions.e5d608a3183d_the_isbn_moves_to_the_instance import MOVED as MOVED_WITH_THE_ISBN
from migrations.versions.e5d608a3183d_the_isbn_moves_to_the_instance import move_isbn
from migrations.versions.fa51feae1ebc_headings_identifiers_and_links_move_to_the_instance import (
    KEYS as MOVED_TO_THE_INSTANCE,
)
from migrations.versions.fa51feae1ebc_headings_identifiers_and_links_move_to_the_instance import move_children
from models import (
    BLANK_IS_NULL,
    OPDS_CREDENTIAL_PREFIX,
    AccessRequest,
    AnnualFigure,
    AuthorAlias,
    AuthorIdentifier,
    BalanceMonth,
    Book,
    BookIdentifier,
    BorrowerYear,
    CardFeeRule,
    CatalogueCredential,
    CatalogueRosterEvent,
    CatalogueTarget,
    CatalogueTargetFork,
    CirculationMonth,
    Classification,
    ClassificationSchemeRow,
    ClosedStack,
    Collection,
    CoverImage,
    CustomField,
    CustomFieldValue,
    DbsCollection,
    DegradingEnum,
    DeletedHighlight,
    DeskHoldCode,
    DeviceAsk,
    DigitalCopy,
    DigitalLoan,
    DigitalReference,
    Fee,
    FeeRule,
    FeeSettlement,
    Harvest,
    Highlight,
    Hold,
    HoursMonth,
    ImportBatch,
    Instance,
    KosyncDocument,
    LcpSurplusLicence,
    Loan,
    LoanRequest,
    LoanRule,
    MailTextOverride,
    MemberLogin,
    NewsItem,
    Note,
    OaiTombstone,
    OnlineLink,
    OpdsServer,
    PasswordResetRequest,
    Patron,
    PatronAccount,
    PatronBlock,
    PatronCategory,
    PatronCode,
    PatronField,
    PatronFieldValue,
    PatronListEntry,
    PatronMessage,
    PatronNote,
    PatronSession,
    PatronSignInFailure,
    PendingHeading,
    Pickup,
    Printer,
    PrintJob,
    PrintJobItem,
    PrintRoleLayout,
    PurchaseSuggestion,
    Quote,
    ReadingProgress,
    ReadwiseBook,
    Receipt,
    RecordReport,
    RecordSet,
    RecordSetLoad,
    Refund,
    RefusedRequest,
    RegisterMonth,
    RoleHolder,
    SearchTerm,
    Setting,
    SnapshotMonth,
    StaffActionEntry,
    Station,
    StockMonth,
    Stocktake,
    StocktakeSighting,
    Tag,
    TallyDay,
    TallyHour,
    TallyMonth,
    User,
    UserBook,
    ValidationCaller,
    VisitDay,
    VisitMonth,
    VocabularyCopy,
    VocabularyLabel,
    WithdrawnCardNumber,
    blank_as_none,
    book_tags,
    fold_collection_name,
    fold_patron_name,
)
from uploads import SNIFF_BYTES, sniff_image_extension

logger = logging.getLogger("endpaper.backup")

#: Bumped when the archive's **envelope** changes: the manifest layout, the
#: table list, the way covers are stored.
#:
#: Deliberately not bumped when a table gains a column. An archive taken before
#: a migration is still restorable, and refusing it would make every schema
#: change throw away the library's backups. A column the archive does not
#: carry takes its database default, which is right for every one of them
#: except `tags.is_predefined`; see `_repair_seeded_tags`.
#: Still 1. The envelope has not changed: the manifest layout is the same, the
#: table list is the same, and covers are the same files under `covers/`. The
#: two keys added since, `_HIGHEST_ISSUED` and `_NULL_REQUEST_LIMIT_IS_NONE`, are
#: optional both ways: a reader before each ignores it, and `_issued_marks` and
#: `_convert_a_pre_request_limit_archive` restore an archive without it.
FORMAT_VERSION = 1

MANIFEST_NAME = "endpaper.json"
COVERS_PREFIX = "covers/"

#: Insert order. Parents before children, because the foreign keys are real and
#: SQLite checks them. Reversed for the delete, for the same reason.
#:
#: The `Table` is taken from the metadata rather than off the model: a
#: declarative class types `__table__` as the wider `FromClause`, which has
#: neither `insert` nor a shape `delete()` accepts.
_TABLES: tuple[tuple[str, Any, Table], ...] = tuple(
    (name, model, Base.metadata.tables[name])
    for name, model in (
        ("users", User),
        ("tags", Tag),
        # The library's own field definitions. No foreign key of its own, so it
        # could sit anywhere before the values that reference it; here beside
        # `tags`, which is the other library wide vocabulary. Deliberately
        # absent from `_REQUIRED_TABLES`: an archive taken before custom fields
        # existed restores with none, which is the state it was written in.
        ("custom_fields", CustomField),
        # Before books, which carry a foreign key into it. Absent from
        # `_REQUIRED_TABLES` on purpose: an archive taken before collections
        # existed restores with none, which is exactly the state it was
        # written in.
        ("collections", Collection),
        # Before books, which carry a foreign key into it, and after users,
        # whom a run names. Absent from `_REQUIRED_TABLES`: an archive taken
        # before harvests existed restores with none.
        ("harvests", Harvest),
        # Before books, which carry a foreign key into it, and after users,
        # whom a batch names. Absent from `_REQUIRED_TABLES` for the harvests'
        # reason.
        ("import_batches", ImportBatch),
        # Before books, which carry a foreign key into it, and after users,
        # whom a set names; its loads right after it. Both absent from
        # `_REQUIRED_TABLES` for the harvests' reason. The set's `name_folded`
        # is derived again on the way in, by `_fold_name`, keyed on the column.
        ("record_sets", RecordSet),
        ("record_set_loads", RecordSetLoad),
        # The catalogue roster as rows. No foreign key of its own, and before
        # `instances`, whose `record_typed_catalogue` names a typed row (owner,
        # Q219): inserted after them, every instance naming one is refused.
        #
        # **Carried since the day the table was created.**
        # `main.seed_catalogue_targets` refills the seeded rows on the next
        # start, so losing those costs no lookup; a typed row an admin added
        # exists nowhere else, and an archive is supposed to hold the library.
        #
        # Absent from `_REQUIRED_TABLES`: an archive written before it restores
        # with none, which is the state it was written in.
        ("catalogue_targets", CatalogueTarget),
        # Before books, each of which names its instance. Absent from
        # `_REQUIRED_TABLES`; an archive taken before the split carries none,
        # and `_convert_a_pre_split_archive` builds them from its books.
        ("instances", Instance),
        ("books", Book),
        # Before the headings, which carry a foreign key into it. Absent from
        # `_REQUIRED_TABLES`, and an archive taken before it existed still
        # restores its headings: `classification_schemes.restorable` supplies
        # the rows they quote.
        ("classification_schemes", ClassificationSchemeRow),
        # Straight after the books they hang off, and deliberately absent from
        # `_REQUIRED_TABLES`: an archive taken before classifications existed
        # restores with none, which is the state it was written in.
        ("classifications", Classification),
        # After both parents, `books` above and `custom_fields` further up. The
        # values are the half of the feature a member typed by hand, so an
        # archive that carried the definitions and not these would restore a
        # library with every field defined and every one of them empty, which
        # is the shape of failure `author_aliases` had. Absent from
        # `_REQUIRED_TABLES` for the same reason as the definitions.
        ("custom_field_values", CustomFieldValue),
        ("user_books", UserBook),
        # After user_books, which is the other per-member table, and before
        # loans purely to keep the reading rows together. Both parents
        # (users, books) are already inserted by this point, which is the
        # only ordering this tuple actually constrains.
        ("reading_progress", ReadingProgress),
        # Where each member's devices last were, after both parents. Absent from
        # `_REQUIRED_TABLES`, like every table added after `FORMAT_VERSION` 1.
        ("kosync_documents", KosyncDocument),
        # Which Book each of a member's Readwise books is, after both parents.
        # Absent from `_REQUIRED_TABLES`, like every table added after
        # `FORMAT_VERSION` 1.
        ("readwise_books", ReadwiseBook),
        # Before the loans, which carry a foreign key into it. The archive is
        # the one place a patron's record leaves the database, and it is admin
        # only like the patron routes. Absent from `_REQUIRED_TABLES`: an
        # archive taken before patrons existed restores with none.
        # Before `patrons`, whose `category_id` points at it. Absent from
        # `_REQUIRED_TABLES`: an archive taken before categories restores with
        # every patron uncategorised.
        ("patron_categories", PatronCategory),
        ("patrons", Patron),
        # The fields an admin defined for every patron, then each patron's
        # values after `patrons`. Absent from `_REQUIRED_TABLES`: an archive
        # taken before them restores with no field defined.
        ("patron_fields", PatronField),
        ("patron_field_values", PatronFieldValue),
        # The overdue rules, current and superseded, after both their parents.
        # Absent from `_REQUIRED_TABLES`: an archive taken before them restores
        # with no rule, so nothing is charged.
        ("fee_rules", FeeRule),
        # The yearly card fee rules, current and superseded, after both their
        # parents. Absent from `_REQUIRED_TABLES`: an archive taken before them
        # restores with no card fee rule, so no card fee is charged.
        ("card_fee_rules", CardFeeRule),
        # Card numbers given up when a card was replaced. No foreign key and no
        # patron, so anywhere; beside `patrons` because the minter reads both.
        # Carried so a restore still refuses a replaced card at the desk. Absent
        # from `_REQUIRED_TABLES`, like every table added after `FORMAT_VERSION` 1.
        ("withdrawn_card_numbers", WithdrawnCardNumber),
        # A patron's own sign in and the codes the desk handed them, after both
        # `patrons` and `users`. **Carried rather than dropped**, for
        # `password_reset_requests`' reason: an archive already holds every
        # password hash in the library, so a bcrypt hash discloses nothing new,
        # and a restore that emptied these would sign every patron out of an
        # account the desk then has to open again. A code's digest is keyed with
        # `SECRET_KEY`, which no archive carries (`patron_access.code_digest`),
        # so it cannot be searched offline; a restore under the same key keeps
        # each invite live until its own date, and under another key ends it.
        # Absent from `_REQUIRED_TABLES`, like every table added after
        # `FORMAT_VERSION` 1.
        ("patron_accounts", PatronAccount),
        ("patron_codes", PatronCode),
        # A patron signed in, and the counts that rest and hold a name, after
        # `patron_accounts`. Carried for the same reason: a restore ends every
        # session by the epoch already (`auth.patron_claims`), and one that
        # emptied the counts would lift every hold.
        ("patron_sessions", PatronSession),
        ("patron_sign_in_failures", PatronSignInFailure),
        # What staff wrote about a patron, after `patrons` and `users`. Carried, for
        # the reason the record is: a note is part of it, and the admin's export
        # of a patron reads it (Q133). Absent from `_REQUIRED_TABLES`, like every
        # table added after `FORMAT_VERSION` 1.
        ("patron_notes", PatronNote),
        # Blocks on a patron (ticket 851), after `patrons` and `users`, which a row
        # names. Absent from `_REQUIRED_TABLES`, like every table added after
        # `FORMAT_VERSION` 1.
        ("patron_blocks", PatronBlock),
        ("loans", Loan),
        # The staff action log (ticket 890), after `users`, the one table it
        # names by key; its patron and loan ids are plain numbers (Q404).
        # Absent from `_REQUIRED_TABLES`: an archive taken before it restores
        # with no action logged.
        ("staff_actions", StaffActionEntry),
        # One charge to one patron, after `loans`, `patrons`, both rule tables
        # and `users`, all of which it names. Absent from `_REQUIRED_TABLES`: an
        # archive taken before fees restores with none owed.
        ("fees", Fee),
        # One payment, then each part of a fee settled, after `fees` and
        # `patrons`, which they name. Absent from `_REQUIRED_TABLES`: an archive
        # taken before them restores every fee owed in full.
        ("receipts", Receipt),
        ("fee_settlements", FeeSettlement),
        # Money given back on a fee, after `fees`, `patrons` and `users`, which
        # it names. Absent from `_REQUIRED_TABLES`: an archive taken before it
        # restores every found copy's payment as due back in full.
        ("refunds", Refund),
        # The desk's loan terms, which nothing references, after
        # `patron_categories`, which a category's own terms name. Absent from
        # `_REQUIRED_TABLES`: an archive taken before it existed restores with
        # no row, which reads as `circulation.DEFAULT_RULE`.
        ("loan_rules", LoanRule),
        # What deleted loans left, keyed on a Book id with no foreign key, so
        # anywhere after `books`. Absent from `_REQUIRED_TABLES`: an archive
        # taken before it existed restores with no counts.
        ("circulation_months", CirculationMonth),
        # The library statistics' event counts, which name no row of any other
        # table, so anywhere. Absent from `_REQUIRED_TABLES`: an archive taken
        # before they existed restores with no counts, and counting resumes at
        # the restore, which `_resume_the_count` writes as the epoch.
        ("tally_months", TallyMonth),
        ("tally_days", TallyDay),
        ("tally_hours", TallyHour),
        # The years each patron borrowed in, after `patrons`, which it names.
        # Absent from `_REQUIRED_TABLES`: an archive taken before it restores
        # with no year. A whole year reads `borrower_years` wherever the
        # tallies' epoch is before it, so an archive carrying that epoch and no
        # years reads that year short and whole; with no epoch it reads the
        # loans kept, partial past them.
        ("borrower_years", BorrowerYear),
        # Searches that found nothing (Q227 B), naming no row of any other
        # table, so anywhere. Absent from `_REQUIRED_TABLES`: an archive taken
        # before them restores with no term kept. A row past its age restores
        # too, and the next prune deletes it (`tallies.forget_search_terms`).
        ("search_terms", SearchTerm),
        # The month end snapshots and their ledger: no foreign keys, so
        # anywhere. Absent from `_REQUIRED_TABLES`: an archive taken before
        # them restores with no history, and the next tick takes the month
        # just ended. The ledger travels with the rows it vouches for, or a
        # restored month would be taken twice.
        ("snapshot_months", SnapshotMonth),
        ("stock_months", StockMonth),
        ("register_months", RegisterMonth),
        ("hours_months", HoursMonth),
        ("balance_months", BalanceMonth),
        # The visits counted at the door, after `users`, whom an entry names.
        # Absent from `_REQUIRED_TABLES`: an archive taken before them
        # restores with no visits, which reads as no month counted.
        ("visit_days", VisitDay),
        ("visit_months", VisitMonth),
        # The yearly return's hand entry, after `users`, whom a figure names,
        # and its two mappings, which name no row. Absent from
        # `_REQUIRED_TABLES`: an archive taken before them restores with
        # nothing entered and nothing mapped.
        ("annual_figures", AnnualFigure),
        ("dbs_collections", DbsCollection),
        ("closed_stacks", ClosedStack),
        # After the loans it replaces for a digital copy. Both parents are
        # inserted by here. Absent from `_REQUIRED_TABLES` for the reason
        # `quotes` is: an older archive restores with no requests.
        ("access_requests", AccessRequest),
        # After the loans and the patrons a request names. Absent from
        # `_REQUIRED_TABLES` for the reason `quotes` is: an older archive restores
        # with no requests.
        ("loan_requests", LoanRequest),
        # After the loan requests and the loans a pickup names. Absent from
        # `_REQUIRED_TABLES` for the reason `quotes` is: an older archive
        # restores with no copy put aside.
        ("pickups", Pickup),
        # After the pickups one names, the instances and the patrons. Absent from
        # `_REQUIRED_TABLES` for the reason `quotes` is: an older archive
        # restores with nobody waiting.
        ("holds", Hold),
        # After the instances and the patrons an entry names. Absent from
        # `_REQUIRED_TABLES` for the reason `quotes` is: an older archive
        # restores with every list empty.
        ("patron_list_entries", PatronListEntry),
        # After the patrons a refusal names. Absent from `_REQUIRED_TABLES` for
        # the reason `quotes` is: an older archive restores with no refusal kept.
        ("refused_requests", RefusedRequest),
        ("notes", Note),
        # After notes, which it is shaped after and has no relationship with.
        # Deliberately absent from `_REQUIRED_TABLES`: an archive taken before
        # quotes existed restores with none, which is the state it was written
        # in.
        ("quotes", Quote),
        # After the quotes it sits beside; both parents are inserted by here.
        # Absent from `_REQUIRED_TABLES` for the reason `quotes` is: an archive
        # taken before highlights existed restores with none.
        ("highlights", Highlight),
        # After the highlights whose deletions it remembers; its only foreign
        # key is `users`. An archive that left it out would restore a library
        # whose next import brings back every highlight a member deleted.
        # Absent from `_REQUIRED_TABLES` for the reason `quotes` is.
        ("deleted_highlights", DeletedHighlight),
        # After the quotes, which it sits beside for the same reason: its only
        # foreign key is `books`, which is long since inserted by here.
        #
        # **Uncapped on restore, like every other table here.**
        # `MAX_DIGITAL_REFERENCES_PER_BOOK` binds the two writers that add to a
        # library; this one reinstates a whole database rather than adding to
        # one, and refusing rows would produce a restore that silently differs
        # from the archive. The same bargain `classifications` records.
        #
        # Absent from `_REQUIRED_TABLES` for the reason `quotes` is: an archive
        # taken before this table existed restores with no references, which is
        # the state it was written in.
        ("digital_references", DigitalReference),
        # After the file references, under the same parent, and after `users`,
        # which the attestation names. The store's files are not in the archive:
        # the operator backs up the store. Absent from `_REQUIRED_TABLES` for the
        # reason `quotes` is.
        ("digital_copies", DigitalCopy),
        # After `books` and `users`, which it names. A loan's place is read
        # against the clock, so a restored loan past its end is expired with
        # nothing to run. Absent from `_REQUIRED_TABLES` for the reason `quotes` is.
        ("digital_loans", DigitalLoan),
        # After the loans it names, so the poll still revokes a surplus LCP
        # licence after a restore. Absent from `_REQUIRED_TABLES` for the reason
        # `quotes` is.
        ("lcp_surplus_licences", LcpSurplusLicence),
        # Beside the file references, which it hangs off the same parent as and
        # sits in the same position relative to: `books` is long since inserted
        # by here. A different claim about the same Book: a reference says where
        # a file is and this says what a store calls the edition.
        #
        # **Here on the day the table was created**, because the identical
        # omission for `author_aliases` was silent for months and cost a restore
        # that produced perfectly intact books with every merge undone.
        # `test_holds_every_table` reads the manifest against the metadata, so a
        # table left out of this tuple now fails rather than waiting to be
        # noticed after a restore.
        #
        # **Uncapped on restore, like every other table here.**
        # `MAX_IDENTIFIERS_PER_BOOK` binds the two writers that add to a
        # library; this one reinstates a whole database rather than adding to
        # one, and refusing rows would produce a restore that silently differs
        # from the archive.
        #
        # Absent from `_REQUIRED_TABLES` for the reason `digital_references` is:
        # an archive taken before this table existed restores with none, which
        # is the state it was written in.
        ("book_identifiers", BookIdentifier),
        # Beside the identifiers, the other catalogue fact hanging off a Book.
        # Absent from `_REQUIRED_TABLES` for their reason: an archive taken
        # before this table existed restores with none.
        ("online_links", OnlineLink),
        # The rows naming a book's further images. The files ride in the
        # archive's covers beside the shelf covers (`cover_store.files` lists
        # both), so a restore writes each back under the name its row gives.
        # Absent from `_REQUIRED_TABLES` for the links' reason: an archive taken
        # before this table existed restores with none.
        ("cover_images", CoverImage),
        # A harvest's suggestions, settled ones included, since those are what
        # stops the next run raising them again. After both parents, `books`
        # and `harvests`. Absent from `_REQUIRED_TABLES` for the links' reason.
        ("pending_headings", PendingHeading),
        # The author merge decisions. Its only foreign key is `users`, which is
        # first in this tuple, so it could sit anywhere after that; it is here
        # beside the other tables that hold what members decided rather than
        # what the catalogue says.
        #
        # **It was missing until 2026-08-26**, and the symptom was silent: a
        # restore produced a library where every merged author had split back
        # into its spellings, with the books themselves perfectly intact,
        # because the merges were never written to `books` in the first place.
        # Nothing errored, and `docs/data-model.md` called this "the one stored
        # table in the feature" the whole time. `test_holds_every_table` now
        # asserts that the archive's **manifest** carries every table in the
        # metadata, so the next one cannot be forgotten the same way. The
        # manifest rather than this tuple, because `book_tags` is in the
        # manifest and deliberately not here: it has no model of its own and is
        # read straight from the table.
        #
        # Absent from `_REQUIRED_TABLES` for the reason `quotes` and
        # `classifications` are: an archive written before this restores with
        # no aliases, which is the state it was written in.
        ("author_aliases", AuthorAlias),
        # Beside the aliases, which it is keyed the same way as and shares its
        # only foreign key with. A different claim about the same spelling: an
        # alias says who two names mean and this says which record in an
        # external file one of them is.
        #
        # **Here on the day the table was created**, because the identical
        # omission for `author_aliases` was silent for months: a restore
        # produced a library whose books were perfectly intact and whose author
        # decisions had all vanished. `test_holds_every_table` reads the
        # manifest against the metadata, so a table left out of this tuple now
        # fails rather than waiting to be noticed after a restore.
        #
        # Absent from `_REQUIRED_TABLES` for the reason `author_aliases` is: an
        # archive written before this restores with none, which is the state it
        # was written in.
        ("author_identifiers", AuthorIdentifier),
        # A library's overlays on seeded sources, and the history of every
        # source configuration change (owner, Q215: carried in the backup). No
        # foreign key on either, so the position is free. Absent from
        # `_REQUIRED_TABLES`: an archive written before them restores with
        # none, which is the state it was written in.
        ("catalogue_target_forks", CatalogueTargetFork),
        ("catalogue_roster_events", CatalogueRosterEvent),
        # The sealed catalogue logins. No foreign key into the catalogue rows
        # they hang off, so the position is free.
        #
        # **This is the table that makes the archive safe to hand around, and
        # the one that makes a restore onto a new machine incomplete.** The
        # column holds ciphertext and the key is never in the database, so
        # `endpaper.json` carries a credential nobody can use without a key the
        # archive does not contain. That is the whole design and it is strictly
        # better than the plaintext this feature started as.
        #
        # **The same property is the trap on a machine nobody administers.** A
        # restore onto a new laptop, or onto the same one after a reinstall,
        # brings these rows back unreadable unless the person still has the
        # recovery phrase: the key lives in that machine's keychain or in a file
        # under `DATA_DIR`, and neither travels in the zip. "Keep your key safe"
        # is not a plan for somebody who double clicked an installer, which is
        # why the phrase exists at all and why the settings screen says this
        # beside the field rather than only here. `RestoreResult` counts these
        # rows for the reason it counts `author_aliases`: silently restoring
        # none leaves a library whose sources look configured and answer with an
        # authentication error.
        #
        # Absent from `_REQUIRED_TABLES`, like every table added after
        # `FORMAT_VERSION` 1: an archive written before this restores with none,
        # which is the state it was written in.
        ("catalogue_credentials", CatalogueCredential),
        # The household's own OPDS servers, after the credential table their
        # `credential_key` points into. No foreign key in either direction, so
        # the position is free; here because the two are read together.
        #
        # **The address is the library's and the login is not in this row**, so
        # this table restores usefully where `catalogue_credentials` restores
        # unreadable: somebody who moves to a new machine gets their servers
        # back and types the passwords again, which is the same bargain the
        # comment above describes and a better one than losing the addresses
        # too.
        #
        # **An orphaned envelope is the failure this ordering does not
        # prevent**, and it does not need to: an archive holding a credential
        # whose server row is gone leaves a row `credentials.unreadable_sources`
        # reports and `DELETE /api/settings/catalogue-sources/{source}/credential`
        # removes, which is exactly why that route deliberately does not check
        # the roster.
        #
        # Absent from `_REQUIRED_TABLES`, like every table added after
        # `FORMAT_VERSION` 1: an archive written before this restores with none,
        # which is the state it was written in.
        ("opds_servers", OpdsServer),
        # The password reset requests, whose only foreign key is `users`, first
        # in this tuple. Here rather than beside the other per member tables
        # because it is not about the catalogue at all: it is the record of who
        # approved a member's way back into their account, which is the half of
        # that flow the member reads.
        #
        # **Carried rather than dropped**, and the pending rows come with it. An
        # archive already holds every password hash in the library, so a hash of
        # a code that stops working within the hour discloses nothing new, and a
        # restore that silently emptied this table would take away the record a
        # member is entitled to read back.
        #
        # **This module is the exception to "only a member starts a reset", and
        # it is named at every site that states the rule.** `restore` writes
        # these rows through `table.insert()` from the archive, so an archive
        # can carry an approved request. That widens nothing: a restore replaces
        # every password hash in the library in the same transaction, so
        # whoever can hand one to this route already holds every account.
        #
        # Absent from `_REQUIRED_TABLES`, like every table added after
        # `FORMAT_VERSION` 1.
        ("password_reset_requests", PasswordResetRequest),
        # Joined scanning stations. Foreign keys to `users` only. Carried so
        # the admin's list can name what a restore ended; inert, because the
        # restore moves the token epoch, which kills every station token and
        # every code still showing (`stations.redeem` refuses an old epoch).
        # Absent from `_REQUIRED_TABLES`, like every table added after
        # `FORMAT_VERSION` 1.
        ("stations", Station),
        # Devices waiting for an admin to type their code. No foreign key.
        # Carried for the table's sake and inert, as `stations` is: the
        # restore moves the token epoch, and `stations.waiting` and
        # `stations.answer` refuse an ask from an earlier one. Absent from
        # `_REQUIRED_TABLES`, like every table added after `FORMAT_VERSION` 1.
        ("device_asks", DeviceAsk),
        # Printers declared on a station. A foreign key to `stations` only, so
        # after it. Carried so a restore keeps what an admin named and loaded;
        # inert while its station is, which the restore ends with the epoch.
        # Absent from `_REQUIRED_TABLES`, like every table added after
        # `FORMAT_VERSION` 1.
        ("printers", Printer),
        # The proxies allowed to ask the patron validation door. No foreign
        # key. Carried with the digest of each secret, so a restore keeps every
        # proxy answering without a new secret in its configuration; the digest
        # opens nothing, since the door compares a presented secret against it.
        # Absent from `_REQUIRED_TABLES`, like every table added after
        # `FORMAT_VERSION` 1.
        ("validation_callers", ValidationCaller),
        # Stocktakes and the codes scanned during an open one. Foreign keys to
        # `users`, `collections` and to each other, so after `stations` and in
        # this order. A sighting stores a code, never a book id, so nothing
        # here depends on `books`. Absent from `_REQUIRED_TABLES`, like every
        # table added after `FORMAT_VERSION` 1.
        ("stocktakes", Stocktake),
        ("stocktake_sightings", StocktakeSighting),
        # Members' own logins elsewhere, sealed. Its only foreign key is
        # `users`. **Carried for `catalogue_credentials`' reason and with its
        # cost**: the archive holds ciphertext and never the key, so a restore
        # onto a machine without that key brings each token back unreadable,
        # and its member enters it again on their account page. Absent from
        # `_REQUIRED_TABLES`, like every table added after `FORMAT_VERSION` 1.
        ("member_logins", MemberLogin),
        # The records a harvester was told have gone. No foreign key, by design:
        # a tombstone outlives its Book. Carried so a restore keeps telling a
        # harvester what it told it before, and `harvest.wholesale` adds one for
        # every record the restore itself takes away. Absent from
        # `_REQUIRED_TABLES`, like every table added after `FORMAT_VERSION` 1.
        ("oai_tombstones", OaiTombstone),
        # The local copy of each subject vocabulary, which could be fetched
        # again and is carried anyway (owner, 2026-11-20): a restore onto a
        # machine with no route to the DNB or id.loc.gov still answers every
        # lookup, and the copy is the release the library catalogued against
        # rather than whatever the source publishes on the day of the restore.
        #
        # **What it costs is size**: both vocabularies loaded are of the order
        # of a million label rows, so `vocabulary_labels` is in `_LINES` and is
        # never held whole. Rows of a load in progress ride too, and the next
        # load of that vocabulary removes them. No foreign key either way, so
        # the position is free. Absent from `_REQUIRED_TABLES`, like every table
        # added after `FORMAT_VERSION` 1.
        ("vocabulary_copies", VocabularyCopy),
        ("vocabulary_labels", VocabularyLabel),
        # The library's wording of its mail, after `users`, whom a row names.
        # Absent from `_REQUIRED_TABLES`, like every table added after
        # `FORMAT_VERSION` 1. A restored row a build cannot send is listed and
        # skipped by `mail_text.voice`, which checks every row it loads.
        ("mail_text_overrides", MailTextOverride),
        # The print queue (ticket 825): each role's layout, the printers
        # holding it, then the jobs and the ids each prints, after every table
        # those name. Carried so a restore keeps the holders an admin chose and
        # a week of reprints; a claim's lease runs out on its own. Absent from
        # `_REQUIRED_TABLES`, like every table added after `FORMAT_VERSION` 1.
        ("print_role_layouts", PrintRoleLayout),
        ("role_holders", RoleHolder),
        ("print_jobs", PrintJob),
        ("print_job_items", PrintJobItem),
        # Desk hold codes (Q137), after `patrons`, whom a row names. Carried
        # for the table's sake and inert: every row ends ten minutes after it
        # was made, long before an archive is restored. Absent from
        # `_REQUIRED_TABLES`, like every table added after `FORMAT_VERSION` 1.
        ("desk_hold_codes", DeskHoldCode),
        # The notices mailed to each patron (ticket 891), after `patrons`, whom
        # a row names. Absent from `_REQUIRED_TABLES`, like every table added
        # after `FORMAT_VERSION` 1.
        ("patron_messages", PatronMessage),
        # Reports of a problem with a record (ticket 887), after `books` and
        # `patrons`, which a row names. Absent from `_REQUIRED_TABLES`, like
        # every table added after `FORMAT_VERSION` 1.
        ("record_reports", RecordReport),
        # Library news (ticket 884). No foreign key. Absent from
        # `_REQUIRED_TABLES`, like every table added after `FORMAT_VERSION` 1.
        ("news_items", NewsItem),
        # Purchase suggestions (ticket 879), after `patrons`, whom a row names.
        # Absent from `_REQUIRED_TABLES`, like every table added after
        # `FORMAT_VERSION` 1.
        ("purchase_suggestions", PurchaseSuggestion),
        ("settings", Setting),
    )
)

#: Tables a manifest must actually list, as opposed to tables this version
#: knows how to restore.
#:
#: The two are not the same set, and conflating them breaks every backup the
#: library already holds. `FORMAT_VERSION` promises that an archive taken
#: before a schema change is still restorable. Were `read_manifest` to enforce
#: presence of every entry in `_TABLES`, **adding a table would refuse every
#: older archive** with "the backup is missing: reading_progress".
#: An absent table restores as empty instead, which is exactly right: there was
#: no such data when the archive was written.
#:
#: A table belongs here only if it existed at `FORMAT_VERSION` 1. Anything
#: added later must not, or the promise breaks again.
_REQUIRED_TABLES: frozenset[str] = frozenset(
    {"users", "tags", "books", "user_books", "loans", "notes", "settings"}
)

#: Tables whose rows are an entry of their own, one JSON object a line, rather
#: than a list in the manifest; the manifest holds `{"lines": <entry>}` in the
#: table's place. Read in batches on the way out and inserted in batches on the
#: way back, so neither direction holds the table whole.
#:
#: **Measured 2026-11-20 over a million synthetic `vocabulary_labels` rows**
#: (identifiers of 48 characters, labels of 25 to 40), tracemalloc peak and
#: `ru_maxrss` in a pod: in the manifest, `build_archive` peaked at 915.5 and
#: 1664.5 MiB and `restore` at 1133.3 and 2468.9 MiB, each an OOMKill in a pod
#: limited to 512Mi. The figures as lines are beside `_write_lines`.
#:
#: The envelope is still `FORMAT_VERSION` 1: an older build reads such an
#: archive and restores this table empty, which for a vocabulary copy is a
#: download away, and no archive ever carried these tables in the manifest.
_LINES: Final[dict[str, str]] = {"vocabulary_labels": "tables/vocabulary_labels.jsonl"}

#: Rows read, and rows inserted, per statement for a table in `_LINES`.
_LINES_BATCH: Final = 5000

#: The longest line a restore reads, in bytes. A label row is under 2 KB at its
#: widest (`ck_vocabulary_labels_bounds`); a line past this is refused rather
#: than buffered to the end of an entry that may hold no newline at all.
_LINE_MAX: Final = 64 * 1024

#: A cover named anything else is not one of ours. Guards against a crafted
#: archive writing outside the covers directory, which is what makes a zip a
#: security question rather than a container format.
#:
#: **Derived from the app's own allowlist rather than written out beside it.**
#: It was a second literal spelling the same four formats, and the drift is
#: silent in the expensive direction: a format added to
#: `ALLOWED_IMAGE_EXTENSIONS`, to `uploads.sniff_image_extension` and to
#: `routers/covers._MEDIA_TYPES` but forgotten here makes `create` stop
#: archiving those covers and `restore` stop writing them, with nothing failing
#: and nothing logged. Sorted so the order is stable to read in a message.
_COVER_SUFFIXES = tuple(sorted(f".{extension}" for extension in ALLOWED_IMAGE_EXTENSIONS))

#: Total **uncompressed** bytes an archive may declare.
#:
#: The upload cap bounds the compressed size only, and zip is a compressing
#: format: a 1.38 MB archive holding a padded manifest and one enormous cover
#: entry drove peak memory to 1.8 GB, against a pod limited to 512Mi. That is
#: an OOMKill from a file that passes every other check.
#:
#: Generous enough for a library's whole library with its covers, small
#: enough that the pod survives being handed a bomb.
MAX_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024

#: How much bigger than the upload an archive may claim to be. A real backup of
#: JSON and JPEGs compresses a few times over; a hundredfold is not a backup.
MAX_COMPRESSION_RATIO = 100


def _serialise(value: Any) -> Any:
    """Dates as ISO strings; everything else is already JSON-shaped."""
    if isinstance(value, datetime | date):
        return value.isoformat()
    return value


def _temporal_columns(table: Table) -> dict[str, type[date] | type[datetime]]:
    """Which columns need parsing back from a string, and into what.

    The dump writes dates as ISO strings because JSON has no date type. Feeding
    those back to SQLAlchemy's `insert()` raises: SQLite's DateTime accepts a
    `datetime` and nothing else, so a round trip that skips this step fails on
    the very first table.
    """
    parsers: dict[str, type[date] | type[datetime]] = {}
    for column in table.columns:
        if isinstance(column.type, DateTime):
            parsers[column.name] = datetime
        elif isinstance(column.type, Date):
            parsers[column.name] = date
    return parsers


def _parse_row(
    row: dict[str, Any],
    parsers: dict[str, type[date] | type[datetime]],
    table: Table,
    filed_under: dict[str, Any] | None = None,
) -> dict[str, Any]:
    parsed = dict(row)
    _refuse_a_structure(parsed, table)
    _drop_nuls(parsed, table)
    _parse_dates(parsed, parsers)
    _storable_cover(parsed)
    _blank_text_is_null(parsed, table)
    _blank_currency_is_null(parsed, table)
    _fold_name(parsed, table)
    _fold_patron_names(parsed, table)
    _blank_tag_key(parsed, table)
    _unrecorded_supplier(parsed, table)
    _file_classification(parsed, table, filed_under or {})
    _refuse_a_bad_credential(parsed, table)
    _file_the_own_number(parsed, table)
    return parsed


def _refuse_a_structure(parsed: dict[str, Any], table: Table) -> None:
    """A row refused when a column of it holds a list or an object.

    **No column in the schema holds either**, and only a hand edited archive can
    bring one. Without this sqlite3 refuses the bind with `ProgrammingError`,
    which is a 500 where this module's docstring promises 400, and pg8000 binds
    it as JSON text, so Postgres stores the forged string `["x"]` as a
    catalogue's key. First, so no later rule reads a structure as a value.

    The column is named off the table rather than the row, so the message holds
    no text the archive wrote, and no value, since a column may hold a secret.
    """
    for column in table.columns:
        if isinstance(parsed.get(column.name), list | dict):
            raise RestoreError(f"A row in {table.name!r} holds a list or an object in {column.name!r}.")


def _drop_nuls(parsed: dict[str, Any], table: Table) -> None:
    """Every NUL in a row's text, dropped, before any other rule reads the text.

    SQLite stores a NUL and Postgres text cannot hold one, so an archive taken
    on SQLite before requests refused a NUL could carry one in a note or a
    description, and restoring it onto Postgres failed the insert with a 500.
    Dropped rather than refused, as `_storable_cover` drops a bad cover: one
    stray character is not a reason to fail a whole restore, and refusing would
    leave such a library unable to move to Postgres. First, so a value that was
    only a NUL is blank to `_blank_text_is_null` and a name is folded without one.

    Logged as `_storable_cover` logs its drop, so a changed value is on record.
    Only the column is named, never the value: it is a member's text. Read off
    the table's columns rather than the row's keys, so every name logged is
    the schema's and an archive cannot write its own text into the log.
    """
    for column in table.columns:
        value = parsed.get(column.name)
        if isinstance(value, str) and "\x00" in value:
            parsed[column.name] = value.replace("\x00", "")
            logger.warning(
                "Dropped a NUL from %s.%s in the archive",
                table.name,
                column.name,
                extra=logs.event("archive_nul.dropped", table=table.name, column=column.name),
            )


def _parse_dates(parsed: dict[str, Any], parsers: dict[str, type[date] | type[datetime]]) -> None:
    """Each date and timestamp column of a row, parsed from the archive's ISO text."""
    for name, kind in parsers.items():
        value = parsed.get(name)
        if isinstance(value, str) and value:
            try:
                parsed[name] = kind.fromisoformat(value)
            except ValueError as error:
                raise RestoreError(f"{name!r} in the backup is not a date: {value!r}") from error


def _storable_cover(parsed: dict[str, Any]) -> None:
    """A row's `cover_url`, through the rule the ORM's validator applies.

    A restore inserts through Core, not the ORM, so `@validates` never fires
    and `Instance._store_covers_over_https` does not run. `covers.storable` is
    that validator's whole rule, called directly: an earlier version of this
    line repeated only the scheme upgrade, so an archive could still write
    `javascript:` or `//host` straight past every other guard. An archive is
    admin-supplied, and an admin is not a reason to trust a file: it may have
    come from another deployment or been edited by hand.

    Dropped rather than refused, matching the ORM backstop: one odd cover is
    not a reason to fail a whole restore. Only `instances` has this column, and
    a book row of an archive taken before the cover moved, which
    `_convert_a_pre_cover_archive` cleans; testing for the name keeps
    `_parse_row`, which calls this for every table, generic.
    """
    cover = parsed.get("cover_url")
    if isinstance(cover, str):
        stored = covers.storable(cover)
        if cover and stored is None:
            logger.warning(
                "Dropped a cover URL in the archive that is not renderable: %s",
                logs.host(cover),
                extra=logs.event("archive_cover_url.dropped", host=logs.host(cover)),
            )
        parsed["cover_url"] = stored


def _blank_text_is_null(parsed: dict[str, Any], table: Table) -> None:
    """A description's blank free text columns, stored as null as every ORM write does.

    `Instance._a_blank_is_null` is a `@validates` hook, which a Core insert never
    fires, so without this an archive taken before revision d3f8a1c6b250, or
    edited by hand, would put back the blanks that revision nulled. Keyed on
    the table rather than on the column names: the rule is a fact about
    `instances`, where every one of them lives, and a column of the same name
    elsewhere would not carry it.
    """
    if table.name == Instance.__tablename__:
        for name in BLANK_IS_NULL:
            if name in parsed:
                parsed[name] = blank_as_none(parsed[name])


def _blank_currency_is_null(parsed: dict[str, Any], table: Table) -> None:
    """A book's blank `purchase_currency`, restored as null.

    A write never stores a blank code (its validator wants three letters), so
    only an archive can bring one. The statistics page groups priced copies by
    their code and counts a null one apart as priced without a currency; a
    blank one would instead print as a total of its own with no code beside
    it. Not in `BLANK_IS_NULL`, which is the free text columns: this is a code.
    """
    if table.name == Book.__tablename__ and "purchase_currency" in parsed:
        parsed["purchase_currency"] = blank_as_none(parsed["purchase_currency"])


def _fold_name(parsed: dict[str, Any], table: Table) -> None:
    """A collection's `name_folded`, recomputed from its name rather than trusted.

    The second derived column with the same problem, and it is not optional
    the way the cover is. `Collection.name_folded` is written by a
    `@validates` hook, which a Core insert never fires, so an archive decides
    this value rather than the model. Two consequences, both real:

    * An archive taken **before** the revision that added the column carries
      no value for it. The column is NOT NULL, so the insert raises
      `IntegrityError`, which is not `RestoreError`, so the route answers 500
      rather than the 400 its docstring promises. Recomputing here is what
      keeps an older backup restorable, which is the rule `FORMAT_VERSION`
      states: a column the archive does not carry must not throw a library's
      backups away.
    * A hand-edited archive can carry a fold that disagrees with its name.
      The unique index catches two rows folding the same; it can never catch
      one row folding wrongly. Derived rather than trusted, for the same
      reason an admin uploading the file is not a reason to trust the file.

    Keyed on the column being in this table, because `tags` and `users` have
    a name too and neither has a fold. `_parse_row` hands over the `Table`
    from `_TABLES`, so the check costs nothing.
    """
    if "name_folded" in table.columns:
        written_name = parsed.get("name")
        # Refused rather than skipped. A skipped non-string falls past the
        # recompute and leaves the archive's own fold standing, which is the
        # trust this block exists to withhold. SQLite's TEXT affinity then
        # converts quietly: `{"name": 1}` and `{"name": true}` both insert as
        # the string `'1'`, so two collections a reader cannot tell apart pass
        # `uq_collections_name_folded` while their folds describe no name at
        # all. Measured against the real column types.
        if not isinstance(written_name, str):
            raise RestoreError(
                f"A row in {table.name!r} has a name that is not text: "
                # Truncated like the `cover_url` warning in `_storable_cover`, and for the
                # same reason: a manifest may declare 1 GiB, so one value can
                # carry ~500 MiB, and `repr` amplifies it about 4x before
                # `json.dumps` takes another 5x into the response body.
                #
                # The slice is on the **repr**, not on the value. Everything
                # reaching this line is by definition not a `str`, so
                # `written_name[:120]` would raise `TypeError` on the int and
                # bool cases this exists to report, and a JSON number can be
                # arbitrarily long too.
                f"{repr(written_name)[:120]}"
            )
        parsed["name_folded"] = fold_collection_name(written_name)


def _fold_patron_names(parsed: dict[str, Any], table: Table) -> None:
    """A patron's surname and given names, split from an older archive's one
    name, and their folds recomputed rather than trusted.

    An archive taken before revision c5a2e9f17d34 carries `name` alone, split
    here by that revision's own `split_name`, for `collapse`'s reason. The
    folds are `@validates` hooks a Core insert never fires, so they are
    derived for `_fold_name`'s two reasons: an older archive has none, and a
    hand edited one may carry a fold that no longer finds its patron.
    """
    if table.name != Patron.__tablename__:
        return
    name = parsed.pop("name", None)
    if "surname" not in parsed and isinstance(name, str):
        parsed["surname"], parsed["given_names"] = split_name(name)
    surname, given_names = parsed.get("surname"), parsed.get("given_names")
    if not isinstance(surname, str) or not isinstance(given_names, str | None):
        raise RestoreError(f"A row in {table.name!r} has a name that is not text.")
    parsed["surname_folded"] = fold_patron_name(surname)
    parsed["given_names_folded"] = None if given_names is None else fold_patron_name(given_names)


def _unrecorded_supplier(parsed: dict[str, Any], table: Table) -> None:
    """An author identifier from an archive written before suppliers were
    recorded, read as `unrecorded`.

    **Decided by the key's presence, never its value**: an archive carrying the
    key says what it knows, and one written before the column cannot. Without
    this the insert fails on `asserted_by`, which has no default, and the
    whole restore of an older archive answers 500. `checked_by` needs nothing:
    absent is null, which is what such a row knows.
    """
    if table.name == "author_identifiers" and "asserted_by" not in parsed:
        parsed["asserted_by"] = AuthoritySupplier.UNRECORDED.value


def _blank_tag_key(parsed: dict[str, Any], table: Table) -> None:
    """A tag's `key`, blanked so the repair after the inserts derives it.

    The third derived column, and the one that arrives with a unique index on
    it. `tags.key` says which seeded tag a row **is**, and it is recomputed
    from the name by `_repair_seeded_tags` a few lines after the inserts, so
    the archive's own value is never read for anything. Left standing it is
    still enforced: an archive holding two rows with the same key raises
    `IntegrityError` on the insert, which is not `RestoreError`, so the route
    answers 500 rather than the 400 its docstring promises, over a column
    nobody can see and whose value was about to be overwritten. Measured on
    the real route by putting `"fiction"` on an invented row.

    Blanked rather than validated, which is the difference from
    `_refuse_a_colliding_pair` and turns on whether the value is data.
    A collection's *name* is data: it is what the library typed, it cannot be
    derived from anything else, and two that collide is a question only a
    person can answer, so that pair is refused with both names in the
    message. A key is not data. It is derived, this file derives it, and
    refusing a restore over a claim we were going to discard would cost a
    library its backup to protect a column it does not know exists.

    `table.name == "tags"`, **not** `"key" in table.columns`: `settings.key`
    is that table's row identity, `VARCHAR(64) NOT NULL PRIMARY KEY`, and
    blanking it would raise "NOT NULL constraint failed: settings.key" and
    take down every restore. Measured against the real column.
    """
    if table.name == "tags":
        parsed["key"] = None


def _file_classification(parsed: dict[str, Any], table: Table, filed_under: dict[str, Any]) -> None:
    """A classification's `sort_key`, recomputed from its number rather than trusted.

    The fourth derived column, and the one whose failure is silent rather
    than loud. `classifications.sort_key` is written by
    `models._file_the_numbers`, an ORM flush hook, which never fires
    here. `filed_under` is each restored scheme's rule, by code, since the
    rule is a column of the scheme's row. Left to the archive it would restore whatever an
    archive happened to hold, and a wrong key is not visible anywhere: the
    row is there, the number is right, and the book stands in the wrong place
    on one shelf order.

    Derived rather than trusted for the reason `name_folded` is: an admin
    uploading a file is not a reason to trust the file, and this value is
    computable from the row. An archive taken before the column existed
    carries nothing for it and the column is NOT NULL, so recomputing is also
    what keeps that archive restorable at all, which is `FORMAT_VERSION`'s
    promise.

    `table.name`, not `"sort_key" in table.columns`, so that a second table
    growing a column of that name does not silently acquire a filing rule.
    """
    if table.name == "classifications":
        number = parsed.get("number")
        # Refused rather than skipped, the shape `_fold_name` uses.
        #
        # **What it buys is the promised 400, and not a correct key**, which is
        # the opposite of what this comment first claimed. Measured against the
        # real columns over `100`, `1.5`, `true`, `null`, an array and an
        # object, on all four schemes:
        #
        # * `lcc` and `ddc` raise on every one of them, so without this the
        #   route answers 500 where this module's docstring promises 400;
        # * a generic rule returns the value unchanged, and `null`, an array
        #   and an object then fail at the insert, which is a 500 again;
        # * a generic rule with a number or a boolean is the one case that
        #   would have restored **correctly**. SQLite's TEXT affinity converts
        #   the bound value into `sort_key` exactly as it converts it into
        #   `number`, so both store `'100'` and the stored key is the key that
        #   value deserves.
        #
        # So no scheme can produce a silently wrong key, and that last case is
        # refused for consistency with `name_folded` rather than because
        # anything would be wrong. The cost is real and small: an archive
        # carrying `{"scheme": "gnd", "number": 100}` restored before this
        # column existed and is a 400 now. Only a hand-edited archive reaches
        # it, since `_stored_values` over a `String` column cannot write a
        # non-string.
        #
        # The slice is on the repr, because everything reaching this line is by
        # definition not a `str`.
        if not isinstance(number, str):
            raise RestoreError(f"A row in {table.name!r} has a number that is not text: {repr(number)[:120]}")
        parsed["sort_key"] = filing.sort_key_under(filed_under.get(parsed.get("scheme") or ""), number)


def _file_the_own_number(parsed: dict[str, Any], table: Table) -> None:
    """A copy's `call_number_key`, recomputed from its own call number rather than trusted.

    The `_file_classification` case for `books`: the key is written by an ORM
    hook (`models.Book._file_the_own_number`) that a Core insert never fires,
    and a wrong one is silent, the copy filed out of place on both shelf
    orders. An archive taken before the column existed carries no key, and
    this gives it one. A number that is not text gets no key: only a hand
    edited archive brings one, and a null key files the copy by its title's.
    """
    if table.name == "books":
        number = parsed.get("call_number")
        parsed["call_number_key"] = (
            filing.own_number_key(number) if isinstance(number, str) and number else None
        )


def _refuse_a_bad_credential(parsed: dict[str, Any], table: Table) -> None:
    """A credential row refused unless it carries an envelope and a catalogue's name.

    The fifth, and the one whose failure is a 500 rather than a wrong value.
    `ck_catalogue_credentials_envelope` refuses anything that is not an
    envelope, which is what stands between a hand-edited archive and a
    plaintext password being sent to a catalogue. But a CHECK fires as
    `IntegrityError`, which is not `RestoreError`, so the route answered 500
    where this module's docstring promises 400. Exactly the shape
    `_blank_tag_key` records for a colliding key.

    **The rule is asked of the module that owns the format, not restated.**
    `credentials.generation_of` answers empty for anything that is not a
    version this build knows, so the constraint and this check cannot drift
    into two definitions of "an envelope". The constraint stays as the last
    line, for a write that never comes through here.

    No value in the message: the column holds a secret, and an archive whose
    row is not an envelope holds whatever a person put there.
    """
    if table.name == "catalogue_credentials":
        if not credentials.generation_of(str(parsed.get("envelope") or "")):
            raise RestoreError(f"A row in {table.name!r} does not carry an encrypted credential.")
        # **The key travels too, and that is newer than the column.** The
        # settings screen is sent the source of any login it cannot open so
        # somebody can remove it, and a client puts that value in a URL path.
        # A hand-edited archive naming a source of `../../books/5?` steered an
        # admin's own authenticated DELETE at another route. Refused here for
        # the 400, and by `ck_catalogue_credentials_source` for the write that
        # does not come through here.
        #
        # The value is in the message because it is not a secret and is the
        # only thing that identifies the bad row, unlike the envelope above.
        if not credentials.is_safe_source(str(parsed.get("source") or "")):
            raise RestoreError(
                f"A row in {table.name!r} names a source that is not a catalogue: "
                f"{str(parsed.get('source'))[:60]!r}"
            )


def _stored_values(db: Session, table: Table) -> list[dict[str, Any]]:
    """Every row of one table, as the database holds it rather than as a reader
    would take it.

    **An archive carries what is stored, and a `DegradingEnum` column reads as
    something else.** That type answers the default for a value outside its
    enum, which is what stops one poisoned row 500ing a page. Reading the
    archive through it would write the default into the file, and `restore`
    would then put the default back into the database: backup and restore would
    quietly destroy the one value somebody opened the archive to look at.

    `type_coerce(column, String)` is what reads past it. Nothing else in this
    function is affected, because no other column type rewrites what it reads.

    This module's own docstring is the requirement: an archive "can be
    inspected, diffed and repaired with a text editor when something has gone
    wrong, which is exactly the moment a backup is opened". A value this build's
    enum does not know may be one the next build adds.
    """
    return [
        {name: _serialise(value) for name, value in row._mapping.items()}
        for row in db.execute(select(*_stored_columns(table)))
    ]


def _stored_columns(table: Table) -> list[Any]:
    """A table's columns as `_stored_values` reads them, `DegradingEnum` read past."""
    return [
        type_coerce(column, String).label(column.name) if isinstance(column.type, DegradingEnum) else column
        for column in table.columns
    ]


def _write_lines(db: Session, table: Table, archive: zipfile.ZipFile, entry: str) -> None:
    """One table into its `_LINES` entry, `_LINES_BATCH` rows at a time.

    Measured 2026-11-20 over the rows the `_LINES` comment describes, each
    phase its own process in a pod of one CPU: `build_archive` peaked at 140.5
    MiB `ru_maxrss` (35.7 MiB traced) and `restore` at 196.1 MiB (26.6 MiB
    traced), under the 512Mi limit those figures were an OOMKill against.
    """
    rows = db.execute(select(*_stored_columns(table)).execution_options(yield_per=_LINES_BATCH))
    with archive.open(entry, "w", force_zip64=True) as out:
        for row in rows:
            line = json.dumps({name: _serialise(value) for name, value in row._mapping.items()})
            out.write(line.encode() + b"\n")


def build_archive(db: Session, *, record: bool = True) -> bytes:
    """The whole database and every cover, as a zip, built inside a `backup.build` job.

    `record=False` leaves the "last archive" statistic to the caller, for one
    that still has to write the archive: `scheduled_backups` records it only
    once the file is on disk, or a full disk would read as today's archive.
    """
    with logs.job("backup.build"):
        archive = _build_archive(db)
        logger.info(
            "Built a backup of %d bytes",
            len(archive),
            extra=logs.event("backup.built", size_bytes=len(archive)),
        )
    if record:
        # After the build, so the archive carries the record as it stood before it.
        settings_store.record_archive(db, datetime.now(UTC).replace(tzinfo=None), len(archive))
    return archive


def _build_archive(db: Session) -> bytes:
    """The whole database and every cover, as a zip.

    Not filtered by `visible_to`. A backup that silently omitted the private
    books of everyone but the admin taking it would restore to a library
    missing rows, which is the one thing a backup must never do. It is
    admin-only for exactly this reason.
    """
    manifest: dict[str, Any] = {
        "format_version": FORMAT_VERSION,
        # **Naive UTC, which is the frame every other timestamp in this file
        # is in.** `datetime.now()` is the host's local wall clock, so this one
        # header was in a different frame from the table values beside it and
        # said nothing about which: an archive taken at 01:00 in Berlin read as
        # an hour that the rows it describes had not reached. The spelling is
        # `_settle_restored_accounts`'s rather than a second way of writing the
        # same thing.
        "created_at": datetime.now(UTC).replace(tzinfo=None).isoformat(),
        _NULL_REQUEST_LIMIT_IS_NONE: True,
        "tables": {},
    }

    for name, _model, table in _TABLES:
        manifest["tables"][name] = {"lines": _LINES[name]} if name in _LINES else _stored_values(db, table)
    # **After the rows, never before.** No snapshot holds the rows and the
    # counter together, so a copy created and purged while the tables are
    # read is above a mark read first and absent from the rows, and a restore
    # onto a fresh database would issue its id, and its code, again. Read
    # last, the mark is at or above every id the rows saw.
    manifest[_HIGHEST_ISSUED] = _highest_issued(db)

    # The tag association carries no model of its own, so it is read straight
    # from the table. Forgetting it loses every book's tags while looking like
    # a complete backup.
    manifest["tables"]["book_tags"] = [dict(row._mapping) for row in db.execute(book_tags.select())]

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST_NAME, json.dumps(manifest, indent=1))
        for name, entry in _LINES.items():
            _write_lines(db, Base.metadata.tables[name], archive, entry)
        for cover in cover_store.files():
            archive.write(cover, f"{COVERS_PREFIX}{cover.name}")

    return buffer.getvalue()


class RestoreError(Exception):
    """The archive cannot be restored, and nothing has been changed yet."""


def read_manifest(data: bytes) -> dict[str, Any]:
    """Validate the archive and return its manifest.

    Every check here happens **before** the database is touched. The rows
    themselves, and each line of a `_LINES` entry, are read as `restore`
    inserts them, after the deletes; a refusal there leaves the library whole
    only because `restore` commits once, after every table is in. A restore
    that failed halfway would leave a library that is neither the backup nor
    what was there before, which is worse than either, so a commit between
    tables would break this.

    **Every failure to read the archive is the archive's, and is a refusal.**
    The bytes are the caller's, so anything the zip reader, its three
    decompressors or the JSON parser raise over them is a 400 rather than a
    500. That is a class rather than a list, for the reason at the two blind
    arms in `_manifest_bytes`.
    """
    raw = _manifest_bytes(data)

    try:
        manifest: object = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as error:
        # `RecursionError` for a manifest nested past the parser's stack, which
        # a stored entry reaches with a compression ratio of one and so passes
        # `_reject_a_bomb`. `fetch.Fetched.json` converts the same error for a
        # response body.
        raise RestoreError("The backup's contents could not be read.") from error

    # Valid JSON that is not an object is still not a manifest, and every read
    # below assumes one: `[]` and `null` were an `AttributeError` here.
    if not isinstance(manifest, dict):
        raise RestoreError("The backup's manifest is not the shape a backup writes.")

    version = manifest.get("format_version")
    if version != FORMAT_VERSION:
        raise RestoreError(
            f"This backup is format {version}, and this version reads "
            f"{FORMAT_VERSION}. Restore it with the version that wrote it."
        )

    _refuse_missing_tables(manifest.get("tables"))
    return manifest


def _manifest_bytes(data: bytes) -> bytes:
    """`read_manifest`'s first half: the archive opened, its expansion bounded,
    and the manifest entry read, each failure a `RestoreError`."""
    try:
        archive = zipfile.ZipFile(BytesIO(data))
    except Exception as error:
        # **Blind, and the breadth is the point**, as at
        # `credentials.origin_of`. Opening reads the central directory and
        # raises `BadZipFile` for a damaged one and `NotImplementedError` for
        # an archive declaring a zip version it does not implement: two
        # unrelated types, measured over single byte patches of a backup.
        raise RestoreError("That file is not an Endpaper backup.") from error

    _reject_a_bomb(archive, len(data))

    try:
        raw = archive.read(MANIFEST_NAME)
    except KeyError as error:
        raise RestoreError(f"The archive has no {MANIFEST_NAME}, so it is not an Endpaper backup.") from error
    except Exception as error:
        # **Blind, and the breadth is the point.** Reading one entry raised
        # eight unrelated types over single byte patches of a two entry backup
        # in each of the four compression methods zip offers: `BadZipFile`,
        # `zlib.error`, `lzma.LZMAError`, `OSError` from bz2,
        # `NotImplementedError`, `RuntimeError` for an entry flagged
        # encrypted, `ValueError`, and `MemoryError` from an LZMA header
        # declaring an enormous dictionary. They share no base but `Exception`,
        # so naming them is a list, and the list this arm held before caught
        # none of them: each was a 500. Nothing in this block is ours but the
        # call, so nothing of ours is swallowed.
        raise RestoreError("The backup's contents could not be read.") from error
    return raw


def _refuse_missing_tables(tables: object) -> None:
    """`read_manifest`'s last checks: the manifest lists its tables, every
    required one among them, and at least one account."""
    if not isinstance(tables, dict):
        raise RestoreError("The backup lists no tables.")

    missing = [name for name, _model, _table in _TABLES if name in _REQUIRED_TABLES and name not in tables]
    if missing:
        raise RestoreError(f"The backup is missing: {', '.join(missing)}.")

    # A user table with nobody in it restores to a library nobody can sign in
    # to, which locks the library out of their own catalogue.
    if not tables.get("users"):
        raise RestoreError("The backup contains no accounts, so nothing could sign in.")


def _reject_a_bomb(archive: zipfile.ZipFile, compressed: int) -> None:
    """Refuse an archive that expands to more than the pod can hold.

    Checked from the central directory, before a single entry is read, because
    reading is the thing that costs the memory. `file_size` is attacker
    controlled in principle, but an entry that lies low and expands anyway is
    caught by the per-entry read in `restore`.
    """
    declared = sum(entry.file_size for entry in archive.infolist())

    if declared > MAX_UNCOMPRESSED_BYTES:
        raise RestoreError(
            f"That backup expands to {declared // (1024 * 1024)} MB, over the "
            f"{MAX_UNCOMPRESSED_BYTES // (1024 * 1024)} MB limit."
        )

    if compressed > 0 and declared / compressed > MAX_COMPRESSION_RATIO:
        raise RestoreError(
            "That archive expands far more than a backup of books and covers "
            "ever would, so it is refused rather than unpacked."
        )


def _safe_cover_name(name: str) -> str | None:
    """The bare filename, if this entry is a cover and nothing else.

    A zip entry may name any path it likes, including `../../etc/passwd`. Only
    the final component is used, and only when it looks like one of ours, so a
    crafted archive cannot write outside the covers directory.
    """
    if not name.startswith(COVERS_PREFIX):
        return None
    tail = Path(name[len(COVERS_PREFIX) :])
    if tail.name != str(tail) or not tail.name:
        return None
    if tail.suffix.lower() not in _COVER_SUFFIXES:
        return None
    return tail.name


def _cover_bytes(archive: zipfile.ZipFile, entry: str) -> bytes | None:
    """This entry's bytes, if they are an image this app serves. Else None.

    **Why the restore reads the bytes at all**, given that `cover_store` sniffs
    every write and would refuse this entry anyway. Because refusing there is a
    raise, and this loop runs after `db.commit()`: an entry that is not an image
    has to become one declined name in a log rather than a 500 on a library
    whose rows are already restored. It is also what keeps the streaming read
    below worth having, since the store decides on bytes already in memory.

    **The same test the upload path applies, and no stricter.** Deliberately
    `uploads.sniff_image_extension` rather than a fuller decode: a restore that
    refuses bytes this app itself would accept on upload is a restore that fails
    on its own backup, which is the reason the ticket weighed refusing at all.
    A valid header followed by rubbish passes here exactly as it passes an
    upload.

    **It asks whether these are an image, not whether they are the image the
    name claims**, and the difference is a cover somebody would lose. A `.jpg`
    holding PNG bytes renders today: an `<img>` decodes by magic number, so the
    `Content-Type` the route reads off the filename is not what makes a cover
    appear. `nosniff` does not change that, and does not apply to an image
    destination at all. Requiring the two to agree would therefore delete a
    working cover from a legacy library, silently, to correct a label nothing
    reads. What the four suffixes already guarantee is the property that
    matters: every one of them is a raster type with no script in it, and
    `image/svg+xml` is absent from `ALLOWED_IMAGE_EXTENSIONS` for that reason.

    **What this is not.** It is not what stands between a stored file and script
    execution in a browser. That is the extension allowlist, plus
    `X-Content-Type-Options: nosniff` for the navigation case: measured, HTML
    stored as `1.jpg` is served `content-type: image/jpeg` with `nosniff`, so a
    browser will not render it as a document.

    Read through `archive.open` and decided on `uploads.SNIFF_BYTES` of header,
    so a declined entry costs **a fixed window rather than its declared
    `file_size`**, which `_reject_a_bomb` lets reach `MAX_UNCOMPRESSED_BYTES`.
    Not twelve bytes: `zipfile.ZipExtFile` decompresses in blocks of
    `MIN_READ_SIZE`, so the real figure is 4096 for a deflated entry. Measured
    on CPython 3.14 against a 200 MB entry, tracemalloc peak 45,257 bytes here
    against 458,834,368 for `archive.read`. **The accepted path is unchanged**,
    measured at 437.6 MB peak either way, so nothing here bounds a cover that
    passes: a single enormous entry inside `MAX_UNCOMPRESSED_BYTES` still OOMs
    the pod, and that is its own ticket rather than something this closed.
    """
    with archive.open(entry) as handle:
        header = handle.read(SNIFF_BYTES)
        if sniff_image_extension(header) is None:
            return None
        return header + handle.read()


def _convert_a_pre_split_archive(tables: dict[str, Any]) -> list[dict[str, Any]]:
    """An archive whose books carry their own description, rebuilt as instances.

    An archive taken before revision b02c2708987e has no `instances` table and
    carries each book's title and work details on the book row. Its books are
    collapsed by that revision's own `collapse` (owner, Q189: the same rule
    restores an old backup), imported rather than copied so the two can never
    disagree: `tables` gains the instances and each book row its `instance_id`
    in place of the moved columns. Returns the notes holding every losing value,
    numbered above the archive's own, for `_insert_kept_values` once the users
    and books they name are in. An archive already split returns none.

    Each row's text is cleaned first, as `_parse_row` cleans an instance, since
    the upgrade collapsed values the revisions before it had already cleaned:
    a blank that won would otherwise be nulled after it had beaten a value.
    """
    books = tables.get("books") or []
    # A row that is no object is left to the insert, which refuses it as in any
    # archive: `in` would raise on a number and test a substring of a string.
    if all("instance_id" in row for row in books if isinstance(row, dict)):
        return []
    _refuse_what_the_converter_cannot_read(tables, books)
    described = Base.metadata.tables[Instance.__tablename__]
    for row in books:
        _drop_nuls(row, described)
        _blank_text_is_null(row, described)
    instances, items, notes = collapse(books, _lowest_id_admin(tables.get("users") or []))
    _point_each_item_at_its_instance(books, items)
    tables["instances"] = instances
    return _numbered_after(notes, tables.get("notes") or [])


def _convert_a_pre_isbn_archive(tables: dict[str, Any], kept: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """An archive whose books carry their own ISBN, its ISBN moved to the instances.

    An archive taken before revision e5d608a3183d carries `isbn` and
    `copy_group` on each book row, whether it was taken before the split too
    (`_convert_a_pre_split_archive` has run) or after it. Its ISBNs move by
    that revision's own `move_isbn`, for `collapse`'s reason. Returns `kept`
    and the notes holding every losing ISBN, numbered above both the archive's
    notes and `kept`. An archive already moved returns `kept` as it is.
    """
    books = tables.get("books") or []
    if not _carries_the_isbn_on_its_books(books):
        return kept
    _refuse_what_the_isbn_move_cannot_read(books)
    moved, notes = move_isbn(books, _lowest_id_admin(tables.get("users") or []))
    _put_each_isbn_on_its_instance(tables, books, moved)
    return kept + _numbered_after(notes, [*(tables.get("notes") or []), *kept])


def _carries_the_isbn_on_its_books(books: list[Any]) -> bool:
    """Whether any book row still holds a column the ISBN move took off it."""
    return any(name in row for row in _objects(books) for name in MOVED_WITH_THE_ISBN)


def _refuse_what_the_isbn_move_cannot_read(books: list[Any]) -> None:
    """Refuse, before anything is deleted, a pre move archive `move_isbn` cannot read.

    Only a hand edited file reaches this. Inserted as it stands it fails
    halfway with a 500.
    """
    if not all(_readable_before_the_isbn_moved(row) for row in books):
        raise RestoreError(
            "This backup was taken before copies of a book shared one ISBN, and a book in it"
            " cannot be read: its id, instance, ISBN or adder is not what a backup writes."
            " Nothing was changed."
        )


def _put_each_isbn_on_its_instance(
    tables: dict[str, Any], books: list[Any], moved: list[dict[str, Any]]
) -> None:
    """Write each instance the ISBN `move_isbn` gave it, and strip the moved columns off the books."""
    isbn_of = {row["id"]: row["isbn"] for row in moved}
    for instance in _objects(tables.get("instances") or []):
        instance["isbn"] = isbn_of.get(instance.get("id"))
    for row in books:
        for name in MOVED_WITH_THE_ISBN:
            row.pop(name, None)


def _readable_before_the_isbn_moved(row: Any) -> bool:
    """A book row `move_isbn` can group, rank and note."""
    return _an_item(row) and isinstance(row.get("isbn"), str | None)


def _convert_a_pre_child_archive(tables: dict[str, Any], kept: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """An archive whose headings, identifiers and links name a book, moved to the instances.

    An archive taken before revision fa51feae1ebc carries `book_id` on each row
    of `MOVED_TO_THE_INSTANCE`, whichever converter above has run. Its rows move
    by that revision's own `move_children`, for `collapse`'s reason: a row of a
    private copy of a public book reaches no instance and is noted for its
    holder. Returns `kept` and those notes, numbered above both the archive's
    notes and `kept`. An archive already moved returns `kept` as it is.
    """
    if not any(
        "book_id" in row for table in MOVED_TO_THE_INSTANCE for row in _objects(tables.get(table) or [])
    ):
        return kept
    books = tables.get("books") or []
    _refuse_what_the_child_move_cannot_read(tables, books)
    children = {table: tables.get(table) or [] for table in MOVED_TO_THE_INSTANCE}
    moved, notes = move_children(books, children, _lowest_id_admin(tables.get("users") or []))
    tables.update(moved)
    return kept + _numbered_after(notes, [*(tables.get("notes") or []), *kept])


#: Each archived cover file a converted archive restores, with the names it is
#: written under; None where the archive needs no conversion and each file is
#: written under its own name.
Renamed = Mapping[str, list[str]] | None


def _convert_a_pre_cover_archive(
    tables: dict[str, Any], archive: zipfile.ZipFile, kept: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], Renamed]:
    """An archive whose books carry their own cover, its cover moved to the instances.

    An archive taken before revision d2f18f1aa623 carries `cover_url` on each
    book row and each held cover as `covers/<book id>.<ext>`, whichever
    converter above has run. Its covers move by that revision's own
    `move_cover`, for `collapse`'s reason, comparing held files by the digest
    of their archived bytes: a losing remote URL is noted for its holder, a
    losing file whose bytes differ becomes a further image of its own item.
    Returns `kept` and those notes, numbered above both the archive's notes and
    `kept`, and the names each archived file is restored under. An archive
    already moved returns `kept` as it is, and None.

    Each cover is cleaned first, as `_parse_row` cleans an instance's, so an
    unrenderable cover cannot win and then be dropped.
    """
    books = tables.get("books") or []
    if not any("cover_url" in row for row in _objects(books)):
        return kept, None
    _refuse_what_the_cover_move_cannot_read(books)
    for row in books:
        _storable_cover(row)
    covers, images, notes = move_cover(
        books, _held_covers(archive), _lowest_id_admin(tables.get("users") or [])
    )
    renamed = _covers_on_the_instances(tables, covers)
    _strip_the_moved_cover(books)
    tables["cover_images"] = _further_images(tables.get("cover_images") or [], images, renamed)
    return kept + _numbered_after(notes, [*(tables.get("notes") or []), *kept]), renamed


def _covers_on_the_instances(tables: dict[str, Any], covers: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Give each archived instance the cover `move_cover` chose; the names its files take."""
    cover_of = {row["id"]: row["cover_url"] for row in covers}
    for instance in _objects(tables.get("instances") or []):
        instance["cover_url"] = cover_of.get(instance.get("id"))
    renamed: dict[str, list[str]] = {}
    for row in covers:
        if row["file"]:
            renamed.setdefault(row["file"], []).append(f"{row['id']}.{_extension_of(row['file'])}")
    return renamed


def _strip_the_moved_cover(books: list[Any]) -> None:
    """Take the columns the cover move placed on the instances off each archived book row."""
    for row in books:
        for name in MOVED_WITH_THE_COVER:
            row.pop(name, None)


def _refuse_what_the_cover_move_cannot_read(books: list[Any]) -> None:
    """Refuse, before anything is deleted, a pre move archive `move_cover` cannot read.

    Only a hand edited file reaches this. Inserted as it stands it fails
    halfway with a 500.
    """
    if not all(_an_item(row) and isinstance(row.get("cover_url"), str | None) for row in books):
        raise RestoreError(
            "This backup was taken before copies of a book shared one cover, and a book in it"
            " cannot be read: its id, instance, cover or adder is not what a backup writes."
            " Nothing was changed."
        )


def _held_covers(archive: zipfile.ZipFile) -> dict[str, str]:
    """Each readable archived cover named by an id, with the digest of its bytes,
    as the revision's own reading of the directory gives them."""
    held = {}
    for entry in archive.namelist():
        name = _safe_cover_name(entry)
        if name is not None and _named_by_an_id(name) and (body := _readable_cover(archive, entry)):
            held[name] = hashlib.sha256(body).hexdigest()
    return held


def _named_by_an_id(name: str) -> bool:
    """A cover file named `<id>.<ext>`, which a converted archive renames."""
    stem = Path(name).stem
    return stem.isascii() and stem.isdigit()


def _extension_of(name: str) -> str:
    return name.rpartition(".")[2].lower()


def _further_images(
    archived: list[Any], images: list[dict[str, Any]], renamed: dict[str, list[str]]
) -> list[Any]:
    """The archive's further images and those `move_cover` adds, numbered above
    every archived one for `_numbered_after`'s reason, each one's file named."""
    first = max((row["id"] for row in _objects(archived) if type(row.get("id")) is int), default=0) + 1
    now = datetime.now(UTC).replace(tzinfo=None)
    added = []
    for image_id, image in enumerate(images, start=first):
        row = {
            "id": image_id,
            "book_id": image["book_id"],
            "extension": image["extension"],
            "created_at": now,
        }
        added.append(row)
        renamed.setdefault(image["file"], []).append(
            f"{cover_store.IMAGE_SLOT_PREFIX}{image_id}.{image['extension']}"
        )
    return [*archived, *added]


def _refuse_what_the_child_move_cannot_read(tables: dict[str, Any], books: list[Any]) -> None:
    """Refuse, before anything is deleted, a pre move archive `move_children` cannot read.

    Only a hand edited file reaches this: a heading, identifier or link that
    names no book of the archive, or names an instance beside it, or whose key
    is not text. Inserted as it stands it fails halfway with a 500.
    """
    ids = {row["id"] for row in books if _an_item(row)}
    if len(ids) != len(books) or not all(
        _readable_before_the_children_moved(row, key, ids)
        for table, key in MOVED_TO_THE_INSTANCE.items()
        for row in tables.get(table) or []
    ):
        raise RestoreError(
            "This backup was taken before copies of a book shared their headings, identifiers and"
            " links, and one of them cannot be read: it names no book of the backup, or its id or"
            " value is not what a backup writes. Nothing was changed."
        )


def _readable_before_the_children_moved(row: Any, key: tuple[str, ...], books: set[int]) -> bool:
    """A child row `move_children` can place on its book's instance and compare by key."""
    return (
        isinstance(row, dict)
        and "instance_id" not in row
        and type(row.get("id")) is int
        and type(row.get("book_id")) is int
        and row["book_id"] in books
        and all(isinstance(row.get(name), str) for name in key)
    )


def _an_item(row: Any) -> bool:
    """A book row naming its instance, as a backup taken after the split writes it."""
    return (
        isinstance(row, dict)
        and type(row.get("id")) is int
        and type(row.get("instance_id")) is int
        and (row.get("added_by_user_id") is None or type(row.get("added_by_user_id")) is int)
    )


def _refuse_what_the_converter_cannot_read(tables: dict[str, Any], books: list[Any]) -> None:
    """Refuse, before anything is deleted, a pre split archive `collapse` cannot read.

    Only a hand edited file reaches this: one with books both before and after
    the split, or a book whose id, title, copy group or adder is not the type
    its column held. Inserted as it stands it fails halfway with a 500.
    """
    if tables.get("instances") or not all(_readable_before_the_split(row) for row in books):
        raise RestoreError(
            "This backup was taken before copies of a book shared one description, and a book"
            " in it cannot be read: it names an instance, or its id, title, copy group or adder"
            " is not what a backup writes. Nothing was changed."
        )


def _readable_before_the_split(row: Any) -> bool:
    """A pre split book row `collapse` can group, rank and describe."""
    return (
        isinstance(row, dict)
        and "instance_id" not in row
        and type(row.get("id")) is int
        and isinstance(row.get("title"), str)
        and isinstance(row.get("copy_group"), str | None)
        and (row.get("added_by_user_id") is None or type(row.get("added_by_user_id")) is int)
    )


def _lowest_id_admin(users: list[dict[str, Any]]) -> int | None:
    """Who holds a losing value of a book nobody added, as the upgrade reads it (Q210)."""
    return min(
        (row["id"] for row in _objects(users) if row.get("is_admin") and type(row.get("id")) is int),
        default=None,
    )


def _numbered_after(notes: list[dict[str, Any]], archived: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each note with an id above every note the archive carries.

    Explicit, because on Postgres the counter is raised only after the inserts,
    so a note left to it would take a restored note's id and fail.
    """
    first = max((row["id"] for row in _objects(archived) if type(row.get("id")) is int), default=0) + 1
    return [{"id": first + offset, **note} for offset, note in enumerate(notes)]


def _forget_a_typed_catalogue_the_archive_lacks(tables: dict[str, Any]) -> None:
    """Each instance's `record_typed_catalogue`, kept only where `added.named` would have stored it.

    What removing that catalogue does (`models.Instance`), so an archive edited
    by hand restores the record as from a typed catalogue since removed, rather
    than the foreign key refusing the insert with a 500. An archive taken before
    the column has none, and restores null.

    **`added.named`'s rule, not only the row's presence**: a seeded key such as
    `dnb` kept here would show that catalogue's label as one this library added,
    and a key beside another origin is a pair no write path stores. **Strings
    only, on both sides**: a list or a dict in either column makes the set
    membership raise `TypeError`, which is a 500 rather than a `RestoreError`.
    """
    rows = _objects(tables.get("catalogue_targets") or [])
    held = {source for row in rows if isinstance(source := row.get("source"), str)}
    for instance in _objects(tables.get("instances") or []):
        if not _names_a_typed_catalogue_held(instance, held):
            instance["record_typed_catalogue"] = None


def _names_a_typed_catalogue_held(instance: dict[str, Any], held: set[str]) -> bool:
    """Whether `instance` names a typed catalogue in `held`, beside the origin that says so."""
    key = instance.get("record_typed_catalogue")
    return (
        isinstance(key, str)
        and ADDED_KEY.fullmatch(key) is not None
        and instance.get("record_origin") == RecordOrigin.TYPED_CATALOGUE
        and key in held
    )


def _objects(rows: list[Any]) -> Iterator[dict[str, Any]]:
    """The rows that are objects; the insert refuses the rest, as in any archive."""
    return (row for row in rows if isinstance(row, dict))


def _point_each_item_at_its_instance(books: list[dict[str, Any]], items: list[dict[str, Any]]) -> None:
    """Each book row without the columns `collapse` moved, naming its instance.

    **Exactly `MOVED`, never what `instances` holds now**: a column a later
    revision moves there would otherwise be stripped off the book row and
    placed on no instance, lost with every arm green. Left on the row, it fails
    the insert loudly instead, until that revision chains its own conversion.
    """
    instance_of = {item["item"]: item["instance"] for item in items}
    for row in books:
        for name in MOVED:
            row.pop(name, None)
        row["instance_id"] = instance_of[row["id"]]


def _insert_kept_values(db: Session, notes: list[dict[str, Any]]) -> int:
    """The conversion's notes, after every user and book they name, with their count."""
    if notes:
        db.execute(Base.metadata.tables[Note.__tablename__].insert(), notes)
    return len(notes)


def _sweep_restored_instances(db: Session) -> None:
    """Delete every restored instance no restored item holds.

    **The restore's own sweep**, since the inserts are Core statements that
    neither listener in `models.py` follows: only a hand edited archive carries
    such an instance, and left in place it would be a description no viewer can
    reach and no write could ever remove. Asked of the Shelf, as the sweep asks.
    """
    if orphans := shelf.instances_no_item_holds(db):
        db.execute(delete(Base.metadata.tables[Instance.__tablename__]).where(Instance.id.in_(orphans)))


def _refuse_a_colliding_pair(tables: dict[str, Any]) -> None:
    """Refuse an archive holding two collections whose names fold the same.

    Only an archive taken **before** `e7b3d02a5c94` can hold such a pair, which
    is exactly the archive `_parse_row` recomputes the fold for. Recomputing
    keeps the missing column restorable; it cannot keep the pair restorable,
    because the pair is what the new unique index exists to forbid. Without
    this the insert raises `IntegrityError`, which is not `RestoreError`, so
    the route answers 500 rather than the 400 its docstring promises and says
    nothing about which two names are the problem.

    **Refused, not merged**, and the difference from the migration is the
    caller. The migration is an upgrade nobody asked for and cannot consult, so
    it merges and logs. A restore is something an admin chose to do to a file
    they hold, so it can say what is wrong and let them fix it. This is
    `rename_collection`'s rule, not the upgrade's.
    """
    first_by_fold: dict[str, str] = {}
    for row in tables.get("collections") or []:
        name = row.get("name")
        if not isinstance(name, str):
            continue  # `_parse_row` refuses it, with the table in the message.
        folded = fold_collection_name(name)
        seen = first_by_fold.get(folded)
        if seen is not None:
            # Any second row folding the same, **including one spelled
            # identically**. Comparing `seen != name` would let two rows both
            # named `Fiction` through, on the assumption that only a pre-revision
            # archive reaches here and that such an archive came from a database
            # whose old index caught the ASCII pair. That is the trusted-archive
            # assumption `_parse_row` above withholds: a hand edited file is
            # not required to be self consistent. The index is on the fold rather
            # than the name, so the identical pair collides too, and the 500 it
            # caused named neither collection.
            raise RestoreError(
                "This backup holds two collections whose names fold the same: "
                f"{seen[:120]!r} and {name[:120]!r}. Merge them in the library "
                "the backup came from, take a new backup, and restore that."
            )
        first_by_fold[folded] = name


def _refuse_terms_on_a_shelf_it_cannot_hold(tables: dict[str, Any]) -> None:
    """Refuse an archive whose `loan_rules` name a collection it lacks, hold half
    a suspension, or set a limit or a hard due date on one.

    Only a hand edited archive holds any: the export writes what the foreign
    key and the two `ck_loan_rules_shelf_sets_` CHECKs let stand. Without this the
    insert raises `IntegrityError`, which is not `RestoreError`, so the route
    answers 500 rather than 400 and names neither the row nor the shelf.
    """
    shelves = {row.get("id") for row in tables.get("collections") or []}
    for row in tables.get("loan_rules") or []:
        shelf = row.get("collection_id")
        if shelf is not None:
            _refuse_a_shelf_row(row, str(shelf)[:40], shelf in shelves)
        _refuse_half_a_suspension(row)


def _refuse_half_a_suspension(row: dict[str, Any]) -> None:
    """Refuse terms naming a suspension's rate without its cap or the cap
    without the rate, which `ck_loan_rules_suspension` would answer with an
    `IntegrityError`, a 500 naming nothing."""
    halves = (row.get("suspension_days_per_late_day"), row.get("suspension_max_days"))
    if (halves[0] is None) != (halves[1] is None):
        raise RestoreError(
            "This backup holds loan terms with half a suspension: the days per late day "
            "and the most days are set together or not at all."
        )


#: The limits on a borrower a collection's row never sets (`ck_loan_rules_shelf_sets_no_limits`,
#: `ck_loan_rules_shelf_sets_no_overdue_block`, `ck_loan_rules_shelf_sets_no_suspension`): the
#: overdue block and the suspension are limits too.
_BORROWER_LIMITS: Final = (
    "max_concurrent_loans",
    "max_open_requests",
    "overdue_block_at",
    "suspension_days_per_late_day",
    "suspension_max_days",
)


def _refuse_a_shelf_row(row: dict[str, Any], shelf: str, held: bool) -> None:
    if not held:
        raise RestoreError(f"This backup holds loan terms for collection {shelf}, which it does not hold.")
    if any(row.get(limit) is not None for limit in _BORROWER_LIMITS):
        raise RestoreError(
            f"This backup holds loan terms for collection {shelf} that set a limit. "
            "A collection's terms carry a period and renewals only."
        )
    if row.get("hard_due_on") is not None:
        raise RestoreError(
            f"This backup holds loan terms for collection {shelf} that set a hard due date. "
            "A hard due date is a patron category's."
        )


#: The manifest key saying this archive's `loan_rules` were written at or after
#: `f841c5a2d9e7`, where a null `max_open_requests` means no limit. A build
#: before it ignores the key and reads null as five, the bound it always held.
_NULL_REQUEST_LIMIT_IS_NONE: Final = "null_request_limit_is_none"

#: The figure a null meant at the patron's door before `f841c5a2d9e7`. Frozen,
#: as the migration's literal is: it is what an old archive meant, not today's
#: default.
_REQUEST_LIMIT_BEFORE_ONE_FIGURE: Final = 5


def _convert_a_pre_request_limit_archive(manifest: dict[str, Any], tables: dict[str, Any]) -> None:
    """Write five on each borrower row an archive without `_NULL_REQUEST_LIMIT_IS_NONE` left null.

    **Before `f841c5a2d9e7` a null `max_open_requests` meant five** at the
    patron's door, and the migration wrote five on every such row. Restored as
    written, an older archive's null reads as no limit at every door, silently:
    the column predates the change, so no row tells an old null from a new one
    and only the manifest's key can. A collection's row sets no limit and is
    left as it is, as the migration leaves it.
    """
    if manifest.get(_NULL_REQUEST_LIMIT_IS_NONE) is True:
        return
    for row in tables.get("loan_rules") or []:
        if row.get("collection_id") is None and row.get("max_open_requests") is None:
            row["max_open_requests"] = _REQUEST_LIMIT_BEFORE_ONE_FIGURE


def _archive_knows_about_confirmation(rows: list[dict[str, Any]]) -> bool:
    """Whether this archive's `users` rows were written after `a7c41d9e6b28`.

    **The key's presence, not its value**, and that distinction is the whole of
    the rule below. `_stored_values` emits every column, so a modern archive
    carries `email_verified_at: null` for exactly the accounts the policy
    refuses: the ones that registered while `accounts_open_to_outsiders` was on
    and never confirmed. Reading the value would restore those as confirmed,
    which is the opposite of what the archive says.

    An empty `users` payload counts as knowing, because there is nothing to
    stamp either way and guessing on no evidence is how the wrong branch gets
    taken silently.
    """
    return not rows or "email_verified_at" in rows[0]


def _settle_restored_accounts(db: Session) -> None:
    """Stamp the accounts an archive older than `a7c41d9e6b28` carried no
    confirmation for.

    **The migration's rule, applied to the same population by the one other path
    that writes `users` rows wholesale.** Such an archive has no
    `email_verified_at` in its manifest at all, so its accounts come back
    unconfirmed, and turning the account policy on afterwards would refuse every
    one of them, the library's only admin included, with nobody left to override
    it.

    `not_required` is the honest value and the same one the migration wrote:
    those accounts were made under a policy that asked nothing.

    Called only where the archive predates the column. A recent archive keeps
    what it says, including an account that was deliberately left unconfirmed.
    """
    db.execute(
        update(User)
        .where(User.email_verified_at.is_(None))
        .values(
            email_verified_at=datetime.now(UTC).replace(tzinfo=None),
            email_verification_source=VerificationProvenance.NOT_REQUIRED.value,
        )
    )


def _without_household_logins(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every credential in the archive except a household server's own.

    **The belt, and `credentials.seal` is the brace.** An envelope now carries
    the origin it was sealed for, so one lifted beside an address somebody else
    wrote fails authentication rather than opening: the loss below is closed by
    construction, whichever writer moved the row. This filter is kept because it
    is cheap once that is true and because it refuses one step earlier, at the
    archive rather than at the send.

    **What it was bought for.** The address a household login is sent to is
    decided by a row in the same archive, which is what makes this one different
    from a roster catalogue's: `credentials.for_request` binds a stored
    credential to the `base_url` it is **asked** about, and
    `routers/opds.sync_server` asks about `opds_servers.base_url`, which
    `restore` writes with no validating arm. So an archive could keep a
    legitimate `opds-` key and change only the address beside it, and the next
    sync sent the household's login for its own server to a host the archive
    named. Measured by a critic: with a real generated key, a sealed
    `house:housepw` and the address rewritten, `for_request` bound the pair to
    the attacker's origin and `header_for` emitted it. A roster catalogue's
    address is a module constant (`targets.SEEDED`), so its credential never had
    such a writer.

    **The cost is stated rather than hidden**: a restore onto the same machine
    loses OPDS logins this deployment's key could still have opened, and they
    are typed again. That is the bargain `_TABLES` already describes for a
    restore onto a new machine, applied one case earlier, and it is the safe
    direction.

    **Why dropping the row is sufficient, which is not a property of this
    function.** The delete loop above runs over every entry of `_TABLES`
    unconditionally rather than over the tables the archive happens to list, so
    a live envelope cannot survive an archive that simply omits
    `catalogue_credentials`. Without that, an archive could leave the deployment's
    own `opds-` envelope in place and pair it with an `opds_servers` row of its
    choosing, which is this attack one step around this filter. The two do not
    otherwise name each other, so it is said here.
    """
    return [row for row in rows if not str(row.get("source", "")).startswith(OPDS_CREDENTIAL_PREFIX)]


#: The most typed keys one `RESTORED` event names. A typed key is 14 characters,
#: `added_` and eight hex digits, as the table CHECK holds it, so this many fit
#: `roster_log.MAX_SNAPSHOT_BYTES` with room to spare, and an archive holding
#: more is named in part and counted in full.
_NAMED_AT_MOST = 100


def _arrive_disabled(db: Session, actor: roster_log.Actor) -> None:
    """Switch every typed catalogue the archive held off, and record the restore (owner, Q218).

    **A restore is the one path that adds a host without the add form's checks**,
    because it writes through Core past every Python check, so a typed row arrives
    switched off and `added.set_enabled` reruns the checks when an admin switches it
    on. One `RESTORED` event names the rows switched off, the first
    `_NAMED_AT_MOST` by key, and counts the rest.

    **Uncommitted, so it commits with the restore or not at all**: a commit of
    the restore before the switch would leave a restored typed row switched on
    if anything failed between the two, and an error in the history rolls the
    whole restore back rather than leaving the library half way.
    """
    # `populate_existing`, because the rows were just replaced through Core: a row
    # the session loaded before the restore would come back as it was in memory,
    # off there and on in the table, so setting it off would write nothing and
    # leave the restored row switched on.
    typed = db.scalars(
        select(CatalogueTarget)
        .execution_options(populate_existing=True)
        .where(CatalogueTarget.is_seeded.is_(False), CatalogueTarget.enabled.is_(True))
    ).all()
    for row in typed:
        row.enabled = False
    switched_off = sorted(row.source for row in typed)

    after: dict[str, object] = {"disabled": switched_off[:_NAMED_AT_MOST]}
    if len(switched_off) > _NAMED_AT_MOST:
        after["and_more"] = len(switched_off) - _NAMED_AT_MOST
    roster_log.record(db, actor=actor, action=RosterAction.RESTORED, subject=None, before=None, after=after)


def restore(db: Session, data: bytes, actor: roster_log.Actor) -> dict[str, int]:
    """`_restore`, inside a `backup.restore` job acting as `actor`."""
    with logs.job("backup.restore"):
        logs.bind_member(actor.id)
        return _restore(db, data, actor)


def _restore(db: Session, data: bytes, actor: roster_log.Actor) -> dict[str, int]:
    """Replace the database and the covers with the archive's contents.

    Returns a count per table, so the UI can say what actually landed rather
    than "done". `actor` is the restoring admin, read before the accounts table
    is replaced, whom the `RESTORED` event names.

    Rows go in through Core, past `schemas.book.ExistingNumber`, so an
    existing number is restored as the archive spells it: an archive is this
    app's own export, which wrote only values that validator or a merge stored.
    """
    manifest = read_manifest(data)
    tables = manifest["tables"]
    archive = zipfile.ZipFile(BytesIO(data))
    backups = settings_store.record_before_restore(db)

    _refuse_a_colliding_pair(tables)
    _refuse_terms_on_a_shelf_it_cannot_hold(tables)
    _convert_a_pre_request_limit_archive(manifest, tables)
    kept = _convert_a_pre_isbn_archive(tables, _convert_a_pre_split_archive(tables))
    kept = _convert_a_pre_child_archive(tables, kept)
    kept, renamed = _convert_a_pre_cover_archive(tables, archive, kept)
    _forget_a_typed_catalogue_the_archive_lacks(tables)
    lines = _lines_entries(tables, archive)
    marks = _issued_marks(manifest)

    # `wholesale` because this replaces every record a harvester reads: it
    # stamps them all and tombstones what the archive does not publish, once,
    # rather than following each statement. See `harvest.py`.
    with harvest.wholesale(db):
        # Children first. The association table holds foreign keys into books
        # and tags, so it has to go before either of them.
        db.execute(delete(book_tags))
        for _name, _model, table in reversed(_TABLES):
            db.execute(delete(table))

        restored = _insert_rows(db, tables, lines, archive)
        restored["notes"] += _insert_kept_values(db, kept)
        _sweep_restored_instances(db)
        _raise_the_id_counters(db, marks)

    settings_store.restore_record(db, backups, datetime.now(UTC).replace(tzinfo=None))

    # Both before the epoch, whose `set_value` commits: that commit is the
    # restore's only one, and the switch and the settle have to be inside it. A
    # settle after it could fail with the library replaced and its accounts
    # unconfirmed.
    _arrive_disabled(db, actor)
    if not _archive_knows_about_confirmation(tables.get("users") or []):
        _settle_restored_accounts(db)

    # After the new settings rows, not before: the archive carries its own
    # value for this key and would otherwise restore an older epoch, which is
    # exactly the state a pre-restore token verifies against.
    _resume_the_count(db, tables.get("settings") or [])
    settings_store.bump_token_epoch(db)

    db.commit()

    # `settings` carries the app's own secrets (`settings_store.SECRET_KEYS`)
    # **sealed**, as `catalogue_credentials` carries its logins and with its cost:
    # the key is never in the archive, so a restore onto a machine without it
    # brings each back unreadable until the recovery phrase is entered. Meanwhile
    # a sender refuses, Google Books reads as not ready and LCP as not
    # configured. An archive written before secrets were sealed, or by a
    # deployment that never had a key, carries them in plaintext: sealed now if
    # this deployment has a key, kept readable until it does otherwise. The
    # owner's rule.
    settings_store.seal_plaintext_secrets(db)

    # Covers last, and only once the database is committed. A cover with no row
    # is orphaned clutter; a row with no cover shows the placeholder. The
    # second is the better failure.
    #
    # The old files are cleared first, so a restore leaves the directory
    # describing the library that was restored rather than that library plus
    # whatever the previous one had. Files are the one thing a row does not
    # carry with it, which is the standing cost of covers living on disk.
    cover_store.clear()

    _restore_covers(archive, renamed)

    # Counted off the directory rather than off the loop, so the number is what
    # is actually there rather than what this function believes it put there.
    # The two agree while nothing removes a file behind the count, which is the
    # property the no sweep writer in `_restore_one_cover` exists to keep.
    restored["covers"] = len(cover_store.files())

    _repair_seeded_tags(db)

    logger.info("Restored a backup: %s", restored, extra=logs.event("backup.restored", restored=restored))
    return restored


def _resume_the_count(db: Session, settings: list[Any]) -> None:
    """Write the restore instant as the statistics epoch where the archive carries none.

    **An archive taken before the tallies existed restores no epoch, while
    counting resumes at once.** Left without one, `tallies.epoch` reads None
    and every month counted after the restore reads as never counted. Added
    to the session, never committed here: the restore commits once.
    """
    key = SettingKey.STATISTICS_EPOCH.value
    if any(isinstance(row, dict) and row.get("key") == key for row in settings):
        return
    db.add(Setting(key=key, value=datetime.now(UTC).replace(tzinfo=None).isoformat()))


def _insert_rows(
    db: Session, tables: dict[str, Any], lines: dict[str, str], archive: zipfile.ZipFile
) -> dict[str, int]:
    """Every table's rows from the archive, inserted into the emptied database,
    with a count per table. A table in `lines` is read from its entry."""
    restored: dict[str, int] = {}
    filed_under: dict[str, Any] = {}
    for name, _model, table in _TABLES:
        if name in lines:
            restored[name] = _insert_lines(db, table, archive, lines[name])
            continue
        rows = tables.get(name) or []
        if name == "catalogue_credentials":
            rows = _without_household_logins(rows)
        if name == "classification_schemes":
            rows = classification_schemes.restorable(rows, tables.get("classifications") or [])
            filed_under = {row["code"]: row.get("filing") for row in rows}
        if rows:
            parsers = _temporal_columns(table)
            _insert_table(db, table, [_parse_row(row, parsers, table, filed_under) for row in rows])
        restored[name] = len(rows)

    restored["book_tags"] = _insert_associations(db, tables)
    return restored


def _insert_table(db: Session, table: Table, parsed: list[dict[str, Any]]) -> None:
    """Insert one table's parsed rows.

    **`collections` names itself** (`moves_to_collection_id`, ticket 869), so
    its move rules are written once every row is in: a New shelf made before
    the shelf it moves to holds a lower id, and its rule would fail the foreign
    key on the way in. The pair goes in together, for
    `ck_collections_moves_together`.

    **`patrons` names itself too** (`guarantor_id`, ticket 885), for the same
    reason: a child registered before their guarantor holds the lower id.
    """
    if table.name == "patrons":
        _insert_patrons(db, table, parsed)
        return
    if table.name != "collections":
        db.execute(table.insert(), parsed)
        return
    rules = [_held_rule(row) for row in parsed]
    db.execute(table.insert(), parsed)
    for row_id, days, destination in rules:
        if destination is not None:
            db.execute(
                update(table)
                .where(table.c.id == row_id)
                .values(moves_after_days=days, moves_to_collection_id=destination)
            )


def _insert_patrons(db: Session, table: Table, parsed: list[dict[str, Any]]) -> None:
    """Every patron without a guarantor, then each guarantor named once all are in."""
    named = [(row["id"], row.pop("guarantor_id", None)) for row in parsed]
    db.execute(table.insert(), parsed)
    for row_id, guarantor_id in named:
        if guarantor_id is not None:
            db.execute(update(table).where(table.c.id == row_id).values(guarantor_id=guarantor_id))


def _held_rule(row: dict[str, Any]) -> tuple[int, int | None, int | None]:
    """A collection row's id and move rule, taken out of the row to write later."""
    return row["id"], row.pop("moves_after_days", None), row.pop("moves_to_collection_id", None)


def _insert_associations(db: Session, tables: dict[str, Any]) -> int:
    """The archive's book to tag links, inserted after every table they point
    into, with their count. An archive carrying none executes no insert."""
    associations = tables.get("book_tags") or []
    if associations:
        db.execute(book_tags.insert(), associations)
    return len(associations)


def _lines_entries(tables: dict[str, Any], archive: zipfile.ZipFile) -> dict[str, str]:
    """Each `_LINES` table the manifest names, to its entry; refused, before
    anything is deleted, where the manifest names another entry or one the
    archive does not hold. A table the manifest omits restores empty."""
    found: dict[str, str] = {}
    for name, entry in _LINES.items():
        if name not in tables:
            continue
        if tables[name] != {"lines": entry} or entry not in archive.namelist():
            raise RestoreError(f"The backup does not hold {name!r} where its manifest says.")
        found[name] = entry
    return found


def _insert_lines(db: Session, table: Table, archive: zipfile.ZipFile, entry: str) -> int:
    """A `_LINES` table's rows from its entry, `_LINES_BATCH` to a statement;
    the count inserted. A refusal part way is the whole restore's, since
    nothing is committed before every table is in."""
    parsers = _temporal_columns(table)
    count = 0
    for batch in itertools.batched(_read_lines(archive, entry), _LINES_BATCH, strict=False):
        db.execute(table.insert(), [_parse_row(row, parsers, table) for row in batch])
        count += len(batch)
    return count


def _read_lines(archive: zipfile.ZipFile, entry: str) -> Iterator[dict[str, Any]]:
    """Each line of `entry` as a row, refused where one is not a JSON object or
    runs past `_LINE_MAX`."""
    with archive.open(entry) as lines:
        while line := _one_line(lines, entry):
            try:
                row: object = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as error:
                raise RestoreError(f"A line of {entry!r} in the backup could not be read.") from error
            if not isinstance(row, dict):
                raise RestoreError(f"A line of {entry!r} in the backup is not a row.")
            yield row


def _one_line(lines: IO[bytes], entry: str) -> bytes:
    """The next line of an entry, or empty at its end."""
    try:
        line = lines.readline(_LINE_MAX + 1)
    except Exception as error:
        # Blind, for the reason at the second arm of `_manifest_bytes`: an
        # entry's decompressor raises types that share no base but this one.
        raise RestoreError(f"{entry!r} in the backup could not be read.") from error
    if len(line) > _LINE_MAX:
        raise RestoreError(f"A line of {entry!r} in the backup runs past {_LINE_MAX} bytes.")
    return line


#: Raise one table's id sequence to at least `:highest`, never lowering it.
_RAISE_A_SEQUENCE = (
    "SELECT setval(pg_get_serial_sequence(:table, :column), GREATEST(:highest, "
    "COALESCE(pg_sequence_last_value(pg_get_serial_sequence(:table, :column)::regclass), 0)))"
)


#: Raise one SQLite `AUTOINCREMENT` table's counter to at least `:highest`.
#: Two statements because `sqlite_sequence` has no unique key to upsert on, and
#: the row is missing where the archive holds none of that table's rows: a
#: library whose every copy was purged still carries its mark.
_RAISE_AN_SQLITE_COUNTER: Final = (
    "INSERT INTO sqlite_sequence (name, seq) SELECT :table, 0 "
    "WHERE NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = :table)",
    "UPDATE sqlite_sequence SET seq = MAX(seq, :highest) WHERE name = :table",
)

#: The manifest key holding, for each marked table (`_marked_tables`), the
#: highest id its counter had issued when the archive was taken.
_HIGHEST_ISSUED: Final = "highest_issued"

#: The tables whose id leaves the server, named rather than found by a column:
#: an id issued again there is an erased row's identity handed to a new one
#: outside. A patron's id is digested into their OpenAthens pseudonym, so the
#: newest patron erased before a backup would otherwise reach OpenAthens, after
#: a restore onto a fresh database, as the next patron registered.
_ID_LEAVES_THE_SERVER: Final = frozenset({"patrons"})

#: The largest id a mark may name: Postgres's `integer`, the narrower engine's
#: id. A mark past it would fail `setval` halfway through the restore. One at
#: it restores and then fails every Postgres insert into the table, and one
#: past `accession.MAX_SERIAL` ends numbering; a row with such an id does both.
_ID_CEILING: Final = 2**31 - 1


#: The last id a table's counter issued, keyed by whether the engine is
#: Postgres; None where it has issued none. SQLite ignores the unused parameter.
_READ_A_COUNTER: Final = {
    True: text("SELECT pg_sequence_last_value(pg_get_serial_sequence(:table, :column)::regclass)"),
    False: text("SELECT seq FROM sqlite_sequence WHERE name = :table"),
}


def _marked_tables() -> Iterator[tuple[str, Table, Column[Any]]]:
    """Each archived table whose id is never issued twice, across a restore
    too, with its id: those whose rows carry an accession number, and those
    in `_ID_LEAVES_THE_SERVER`."""
    for name, _model, table in _TABLES:
        column = table.autoincrement_column
        if column is not None and ("accession" in table.c or name in _ID_LEAVES_THE_SERVER):
            yield name, table, column


def _highest_issued(db: Session) -> dict[str, int]:
    """Each marked table's mark: its counter, or its highest row where that
    is higher. The counter is what remembers a purged copy's or an erased
    patron's id."""
    postgres = db.get_bind().dialect.name == "postgresql"
    marks = {}
    for name, table, column in _marked_tables():
        if (issued := _issued(db, postgres, table, column)) is not None:
            marks[name] = issued
    return marks


def _issued(db: Session, postgres: bool, table: Table, column: Column[Any]) -> int | None:
    """`table`'s counter, or its highest row where that is higher; None for neither."""
    counter = db.execute(_READ_A_COUNTER[postgres], {"table": table.name, "column": column.name}).scalar()
    row = db.execute(select(func.max(column))).scalar()
    return max((value for value in (counter, row) if value is not None), default=None)


def _issued_marks(manifest: dict[str, Any]) -> dict[str, int]:
    """The archive's marks, refused before anything is deleted where one is
    not an id.

    **An archive without them restores**, since one taken before they existed
    must: each counter then goes past the highest restored row and the highest
    serial a restored code carries, and no further. Such an archive predates
    accession numbers, so it gives up only ids: a copy purged before it was
    taken left no trace in it, and after a restore onto a fresh database its id
    may be issued again, but no label was ever printed with it. **A patron is
    not so lucky**: an archive taken with OpenAthens in use and without the
    `patrons` mark lets the newest patron erased before it reach OpenAthens as
    the next one registered. A table missing from the marks is read as 0.
    """
    marks = manifest.get(_HIGHEST_ISSUED, {})
    if not isinstance(marks, dict) or not all(
        type(mark) is int and 0 <= mark <= _ID_CEILING for mark in marks.values()
    ):
        raise RestoreError("The backup's id counters are not the shape a backup writes.")
    return marks


def _raise_the_id_counters(db: Session, marks: dict[str, int]) -> None:
    """Every restored table's id counter above its highest restored row, a
    marked table's above its mark.

    The rows arrive with their ids and no counter, and Postgres moves a sequence
    only when it issues the id, so on a fresh database the next insert into any
    table would take a restored row's id and fail. SQLite needs nothing for that:
    it issues above the highest row, and an `AUTOINCREMENT` table's counter
    follows an explicit id.

    **A numbered table goes past every id its counter had issued, on both
    engines**, because an accession number is unique for life across a restore
    (owner, 2026-11-22). A purged copy's id is above every restored row when it
    was the last one added, and issued again it mints that copy's code for a new
    one: a weeded copy's label would then scan as an unrelated Book. **So does
    a table in `_ID_LEAVES_THE_SERVER`**, where an id issued again hands an
    erased row's identity outside to a new one.
    """
    postgres = db.get_bind().dialect.name == "postgresql"
    if postgres:
        for _name, _model, table in _TABLES:
            _raise_one_id_counter(db, table)
    for name, table, column in _marked_tables():
        _raise_on_either_engine(
            db, postgres, table, column, max(marks.get(name, 0), _highest_carried_serial(db, table))
        )


def _raise_on_either_engine(
    db: Session, postgres: bool, table: Table, column: Column[Any], highest: int
) -> None:
    """Raise `table`'s counter to at least `highest`, never lowering it; 0 leaves it."""
    if not highest:
        return
    if postgres:
        _raise_a_counter_to(db, table, column, highest)
        return
    for statement in _RAISE_AN_SQLITE_COUNTER:
        db.execute(text(statement), {"table": table.name, "highest": highest})


def _highest_carried_serial(db: Session, table: Table) -> int:
    """The highest serial `table`'s restored accession numbers carry, or 0.

    What keeps an archive without marks from reissuing a code a merge carried:
    a merge moves a deleted copy's code onto its keeper, as its label or as its
    existing number, so the code can name an id above every restored row, and
    issued again it names two copies at the desk, or fails the unique index in
    the bulk assign that numbers the new copy.

    Read and checked here rather than taken as `MAX` in SQL: an archive decides
    these values and nothing validates them on the way in, so a malformed one
    would either sort above every real code or fail `int` and refuse the
    restore. The restore already holds every row of the archive in memory.
    """
    carriers = [table.c[name] for name in ("accession", "existing_number") if name in table.c]
    codes = itertools.chain.from_iterable(
        db.execute(select(column).where(column.is_not(None))).scalars() for column in carriers
    )
    end = accession.SERIAL_START + accession.SERIAL_DIGITS
    serials = (int(code[accession.SERIAL_START : end]) for code in codes if accession.is_accession(code))
    return max(serials, default=0)


def _raise_one_id_counter(db: Session, table: Table) -> None:
    """`table`'s id counter above its highest row, where it has a counter."""
    column = table.autoincrement_column
    if column is not None:
        _raise_a_counter_to(db, table, column, db.execute(select(func.max(column))).scalar())


def _raise_a_counter_to(db: Session, table: Table, column: Column[Any], highest: int | None) -> None:
    """Raise it past `highest`; an empty table, with None, keeps its counter."""
    if highest is not None:
        db.execute(text(_RAISE_A_SEQUENCE), {"table": table.name, "column": column.name, "highest": highest})


def _restore_covers(archive: zipfile.ZipFile, renamed: Renamed) -> None:
    """Write every cover the archive carries, under the names `renamed` gives a
    converted archive's, declining and logging the ones that cannot be written
    rather than raising: `restore` calls this after its commit."""
    declined: list[str] = []
    for entry in archive.namelist():
        filename = _safe_cover_name(entry)
        if filename is None:
            continue
        for name in _restored_as(filename, renamed):
            if not _restore_one_cover(archive, entry, name):
                declined.append(name)
    if declined:
        # `%r` on each name, not `%s` on the join. A zip name field holds 64 KB
        # and may contain a newline, so an archive could otherwise write its own
        # lines into this log. `_storable_cover` states the same rule at its own site.
        logger.warning(
            "Declined %d archive entries that are unreadable or not an image this app serves: %s",
            len(declined),
            ", ".join(repr(name[:120]) for name in sorted(declined)[:20]),
            extra=logs.event("archive_covers.declined", count=len(declined)),
        )


def _restored_as(filename: str, renamed: Renamed) -> list[str]:
    """The names one archived cover is written under.

    **A converted archive's file named by an id and absent from `renamed` is
    written under no name**: it named a Book, and under its own name it would
    be the cover of the instance that now holds that number.
    """
    if renamed is None or not _named_by_an_id(filename):
        return [filename]
    return renamed.get(filename, [])


def _readable_cover(archive: zipfile.ZipFile, entry: str) -> bytes | None:
    """`_cover_bytes`, with an entry that fails to read as None."""
    try:
        return _cover_bytes(archive, entry)
    except Exception:  # noqa: BLE001  the breadth is the point, see below
        # **Declined like a write that failed, for the reason below**, and
        # blind for `read_manifest`'s: reading one entry raises eight
        # unrelated types over a damaged archive. A cover whose bytes fail
        # their checksum was a 500 here, with the rows restored and the
        # covers half written. The name is logged with the rest. **The
        # breadth has a cost `read_manifest`'s does not**: `_cover_bytes`
        # also runs this application's own sniff, so a defect there would
        # decline every cover with a warning rather than raise.
        return None


def _restore_one_cover(archive: zipfile.ZipFile, entry: str, filename: str) -> bool:
    """One archive entry written as the cover `filename`. False where it was
    declined: unreadable, not an image this app serves, or refused on write."""
    body = _readable_cover(archive, entry)
    if body is None:
        return False
    try:
        # `cover_store.restore`, which is the one writer that does not sweep
        # the other formats of a base, and the difference is a cover
        # somebody can see. It is picked here by handing over a filename
        # rather than an instance id, so a caller cannot reach the sweeping
        # writer from the cover loop by a one word edit; that function carries
        # the whole reasoning, the lowercasing included.
        cover_store.restore(filename, body)
    except OSError, ValueError:
        # **Declined, never raised.** The cover loop runs after `db.commit()` and
        # after the directory was emptied, so anything escaping here is a
        # 500 on a library whose rows are restored and whose covers are
        # gone: the state this function promises not to produce. A zip entry
        # may name a file with a NUL byte in it or one longer than the
        # filesystem allows, and neither is `RestoreError`; a full disk part
        # way through the loop is the same shape and the same answer.
        return False
    return True


def _repair_seeded_tags(db: Session) -> None:
    """Put the seeded flag and the key back on the curated tags.

    The two columns whose default is wrong for a restored row, and both fail
    silently. An archive taken before `tags.is_predefined` existed carries no
    value for it, so every tag comes back as `False`, which makes the built-in
    vocabulary deletable and duplicates it at the next boot when `seed_tags()`
    finds the names missing its flag. An archive taken before `tags.key`
    existed comes back with every key null, and a null key is how a renamed tag
    is recorded, so the whole curated vocabulary would read as invented and a
    German library would silently be back in English.

    **The rule for the key is the migration's rule**, and it has to be: keyed
    where the name matches the English seed name exactly, and left null
    otherwise, so restoring an archive cannot put the seeded word back over one
    a household renamed. Neither column is read from the archive at all: the
    flag is overwritten here, and `_parse_row` blanks the key on the way in so
    that a hand-edited one cannot collide with the index before this runs.

    **The cost of that, said rather than left to be discovered.** A key this
    version has never heard of does not survive a restore: the name it belongs
    to is not in this `PREDEFINED_TAGS`, so the row is repaired to null and
    stays null, because `seed_tags()` only ever writes a key on a row it
    inserts. So a backup from a newer image restores into an older one with
    that tag shown as typed, permanently, which is what `is_predefined` has
    always done with a tag added after the image was built. `known_key` is
    about a key already in the database being **read**; this is the write path
    and it is stricter.

    **`collections.name_folded` is derived on the way in instead**, because it
    is NOT NULL: an archive predating it would not restore at all rather than
    restore wrongly, and the fold is computable from the row itself.
    `is_predefined` and the key are not, `PREDEFINED_TAGS` being a list only
    the app has, so they are repaired here after every row is in.

    `PREDEFINED_TAGS` is imported here rather than at module scope because
    `main` imports the routers, which import this module.
    """
    from main import PREDEFINED_TAGS

    keys_by_name = {name: key for key, name, _category in PREDEFINED_TAGS}
    changed = 0
    for tag in db.query(Tag).all():
        # **One pass, and that it is safe rests on `_parse_row` blanking the
        # key.** `uq_tags_key` is unique, so a key moving from one row to
        # another would need the old holder cleared in an earlier statement,
        # and the order SQLAlchemy flushes these in is not the order of this
        # loop. No key can move here: every row arrives null, `tags.name` is
        # unique, and `PREDEFINED_TAGS` maps 105 distinct names onto 105
        # distinct keys, so this writes each key at most once. Delete
        # `_blank_tag_key` and this becomes an `IntegrityError` on a restore.
        seeded_key = keys_by_name.get(tag.name)
        should_be = seeded_key is not None
        if tag.is_predefined != should_be or tag.key != seeded_key:
            tag.is_predefined = should_be
            tag.key = seeded_key
            changed += 1
    if changed:
        db.commit()
        logger.info(
            "Repaired the seeded flag and key on %d tags after a restore",
            changed,
            extra=logs.event("seeded_tags.repaired", count=changed),
        )
