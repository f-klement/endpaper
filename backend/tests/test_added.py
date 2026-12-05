"""Typed catalogues: adding one, switching it, removing it, and how one reaches a plan.

No test here resolves a real name: each hands `added` a resolver double, or an
address that is a literal and so reaches no resolver at all.
"""

import asyncio
from collections.abc import Sequence

import pytest
from sqlalchemy import select, update

import added
import fetch
import sources
import targets
import z3950
from decoders import Reader
from enums import RecordCharset, RecordOrigin, RosterAction, SettingKey, Transport
from models import Book, CatalogueRosterEvent, CatalogueTarget, User
from settings_store import set_value

#: A public address, what the resolver double answers for a host that passes.
PUBLIC = "93.184.216.34"


class Resolver:
    """Answers every name with `answer`, or raises `OSError` for a name nobody answers for."""

    def __init__(self, *answer: str) -> None:
        self.answer = answer
        self.asked: list[tuple[str, int]] = []

    async def __call__(self, host: str, port: int) -> Sequence[str]:
        self.asked.append((host, port))
        if not self.answer:
            raise OSError("no such name")
        return self.answer


def typed(**changed: object) -> added.TypedTarget:
    fields: dict[str, object] = {
        "label": "A regional union catalogue",
        "base_url": "https://catalogue.example/sru",
        "transport": Transport.SRU,
        "reader": Reader.MARC_PLAIN,
        "timeout_seconds": 5.0,
        "sru_version": "1.2",
        "query_language": targets.QueryLanguage.CQL,
        "record_schema": "marcxml",
        "isbn_index": "bath.isbn",
    }
    return added.TypedTarget(**(fields | changed))  # type: ignore[arg-type]


@pytest.fixture
def actor(db, admin) -> User:
    user = db.get(User, admin["user"]["id"])
    assert user is not None
    return user


@pytest.fixture
def offered(db, monkeypatch) -> None:
    monkeypatch.setenv("ALLOW_TYPED_CATALOGUES", "true")
    set_value(db, SettingKey.LIBRARY_MODE, "true")


def events(db) -> list[tuple[RosterAction, str | None]]:
    rows = db.scalars(select(CatalogueRosterEvent).order_by(CatalogueRosterEvent.id))
    return [(row.action, row.subject) for row in rows]


async def an_added(db, actor, **changed: object) -> targets.AddedCatalogue:
    return await added.add(db, actor, typed(**changed), resolver=Resolver(PUBLIC))


