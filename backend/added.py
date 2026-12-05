"""The catalogues an admin typed, and how they reach a request's plan.

**A typed catalogue is a `catalogue_targets` row with `is_seeded = 0`**, keyed by a
`targets.AddedCatalogue`, so its target goes out through `fetch.Door.TYPED`: the door
for a host chosen at runtime rather than shipped in the build. It answers ISBN
lookups only, at the tail of a lookup after the registry picks, and never in the
leading tier, a title search or a narrowed lookup.

**Checked three times, each for what that moment can know.** `add` and enabling
build the `targets.Target`, run `metadata.resolve`, check the address as text and
resolve it once through the typed door, refusing it unless every answer is public
(owner, Q218: a restored row arrives disabled, so enabling it is where its checks
rerun). `with_added` rebuilds each enabled row and checks its text again on every
request, skipping and logging one that fails. The transport resolves and classifies
again on every request, which is the check a rebinding name meets.

`with_added` is the one way a typed row reaches a request, and `catalogue_access` its
one caller. Off unless `config.typed_catalogues_allowed` and library mode are both on;
the rows stay in the table either way.
"""

import asyncio
import logging
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Final

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

import config
import fetch
import logs
import metadata
import roster_log
import settings_store
import sources
import targets
import z3950
from decoders import Reader
from enums import ADDED_KEY, RecordCharset, RecordOrigin, RosterAction, Transport
from models import TARGET_LABEL_MAX, CatalogueTarget, User

logger = logging.getLogger(__name__)


class Refusal(StrEnum):
    """Why a typed catalogue was refused. The values are what a client is told, as `code`.

    The first five are `fetch.AddressFault`'s, the address read as text.
    """

    UNPARSEABLE = fetch.AddressFault.UNPARSEABLE.value
    SCHEME = fetch.AddressFault.SCHEME.value
    CREDENTIALS = fetch.AddressFault.CREDENTIALS.value
    QUERY = fetch.AddressFault.QUERY.value
    PORT = fetch.AddressFault.PORT.value
    #: A Z39.50 catalogue, until `z3950.TYPED_LITERALS_MEASURED` (owner, Q217).
    Z3950_UNMEASURED = "z3950_unmeasured"
    #: The name answered, at no address the typed door opens.
    NOT_PUBLIC = "not_public"
    #: Nobody answered for the name.
    UNRESOLVABLE = "unresolvable"
    #: A field or a combination of fields no target may carry; the message says which.
    ROW = "row"


#: What an admin is told for each refusal but `ROW`, whose message is the row's own.
_SAID: Final[Mapping[Refusal, str]] = {
    Refusal.UNPARSEABLE: "That address does not parse as one host.",
    Refusal.SCHEME: "A catalogue address starts with http:// or https://.",
    Refusal.CREDENTIALS: "A catalogue address carries no user name or password.",
    Refusal.QUERY: "A catalogue address carries no query or fragment; the index says what to ask.",
    Refusal.PORT: "That port is not one this server connects to: 80, 443, 210, or 1024 and above.",
    Refusal.Z3950_UNMEASURED: "A typed Z39.50 catalogue is not offered by this build yet.",
    Refusal.NOT_PUBLIC: "That host answers at no public internet address.",
    Refusal.UNRESOLVABLE: "Nobody answers for that host name.",
}


class Refused(ValueError):
    """A typed catalogue this module will not add or enable, and why (`code`)."""

    def __init__(self, code: Refusal, message: str | None = None) -> None:
        super().__init__(message or _SAID[code])
        self.code = code


@dataclass(frozen=True)
class TypedTarget:
    """What an admin chooses about a catalogue they add.

    Everything else is fixed for every typed catalogue, which is the point: rank 0,
    no remit, an ISBN lookup only, the identity check required, no credential, and
    the query parameter and PQF use attribute derived from the query language.
    A Z39.50 catalogue is asked in PQF whatever `query_language` says.
    """

    label: str
    base_url: str
    transport: Transport
    reader: Reader
    timeout_seconds: float
    lookup_records: int = 1
    retries_as_isbn10: bool = False
    sru_version: str = ""
    query_language: targets.QueryLanguage | None = None
    record_schema: str = ""
    isbn_index: str = ""
    record_charset: RecordCharset | None = None