class TestAdd:
    async def test_a_public_catalogue_is_stored_enabled_typed_and_recorded(self, db, actor):
        key = await an_added(db, actor)

        row = db.get(CatalogueTarget, key.value)
        assert (row.is_seeded, row.enabled, row.label, row.query_parameter) == (
            False,
            True,
            "A regional union catalogue",
            "query",
        )
        assert events(db) == [(RosterAction.ADDED, key.value)]

    async def test_the_host_is_resolved_on_its_scheme_port(self, db, actor):
        resolver = Resolver(PUBLIC)

        await added.add(db, actor, typed(), resolver=resolver)

        assert resolver.asked == [("catalogue.example", 443)]

    async def test_a_punycode_host_is_resolved_as_written_and_not_decoded(self, db, actor):
        resolver = Resolver(PUBLIC)

        await added.add(db, actor, typed(base_url="http://xn--fa-hia.de/sru"), resolver=resolver)

        assert resolver.asked == [("xn--fa-hia.de", 80)]

    async def test_a_host_no_lookup_can_encode_is_refused_as_unresolvable(self, db, actor):
        async def unencodable(host: str, port: int) -> Sequence[str]:
            # What `getaddrinfo` raises for an empty label, before any query.
            raise UnicodeError("encoding with 'idna' codec failed (UnicodeError: label empty or too long)")

        with pytest.raises(added.Refused) as refused:
            await added.add(db, actor, typed(base_url="http://a..b/sru"), resolver=unencodable)

        assert refused.value.code is added.Refusal.UNRESOLVABLE

    async def test_a_lookup_that_never_answers_is_refused_as_unresolvable(self, db, actor, monkeypatch):
        monkeypatch.setattr(fetch, "TIMEOUT_SECONDS", 0.05)

        async def silent(host: str, port: int) -> Sequence[str]:
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

        with pytest.raises(added.Refused) as refused:
            await added.add(db, actor, typed(), resolver=silent)

        assert refused.value.code is added.Refusal.UNRESOLVABLE

    @pytest.mark.parametrize(
        ("base_url", "answer", "code"),
        [
            ("ftp://catalogue.example/sru", (PUBLIC,), added.Refusal.SCHEME),
            ("https://someone@catalogue.example/sru", (PUBLIC,), added.Refusal.CREDENTIALS),
            ("https://catalogue.example/sru?query=x", (PUBLIC,), added.Refusal.QUERY),
            ("https://catalogue.example:25/sru", (PUBLIC,), added.Refusal.PORT),
            ("https://catalogue example/sru", (PUBLIC,), added.Refusal.UNPARSEABLE),
            ("https://catalogue.example/sru", ("10.0.0.1",), added.Refusal.NOT_PUBLIC),
            ("https://catalogue.example/sru", (PUBLIC, "169.254.169.254"), added.Refusal.NOT_PUBLIC),
            ("https://catalogue.example/sru", (), added.Refusal.UNRESOLVABLE),
            ("http://10.0.0.1/sru", (PUBLIC,), added.Refusal.NOT_PUBLIC),
        ],
        ids=["scheme", "userinfo", "query", "port", "space", "private", "mixed", "no-answer", "literal"],
    )
    async def test_an_address_the_door_refuses_is_refused_with_its_code(
        self, db, actor, base_url, answer, code
    ):
        with pytest.raises(added.Refused) as refused:
            await added.add(db, actor, typed(base_url=base_url), resolver=Resolver(*answer))

        assert refused.value.code is code

    async def test_a_reader_that_reads_no_lookup_is_refused_as_a_row(self, db, actor):
        with pytest.raises(added.Refused) as refused:
            await an_added(db, actor, reader=Reader.DUBLIN_CORE)

        assert refused.value.code is added.Refusal.ROW

    async def test_a_label_with_a_control_character_is_refused_as_a_row(self, db, actor):
        with pytest.raises(added.Refused) as refused:
            await an_added(db, actor, label="Union\x00catalogue")

        assert refused.value.code is added.Refusal.ROW

    async def test_a_z3950_catalogue_is_refused_until_the_literal_probe_is_measured(self, db, actor):
        assert z3950.TYPED_LITERALS_MEASURED is False
        z3950_fields = {
            "transport": Transport.Z3950,
            "base_url": "z3950://catalogue.example:210/books",
            "reader": Reader.MARC_PLAIN,
            "sru_version": "",
            "query_language": None,
            "record_schema": "marc21",
            "isbn_index": "",
            "record_charset": RecordCharset.UTF8,
        }

        with pytest.raises(added.Refused) as refused:
            await an_added(db, actor, **z3950_fields)

        assert refused.value.code is added.Refusal.Z3950_UNMEASURED

    async def test_a_refused_catalogue_writes_no_row_and_no_record(self, db, actor):
        with pytest.raises(added.Refused):
            await added.add(db, actor, typed(), resolver=Resolver("10.0.0.1"))

        assert added.listed(db) == []
        assert events(db) == []


class TestSetEnabled:
    async def test_switching_off_is_recorded(self, db, actor):
        key = await an_added(db, actor)

        await added.set_enabled(db, actor, key, False)

        assert db.get(CatalogueTarget, key.value).enabled is False
        assert events(db)[-1] == (RosterAction.DISABLED, key.value)

    async def test_switching_on_again_reruns_the_address_checks(self, db, actor):
        key = await an_added(db, actor)
        await added.set_enabled(db, actor, key, False)

        with pytest.raises(added.Refused) as refused:
            await added.set_enabled(db, actor, key, True, resolver=Resolver("10.0.0.1"))

        assert refused.value.code is added.Refusal.NOT_PUBLIC
        db.expire_all()
        assert db.get(CatalogueTarget, key.value).enabled is False
        assert events(db)[-1] == (RosterAction.DISABLED, key.value)

    async def test_switching_on_a_row_that_passes_is_recorded(self, db, actor):
        key = await an_added(db, actor)
        await added.set_enabled(db, actor, key, False)

        await added.set_enabled(db, actor, key, True, resolver=Resolver(PUBLIC))

        assert db.get(CatalogueTarget, key.value).enabled is True
        assert events(db)[-1] == (RosterAction.ENABLED, key.value)

    async def test_a_key_with_no_row_is_a_lookup_error(self, db, actor):
        with pytest.raises(LookupError, match="added_00000000"):
            await added.set_enabled(db, actor, targets.AddedCatalogue("added_00000000"), False)