#: The SRU parameter each query language travels in.
_PARAMETER: Final[Mapping[targets.QueryLanguage, str]] = {
    targets.QueryLanguage.CQL: "query",
    targets.QueryLanguage.PQF: "x-pquery",
}

#: The PQF use attribute for "the ISBN", the only one `targets` names.
_ISBN_ATTRIBUTE: Final = 7


async def add(
    db: Session, actor: User, typed: TypedTarget, *, resolver: fetch.Resolver | None = None
) -> targets.AddedCatalogue:
    """Add `typed` as a new, enabled typed catalogue, record it and commit; its new key.

    Raises `Refused` and writes nothing when any check fails. `resolver` is for a
    test; left out, the typed door asks `fetch.system_resolver`.
    """
    key = _fresh_key(db)
    _check_label(typed.label)
    target = _built(lambda: _target(key, typed))
    await _check_address(target, resolver)
    row = CatalogueTarget(
        source=key.value,
        **_row_fields(target),
        is_seeded=False,
        label=typed.label,
        added_at=datetime.now(UTC).replace(tzinfo=None),
        enabled=True,
    )
    db.add(row)
    roster_log.record(
        db, actor=actor, action=RosterAction.ADDED, subject=key.value, before=None, after=_snapshot(row)
    )
    db.commit()
    return key


async def set_enabled(
    db: Session,
    actor: User,
    key: targets.AddedCatalogue,
    enabled: bool,
    *,
    resolver: fetch.Resolver | None = None,
) -> None:
    """Switch a typed catalogue on or off, record it and commit.

    **Switching on reruns every check `add` ran**, so a row restored from an archive,
    which arrives switched off, is checked before it is asked anything. Raises
    `LookupError` for no such typed catalogue and `Refused` when a check fails,
    changing nothing then.
    """
    row = _row(db, key)
    if enabled:
        await _check_address(_built(lambda: _target_of(row)), resolver)
    before = _snapshot(row)
    row.enabled = enabled
    action = RosterAction.ENABLED if enabled else RosterAction.DISABLED
    roster_log.record(db, actor=actor, action=action, subject=key.value, before=before, after=_snapshot(row))
    db.commit()


def remove(db: Session, actor: User, key: targets.AddedCatalogue) -> None:
    """Delete a typed catalogue, recording its fields, and commit. `LookupError` when there is none."""
    row = _row(db, key)
    before = _snapshot(row)
    db.delete(row)
    roster_log.record(
        db, actor=actor, action=RosterAction.REMOVED, subject=key.value, before=before, after=None
    )
    db.commit()


def named(db: Session, origin: RecordOrigin, key: str | None) -> str | None:
    """`key` where `origin` is a typed catalogue's and a typed catalogue holds it, else None.

    What a create stores in `instances.record_typed_catalogue` from a key the
    client posted back (owner, Q219). Believed at the trust of the origin beside
    it, but never stored dangling: a key removed since the lookup, a seeded
    source's, or one beside another origin files as null, which reads as a
    typed catalogue since removed or as no typed catalogue at all. The key's
    shape is enough to know a held row is typed: `ck_catalogue_targets_kind`.
    """
    if origin is not RecordOrigin.TYPED_CATALOGUE or key is None or not ADDED_KEY.fullmatch(key):
        return None
    return key if db.get(CatalogueTarget, key) is not None else None


def listed(db: Session) -> list[CatalogueTarget]:
    """Every typed catalogue, enabled or not, oldest first."""
    typed = (
        select(CatalogueTarget)
        .where(CatalogueTarget.is_seeded.is_(False))
        .order_by(CatalogueTarget.added_at, CatalogueTarget.source)
    )
    return list(db.scalars(typed))


def with_added(db: Session, plan: sources.Plan) -> sources.Plan:
    """`plan` with this library's enabled typed catalogues in `sources.Plan.added`, oldest first.

    **A row that no longer builds is skipped and logged, never raised**: a restore
    writes rows through Core, past every Python check, and one bad row must not
    stop every lookup. The text checks run again here; resolution is the
    transport's, on every request.
    """
    if not config.typed_catalogues_allowed() or not settings_store.library_mode(db):
        return plan
    enabled = [row for row in listed(db) if row.enabled]
    return replace(plan, added=tuple(target for target in map(_loaded, enabled) if target is not None))


def _loaded(row: CatalogueTarget) -> targets.Target | None:
    """`row` as a target a request may ask, or None with a warning."""
    try:
        target = _built(lambda: _target_of(row))
        _check_text(target)
    except Refused as unreadable:
        logger.warning(
            "Skipped the typed catalogue %s: %s",
            row.source,
            unreadable,
            extra=logs.event("typed_catalogue.skipped", source=row.source, code=unreadable.code),
        )
        return None
    return target


def _row(db: Session, key: targets.AddedCatalogue) -> CatalogueTarget:
    row = db.get(CatalogueTarget, key.value)
    if row is None or row.is_seeded:
        raise LookupError(f"no typed catalogue {key}")
    return row


def _fresh_key(db: Session) -> targets.AddedCatalogue:
    """A key no row holds. Eight hex digits, so a collision is rare and simply drawn again."""
    while True:
        key = targets.AddedCatalogue(f"added_{secrets.token_hex(4)}")
        if db.get(CatalogueTarget, key.value) is None:
            return key


def _check_label(label: str) -> None:
    """Refuse a label the table would refuse: blank, too long, or holding a control character."""
    if not label.strip() or len(label) > TARGET_LABEL_MAX or not label.isprintable():
        raise Refused(Refusal.ROW, f"A label is 1 to {TARGET_LABEL_MAX} printable characters.")


def _built(build: Callable[[], targets.Target]) -> targets.Target:
    """The target `build` returns, checked by `metadata.resolve`; any `ValueError` is `Refused` `ROW`."""
    try:
        target = build()
        metadata.resolve(target)
    except ValueError as wrong:
        raise Refused(Refusal.ROW, str(wrong)) from wrong
    return target


def _target(key: targets.AddedCatalogue, typed: TypedTarget) -> targets.Target:
    """`typed` as a target, with every field an admin does not choose fixed."""
    is_sru = typed.transport is Transport.SRU
    language = typed.query_language if is_sru else targets.QueryLanguage.PQF
    return targets.Target(
        source=key,
        rank=0,
        transport=typed.transport,
        base_url=typed.base_url,
        reader=typed.reader,
        answers_lookup=True,
        answers_search=False,
        metered=False,
        needs_key=False,
        serves_groups=frozenset(),
        sru_version=typed.sru_version,
        query_parameter=_PARAMETER.get(language, "") if is_sru and language else "",
        query_language=language,
        record_schema=typed.record_schema,
        record_charset=typed.record_charset,
        isbn_index=typed.isbn_index,
        isbn_attribute=_ISBN_ATTRIBUTE if language is targets.QueryLanguage.PQF else None,
        lookup_records=typed.lookup_records,
        retries_as_isbn10=typed.retries_as_isbn10,
        timeout_seconds=typed.timeout_seconds,
    )


def _target_of(row: CatalogueTarget) -> targets.Target:
    """A stored typed row as a target, every column read as stored so `Target` judges all of it."""
    return targets.Target(
        source=targets.AddedCatalogue(row.source),
        rank=row.rank,
        transport=Transport(row.transport),
        base_url=row.base_url,
        reader=Reader(row.reader),
        answers_lookup=row.answers_lookup,
        answers_search=row.answers_search,
        metered=row.metered,
        needs_key=row.needs_key,
        serves_groups=frozenset(),
        sru_version=row.sru_version,
        query_parameter=row.query_parameter,
        query_language=_member(targets.QueryLanguage, row.query_language),
        record_schema=row.record_schema,
        record_charset=_member(RecordCharset, row.record_charset),
        isbn_index=row.isbn_index,
        isbn_attribute=row.isbn_attribute,
        title_index=row.title_index,
        title_query_shape=_member(targets.TitleQuery, row.title_query_shape),
        lookup_records=row.lookup_records,
        retries_as_isbn10=row.retries_as_isbn10,
        search_multiplier=row.search_multiplier,
        search_cap=row.search_cap,
        refuses_component_parts=row.refuses_component_parts,
        requires_isbn_claim=row.requires_isbn_claim,
        reads_author_identifiers=row.reads_author_identifiers,
        timeout_seconds=row.timeout_seconds,
    )