class TestRemove:
    async def test_removing_deletes_the_row_and_records_its_fields(self, db, actor):
        key = await an_added(db, actor)

        added.remove(db, actor, key)

        assert db.get(CatalogueTarget, key.value) is None
        last = db.scalars(select(CatalogueRosterEvent).order_by(CatalogueRosterEvent.id.desc())).first()
        assert (last.action, last.subject, last.after_json) == (RosterAction.REMOVED, key.value, None)
        assert '"base_url": "https://catalogue.example/sru"' in last.before_json

    async def test_removing_keeps_a_record_from_it_and_forgets_which_it_was(self, db, actor):
        key = await an_added(db, actor)
        book = Book(
            title="Dune", record_origin=RecordOrigin.TYPED_CATALOGUE, record_typed_catalogue=key.value
        )
        db.add(book)
        db.commit()

        added.remove(db, actor, key)
        db.expire_all()

        assert (book.record_origin, book.record_typed_catalogue) == (RecordOrigin.TYPED_CATALOGUE, None)


class TestNamed:
    async def test_a_held_typed_catalogue_beside_its_origin_is_kept(self, db, actor):
        key = await an_added(db, actor)

        assert added.named(db, RecordOrigin.TYPED_CATALOGUE, key.value) == key.value

    async def test_a_key_beside_another_origin_is_dropped(self, db, actor):
        key = await an_added(db, actor)

        assert added.named(db, RecordOrigin.DNB, key.value) is None

    async def test_a_removed_catalogue_is_dropped(self, db, actor):
        key = await an_added(db, actor)
        added.remove(db, actor, key)

        assert added.named(db, RecordOrigin.TYPED_CATALOGUE, key.value) is None

    def test_a_shipped_source_is_dropped(self, db):
        assert added.named(db, RecordOrigin.TYPED_CATALOGUE, "dnb") is None


def plan_keys(plan: sources.Plan) -> list[str]:
    return [str(target.source) for target in plan.added]


class TestWithAdded:
    @pytest.mark.usefixtures("offered")
    async def test_an_enabled_row_reaches_the_plan_and_a_disabled_one_does_not(self, db, actor):
        first = await an_added(db, actor)
        second = await an_added(db, actor)
        await added.set_enabled(db, actor, second, False)

        assert plan_keys(added.with_added(db, sources.DEFAULT_PLAN)) == [first.value]

    @pytest.mark.usefixtures("offered")
    async def test_the_plan_target_goes_through_the_typed_door(self, db, actor):
        await an_added(db, actor)

        (target,) = added.with_added(db, sources.DEFAULT_PLAN).added

        assert target.door is fetch.Door.TYPED

    async def test_nothing_is_added_while_the_flag_is_off(self, db, actor, monkeypatch):
        await an_added(db, actor)
        set_value(db, SettingKey.LIBRARY_MODE, "true")
        monkeypatch.delenv("ALLOW_TYPED_CATALOGUES", raising=False)

        assert added.with_added(db, sources.DEFAULT_PLAN) is sources.DEFAULT_PLAN

    async def test_nothing_is_added_outside_library_mode(self, db, actor, monkeypatch):
        await an_added(db, actor)
        monkeypatch.setenv("ALLOW_TYPED_CATALOGUES", "true")
        set_value(db, SettingKey.LIBRARY_MODE, "false")

        assert added.with_added(db, sources.DEFAULT_PLAN) is sources.DEFAULT_PLAN

    @pytest.mark.usefixtures("offered")
    async def test_a_stored_row_that_no_longer_builds_is_skipped(self, db, actor, caplog):
        broken = await an_added(db, actor)
        kept = await an_added(db, actor)
        db.execute(
            update(CatalogueTarget).where(CatalogueTarget.source == broken.value).values(reader="gone")
        )
        db.commit()

        assert plan_keys(added.with_added(db, sources.DEFAULT_PLAN)) == [kept.value]
        assert broken.value in caplog.text

    @pytest.mark.usefixtures("offered")
    async def test_a_stored_address_the_text_check_refuses_is_skipped(self, db, actor):
        broken = await an_added(db, actor)
        db.execute(
            update(CatalogueTarget)
            .where(CatalogueTarget.source == broken.value)
            .values(base_url="https://someone@catalogue.example/sru")
        )
        db.commit()

        assert added.with_added(db, sources.DEFAULT_PLAN).added == ()