def _member[E: StrEnum](kind: type[E], value: str | None) -> E | None:
    return None if value is None else kind(value)


def _row_fields(target: targets.Target) -> dict[str, Any]:
    """The columns a target writes. `main.seed_catalogue_targets` spells the same map for a seeded row."""
    return {
        "rank": target.rank,
        "transport": target.transport.value,
        "base_url": target.base_url,
        "reader": target.reader.value,
        "answers_lookup": target.answers_lookup,
        "answers_search": target.answers_search,
        "metered": target.metered,
        "needs_key": target.needs_key,
        "sru_version": target.sru_version,
        "query_parameter": target.query_parameter,
        "query_language": target.query_language,
        "record_schema": target.record_schema,
        "record_charset": target.record_charset,
        "isbn_index": target.isbn_index,
        "isbn_attribute": target.isbn_attribute,
        "title_index": target.title_index,
        "title_query_shape": target.title_query_shape,
        "lookup_records": target.lookup_records,
        "retries_as_isbn10": target.retries_as_isbn10,
        "search_multiplier": target.search_multiplier,
        "search_cap": target.search_cap,
        "refuses_component_parts": target.refuses_component_parts,
        "requires_isbn_claim": target.requires_isbn_claim,
        "reads_author_identifiers": target.reads_author_identifiers,
        "timeout_seconds": target.timeout_seconds,
    }


def _snapshot(row: CatalogueTarget) -> dict[str, Any]:
    """Every column of `row`, as the history records one side of a change."""
    return {column.key: getattr(row, column.key) for column in CatalogueTarget.__table__.columns}


def _check_text(target: targets.Target) -> None:
    """The checks that read the address alone. Raises `Refused`."""
    if target.transport is Transport.Z3950:
        if not z3950.TYPED_LITERALS_MEASURED:
            raise Refused(Refusal.Z3950_UNMEASURED)
        if not fetch.typed_port(target.z3950_target.port):
            raise Refused(Refusal.PORT)
        return
    fault = fetch.typed_address(target.base_url)
    if fault is not None:
        raise Refused(Refusal(fault.value))


async def _check_address(target: targets.Target, resolver: fetch.Resolver | None) -> None:
    """`_check_text`, then the name resolved once through the typed door. Raises `Refused`.

    **`AddressRefused` before `httpx.HTTPError`, and the order is the meaning**: the
    first is a subclass of the second, and says the name answered at an address
    the door refuses, where the second says nobody answered.

    **Bounded by `fetch.TIMEOUT_SECONDS`**, because the typed name picks the
    nameserver that answers for it, and one that never answers would hold the
    admin's request and an executor thread for as long as the system resolver's
    own retries last. A lookup that runs out is a name nobody answered for.
    """
    _check_text(target)
    host, port = _where(target)
    try:
        async with asyncio.timeout(fetch.TIMEOUT_SECONDS):
            await fetch.admit(fetch.Door.TYPED, resolver=resolver).literal(host, port)
    except fetch.AddressRefused as refused:
        raise Refused(Refusal.NOT_PUBLIC) from refused
    except (httpx.HTTPError, TimeoutError) as unanswered:
        raise Refused(Refusal.UNRESOLVABLE) from unanswered


def _where(target: targets.Target) -> tuple[str, int]:
    """The host and port a request to `target` connects to, the scheme's port where none is written.

    **`raw_host`, the name as it goes on the wire, and never `host`**, which httpx
    decodes to unicode: `getaddrinfo` encodes that again with IDNA 2003, which maps
    `xn--fa-hia.de`, a name spelt with a sharp s, to `fass.de`, so the write time check would judge
    another domain from the one `fetch.PinnedTransport` resolves at runtime.
    """
    if target.transport is Transport.Z3950:
        address = target.z3950_target
        return address.host, address.port
    url = httpx.URL(target.base_url)
    return url.raw_host.decode("ascii"), url.port or (443 if url.scheme == "https" else 80)
