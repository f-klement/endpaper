"""A record set load, applied in steps: what each kind keeps, withdraws and refuses."""

import errno
import io
import os
from pathlib import Path

import pytest

import iso2709
import marc
import record_sets
from enums import OwnershipStatus, RecordSetLoadKind, SettingKey
from models import Book, RecordSet, RecordSetLoad
from record_sets import InFolder, Refused, Upload
from settings_store import set_value
from tests.test_iso2709 import record as iso_record

NS = marc.NAMESPACE


def a_record(key: str | None, title: str = "A Title", *, url: str | None = None, status: str = "n") -> str:
    """One MARCXML record: its `001`, its title, an optional `856`, and leader/05."""
    control = f'<controlfield tag="001">{key}</controlfield>' if key is not None else ""
    link = (
        f'<datafield tag="856" ind1="4" ind2="0"><subfield code="u">{url}</subfield></datafield>'
        if url
        else ""
    )
    return (
        f"<record><leader>00000{status}am a22000003  4500</leader>{control}"
        f'<datafield tag="245" ind1="0" ind2="0"><subfield code="a">{title}</subfield></datafield>'
        f"{link}</record>"
    )


def a_set_file(*records: str) -> bytes:
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><collection xmlns="{NS}">{"".join(records)}</collection>'
    ).encode()


@pytest.fixture
def vendor(db) -> RecordSet:
    set_value(db, SettingKey.LIBRARY_MODE, "true")
    record_set = RecordSet(name="Ebook Central")
    db.add(record_set)
    db.commit()
    return record_set


@pytest.fixture
def viewer(admin) -> int:
    return admin["user"]["id"]


@pytest.fixture
def folder(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("RECORD_SET_DIR", str(tmp_path))
    return tmp_path.resolve()


def load(db, viewer, vendor, content: bytes, kind=RecordSetLoadKind.FULL) -> record_sets.Step:
    return record_sets.start(db, viewer, vendor, kind, None, Upload("set.xml", _stream(content)))


def _stream(content: bytes) -> io.BytesIO:
    return io.BytesIO(content)


def live(db, vendor) -> dict[str, str]:
    """The set's Books on the shelf, key to title."""
    rows = db.query(Book).filter(Book.record_set_id == vendor.id, Book.deleted_at.is_(None)).all()
    db.expire_all()
    return {book.record_set_key: book.title for book in rows}


def trashed(db, vendor) -> set[str]:
    rows = db.query(Book).filter(Book.record_set_id == vendor.id, Book.deleted_at.is_not(None)).all()
    return {book.record_set_key for book in rows}


def counts(step: record_sets.Step) -> tuple[int, int, int, int]:
    return (step.load.added, step.load.updated, step.load.withdrawn, step.load.refused)


@pytest.fixture
def one_record_steps(monkeypatch) -> None:
    """Every step applies one record and stops: its budget is spent before it starts."""
    monkeypatch.setattr(record_sets, "CHUNK_RECORDS", 1)
    monkeypatch.setattr(record_sets, "STEP_SECONDS", 0)


class TestAFullLoad:
    def test_creates_licensed_public_books_nobody_added(self, db, viewer, vendor):
        step = load(db, viewer, vendor, a_set_file(a_record("e1", "Stoner")))

        book = db.query(Book).one()
        assert (book.ownership, book.is_private, book.added_by_user_id) == (
            OwnershipStatus.LICENSED,
            False,
            None,
        )
        assert (counts(step), step.truncated, step.load.finished_at is not None) == (
            (1, 0, 0, 0),
            False,
            True,
        )

    def test_run_twice_changes_nothing_the_second_time(self, db, viewer, vendor):
        content = a_set_file(
            a_record("e1", "Stoner", url="https://e.example.org/1"), a_record("e2", "Augustus")
        )
        load(db, viewer, vendor, content)
        before = {book.id: book.oai_datestamp for book in db.query(Book)}
        db.expire_all()

        step = load(db, viewer, vendor, content)

        assert counts(step) == (0, 0, 0, 0)
        assert {book.id: book.oai_datestamp for book in db.query(Book)} == before

    def test_withdraws_what_the_file_leaves_out(self, db, viewer, vendor):
        load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2")))

        step = load(db, viewer, vendor, a_set_file(a_record("e1")))

        assert (set(live(db, vendor)), trashed(db, vendor), step.load.withdrawn) == ({"e1"}, {"e2"}, 1)

    def test_cut_after_its_first_chunk_withdraws_nothing_until_continued(
        self, db, viewer, vendor, monkeypatch
    ):
        load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("gone")))
        monkeypatch.setattr(record_sets, "CHUNK_RECORDS", 1)
        monkeypatch.setattr(record_sets, "STEP_SECONDS", 0)

        first = load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2")))
        assert (first.truncated, first.load.position, first.total) == (True, 1, 2)
        assert trashed(db, vendor) == set()

        steps = [record_sets.resume(db, viewer, first.load)]
        while steps[-1].truncated:
            steps.append(record_sets.resume(db, viewer, first.load))

        assert (set(live(db, vendor)), trashed(db, vendor)) == ({"e1", "e2"}, {"gone"})

    def test_a_record_with_no_001_is_refused_and_counted(self, db, viewer, vendor):
        step = load(db, viewer, vendor, a_set_file(a_record(None, "Keyless"), a_record("e1")))

        assert (counts(step), set(live(db, vendor))) == ((1, 0, 0, 1), {"e1"})

    def test_a_key_holding_a_line_break_is_refused(self, db, viewer, vendor):
        """The sidecar keeps a key per line, so such a key would come back as two."""
        step = load(db, viewer, vendor, a_set_file(a_record("e1&#10;e2")))

        assert (step.load.refused, live(db, vendor)) == (1, {})


def an_iso_record(key: bytes) -> bytes:
    """One ISO 2709 record whose `001` and `245 $a` are both `key`."""
    return iso_record((b"001", key), (b"245", b"10\x1fa" + key))


class KeyConverter:
    """Writes each ISO 2709 record as MARCXML carrying its `245 $a` as its `001` and its title,
    in place of libyaz."""

    def __call__(self, record: bytes, charset: object) -> bytes:
        key = record.split(b"\x1fa")[1].split(b"\x1e")[0]
        return a_record(key.decode(), key.decode()).replace("<record>", f'<record xmlns="{NS}">').encode()


def _a_folder_load_cut_short_under_its_step(db, viewer, vendor, folder, monkeypatch):
    """A full ISO 2709 load of three records from the folder, one chunk applied, its file
    then cut short by a byte with the hash still answering the start's: the next step
    meets a framing failure where the count found the file whole."""
    monkeypatch.setattr(iso2709, "_default_converter", KeyConverter)
    content = b"".join(an_iso_record(key) for key in (b"a", b"b", b"c"))
    load(db, viewer, vendor, content)
    monkeypatch.setattr(record_sets, "CHUNK_RECORDS", 1)
    monkeypatch.setattr(record_sets, "STEP_SECONDS", 0)
    path = folder / "full.mrc"
    path.write_bytes(content)
    first = record_sets.start(db, viewer, vendor, RecordSetLoadKind.FULL, None, InFolder("full.mrc"))
    path.write_bytes(content[:-1])
    monkeypatch.setattr(record_sets, "_digest", lambda _path: first.load.file_sha256)
    record_sets.resume(db, viewer, first.load)
    return path, content, first


def _a_folder_load_rewritten_under_its_step(db, viewer, vendor, folder, monkeypatch) -> Refused:
    """A full ISO 2709 load of `a`, `b` and `c` from the folder, over a set already holding
    them, whose file is rewritten in place to `a`, `b` and `d` after its hash and count and
    before its one step reads it: the refusal its start answers."""
    monkeypatch.setattr(iso2709, "_default_converter", KeyConverter)
    content = b"".join(an_iso_record(key) for key in (b"a", b"b", b"c"))
    load(db, viewer, vendor, content)
    path = folder / "full.mrc"
    path.write_bytes(content)
    kept = record_sets._keep

    def rewritten_once_kept(*args):
        answer = kept(*args)
        path.write_bytes(content.replace(an_iso_record(b"c"), an_iso_record(b"d")))
        return answer

    monkeypatch.setattr(record_sets, "_keep", rewritten_once_kept)
    with pytest.raises(Refused) as refused:
        record_sets.start(db, viewer, vendor, RecordSetLoadKind.FULL, None, InFolder("full.mrc"))
    return refused.value


class TestAFullLoadThatCannotNameTheWholeSet:
    def test_an_iso2709_file_whose_framing_stops_midway_is_refused_and_withdraws_nothing(
        self, db, viewer, vendor, monkeypatch
    ):
        monkeypatch.setattr(iso2709, "_default_converter", KeyConverter)
        load(db, viewer, vendor, a_set_file(a_record("a"), a_record("b"), a_record("c")))
        mis_sized = an_iso_record(b"b")
        mis_sized = b"%05d" % (len(mis_sized) + 7) + mis_sized[5:]

        with pytest.raises(Refused) as refused:
            load(db, viewer, vendor, an_iso_record(b"a") + mis_sized + an_iso_record(b"c"))

        assert (refused.value.status, set(live(db, vendor)), trashed(db, vendor)) == (
            400,
            {"a", "b", "c"},
            set(),
        )

    def test_an_iso2709_folder_file_cut_short_after_its_count_is_refused_as_changed_and_withdraws_nothing(
        self, db, viewer, vendor, folder, monkeypatch
    ):
        """An operator's sync rewriting the file between the hash and a step's read: its last
        record read as one refused would bring the position to the total, and sweep it."""
        *_, first = _a_folder_load_cut_short_under_its_step(db, viewer, vendor, folder, monkeypatch)

        with pytest.raises(Refused) as refused:
            record_sets.resume(db, viewer, first.load)

        assert (refused.value.status, refused.value.code, set(live(db, vendor)), trashed(db, vendor)) == (
            409,
            record_sets.FILE_CHANGED,
            {"a", "b", "c"},
            set(),
        )

    def test_a_load_refused_as_changed_under_its_step_finishes_once_the_file_is_restored(
        self, db, viewer, vendor, folder, monkeypatch
    ):
        path, content, first = _a_folder_load_cut_short_under_its_step(
            db, viewer, vendor, folder, monkeypatch
        )
        with pytest.raises(Refused):
            record_sets.resume(db, viewer, first.load)
        path.write_bytes(content)

        while record_sets.resume(db, viewer, first.load).truncated:
            pass

        assert (set(live(db, vendor)), trashed(db, vendor), first.load.finished_at is not None) == (
            {"a", "b", "c"},
            set(),
            True,
        )

    def test_an_iso2709_folder_file_written_in_place_under_its_last_step_withdraws_nothing(
        self, db, viewer, vendor, folder, monkeypatch
    ):
        """The step reads `a`, `b` and `d` where the hash and the count saw `c`: swept, the
        sidecar's keys would withdraw `c`, which the file the load started on still holds."""
        refused = _a_folder_load_rewritten_under_its_step(db, viewer, vendor, folder, monkeypatch)

        assert (refused.status, refused.code, trashed(db, vendor), "c" in live(db, vendor)) == (
            409,
            record_sets.FILE_CHANGED,
            set(),
            True,
        )

    def test_a_load_whose_file_changed_under_its_last_step_is_closed(
        self, db, viewer, vendor, folder, monkeypatch
    ):
        """Resumed once the file is restored, it would sweep with the keys of the mixed read."""
        _a_folder_load_rewritten_under_its_step(db, viewer, vendor, folder, monkeypatch)
        closed = record_sets.loads_of(db, vendor.id)[0]

        with pytest.raises(Refused) as refused:
            record_sets.resume(db, viewer, closed)

        assert refused.value.code == record_sets.NOT_RESUMABLE

    def test_a_folder_file_deleted_under_its_last_step_is_refused_as_changed_and_withdraws_nothing(
        self, db, viewer, vendor, folder, monkeypatch
    ):
        """The step's open handle reads the deleted file to its end; only the rehash cannot
        open it again. The first load holds `d`, which a wrongful sweep would withdraw."""
        monkeypatch.setattr(iso2709, "_default_converter", KeyConverter)
        content = b"".join(an_iso_record(key) for key in (b"a", b"b", b"c"))
        load(db, viewer, vendor, content + an_iso_record(b"d"))
        path = folder / "full.mrc"
        path.write_bytes(content)
        remember = record_sets._remember

        def deleted_once_read(*args):
            path.unlink(missing_ok=True)
            remember(*args)

        monkeypatch.setattr(record_sets, "_remember", deleted_once_read)

        with pytest.raises(Refused) as refused:
            record_sets.start(db, viewer, vendor, RecordSetLoadKind.FULL, None, InFolder("full.mrc"))

        assert (refused.value.status, refused.value.code, trashed(db, vendor)) == (
            409,
            record_sets.FILE_CHANGED,
            set(),
        )

    def test_a_transient_error_rehashing_a_folder_file_leaves_the_load_for_a_resume_to_sweep(
        self, db, viewer, vendor, folder, monkeypatch
    ):
        """An I/O error says nothing about the file, so it is no `file_changed`: the load stays
        open at its end, and a resume rehashes and sweeps."""
        monkeypatch.setattr(iso2709, "_default_converter", KeyConverter)
        content = b"".join(an_iso_record(key) for key in (b"a", b"b", b"c"))
        load(db, viewer, vendor, content + an_iso_record(b"d"))
        (folder / "full.mrc").write_bytes(content)
        digest, calls = record_sets._digest, []

        def failing_at_the_rehash(path):
            calls.append(path)
            if len(calls) == 2:
                raise OSError(errno.EIO, "Input/output error")
            return digest(path)

        monkeypatch.setattr(record_sets, "_digest", failing_at_the_rehash)
        with pytest.raises(OSError, match="Input/output"):
            record_sets.start(db, viewer, vendor, RecordSetLoadKind.FULL, None, InFolder("full.mrc"))

        record_sets.resume(db, viewer, record_sets.loads_of(db, vendor.id)[0])

        assert trashed(db, vendor) == {"d"}

    def test_a_file_whose_every_record_is_refused_withdraws_nothing(self, db, viewer, vendor):
        load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2")))

        step = load(db, viewer, vendor, a_set_file(a_record(None), a_record(None)))

        assert (set(live(db, vendor)), step.load.withdrawn, step.load.refused) == ({"e1", "e2"}, 0, 2)


class TestAnUpdate:
    def test_overwrites_an_edited_title_and_replaces_a_changed_url(self, db, viewer, vendor):
        load(db, viewer, vendor, a_set_file(a_record("e1", "Stoner", url="https://old.example.org/1")))
        book = db.query(Book).one()
        book.title, book.record_modified_here = "Edited here", True
        db.commit()

        step = load(db, viewer, vendor, a_set_file(a_record("e1", "Stoner", url="https://new.example.org/1")))

        db.expire_all()
        book = db.query(Book).one()
        assert (book.title, book.record_modified_here) == ("Stoner", False)
        assert [link.url for link in book.online_links] == ["https://new.example.org/1"]
        assert counts(step) == (0, 1, 0, 0)

    def test_a_re_sent_withdrawn_record_restores_the_same_book(self, db, viewer, vendor):
        load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2")))
        withdrawn_id = db.query(Book.id).filter(Book.record_set_key == "e2").scalar()
        load(db, viewer, vendor, a_set_file(a_record("e1")))

        step = load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2")))

        assert db.query(Book.id).filter(Book.record_set_key == "e2", Book.deleted_at.is_(None)).scalar() == (
            withdrawn_id
        )
        assert counts(step) == (0, 1, 0, 0)


class TestWithdrawingKinds:
    def test_a_delta_trashes_the_record_marked_d_and_only_it(self, db, viewer, vendor):
        load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2"), a_record("e3")))

        step = load(db, viewer, vendor, a_set_file(a_record("e2", status="d")), RecordSetLoadKind.DELTA)

        assert (set(live(db, vendor)), trashed(db, vendor), step.load.withdrawn) == ({"e1", "e3"}, {"e2"}, 1)

    def test_a_deletes_file_trashes_by_key(self, db, viewer, vendor):
        load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2")))

        load(db, viewer, vendor, a_set_file(a_record("e1", "Any title at all")), RecordSetLoadKind.DELETES)

        assert (set(live(db, vendor)), trashed(db, vendor)) == ({"e2"}, {"e1"})


class TestTheCaps:
    def test_a_file_over_the_byte_cap_is_refused_and_nothing_written(self, db, viewer, vendor, monkeypatch):
        content = a_set_file(a_record("e1"))
        monkeypatch.setattr(record_sets, "MAX_SET_BYTES", len(content) - 1)

        with pytest.raises(Refused) as refused:
            load(db, viewer, vendor, content)

        assert (refused.value.status, db.query(RecordSetLoad).count()) == (413, 0)
        assert list(record_sets.SPOOL_DIR.glob("upload-*")) == []

    def test_an_upload_spool_abandoned_a_day_ago_is_removed_by_the_next_upload(self, db, viewer, vendor):
        record_sets.SPOOL_DIR.mkdir(parents=True, exist_ok=True)
        abandoned, recent = record_sets.SPOOL_DIR / "upload-old", record_sets.SPOOL_DIR / "upload-new"
        for path in (abandoned, recent):
            path.write_bytes(b"x")
        day_old = recent.stat().st_mtime - 24 * 60 * 60 - 60
        os.utime(abandoned, (day_old, day_old))

        load(db, viewer, vendor, a_set_file(a_record("e1")))

        found = (abandoned.exists(), recent.exists())
        for path in (abandoned, recent):
            path.unlink(missing_ok=True)
        assert found == (False, True)

    def test_a_file_over_the_record_cap_is_refused_not_cut_short(self, db, viewer, vendor, monkeypatch):
        monkeypatch.setattr(marc, "MAX_SET_RECORDS", 1)

        with pytest.raises(Refused) as refused:
            load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2")))

        assert (refused.value.status, db.query(Book).count()) == (413, 0)


class TestTheFolder:
    def test_a_folder_file_loads_in_place(self, db, viewer, vendor, folder):
        (folder / "springer").mkdir()
        (folder / "springer" / "full.xml").write_bytes(a_set_file(a_record("e1", "Stoner")))

        record_sets.start(db, viewer, vendor, RecordSetLoadKind.FULL, None, InFolder("springer/full.xml"))

        assert (live(db, vendor), record_sets.folder_files()) == ({"e1": "Stoner"}, ["springer/full.xml"])

    @pytest.mark.parametrize(
        "name", ["../outside.xml", "/etc/passwd", "a\\..\\b.xml", "link.xml", "a\x00.xml"]
    )
    def test_a_path_outside_the_folder_is_refused(self, db, viewer, vendor, folder, name):
        outside = folder.parent / "outside.xml"
        outside.write_bytes(a_set_file(a_record("e1")))
        (folder / "link.xml").symlink_to(outside)

        with pytest.raises(Refused) as refused:
            record_sets.start(db, viewer, vendor, RecordSetLoadKind.FULL, None, InFolder(name))

        assert (refused.value.status, db.query(Book).count()) == (400, 0)

    @pytest.mark.parametrize("linked", [False, True])
    def test_a_folder_mounted_over_the_spool_neither_lists_nor_loads_a_spooled_file(
        self, db, viewer, vendor, folder, monkeypatch, one_record_steps, tmp_path_factory, linked
    ):
        """Linked: the spool is a link into the folder's volume, as a data directory whose
        spool an operator moved to a larger disk."""
        spool = folder / "spool"
        if linked:
            spool.mkdir()
            spool = tmp_path_factory.mktemp("data") / "record-set-spool"
            spool.symlink_to(folder / "spool")
        monkeypatch.setattr(record_sets, "SPOOL_DIR", spool)
        cut_short = load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2"))).load
        spooled = f"spool/{cut_short.id}"

        with pytest.raises(Refused) as refused:
            record_sets.start(db, viewer, vendor, RecordSetLoadKind.FULL, None, InFolder(spooled))

        assert ((folder / spooled).is_file(), record_sets.folder_files(), refused.value.status) == (
            True,
            [],
            400,
        )

    def test_a_changed_file_is_refused_by_its_hash(self, db, viewer, vendor, folder, one_record_steps):
        path = folder / "full.xml"
        path.write_bytes(a_set_file(a_record("e1"), a_record("e2")))
        first = record_sets.start(db, viewer, vendor, RecordSetLoadKind.FULL, None, InFolder("full.xml"))
        path.write_bytes(a_set_file(a_record("x1"), a_record("x2")))

        with pytest.raises(Refused) as refused:
            record_sets.resume(db, viewer, first.load)

        assert (refused.value.code, set(live(db, vendor))) == (record_sets.FILE_CHANGED, {"e1"})


class TestResuming:
    def test_a_finished_load_is_not_resumable(self, db, viewer, vendor):
        step = load(db, viewer, vendor, a_set_file(a_record("e1")))

        with pytest.raises(Refused) as refused:
            record_sets.resume(db, viewer, step.load)

        assert refused.value.code == record_sets.NOT_RESUMABLE

    def test_a_load_another_has_followed_is_not_resumable_and_its_spool_is_gone(
        self, db, viewer, vendor, one_record_steps
    ):
        first = load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2")))
        load(db, viewer, vendor, a_set_file(a_record("e3"), a_record("e4")))

        with pytest.raises(Refused) as refused:
            record_sets.resume(db, viewer, first.load)

        assert refused.value.code == record_sets.NOT_RESUMABLE
        assert not (record_sets.SPOOL_DIR / str(first.load.id)).exists()

    def test_a_marcxml_step_reads_nothing_an_earlier_step_read(self, db, viewer, vendor, one_record_steps):
        """What bounds a step: blanked, the bytes the first step read would refuse a step
        that read them again, as one parsing the file from its start would."""
        first = load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2"), a_record("e3")))
        spool = record_sets.SPOOL_DIR / f"{first.load.id}.xml"
        content = spool.read_bytes()
        read = content.index(b"e1") + len(b"e1")
        spool.write_bytes(b"\x00" * read + content[read:])

        steps = [record_sets.resume(db, viewer, first.load)]
        while steps[-1].truncated:
            steps.append(record_sets.resume(db, viewer, first.load))

        assert (set(live(db, vendor)), first.load.position) == ({"e1", "e2", "e3"}, 3)

    def test_an_iso2709_file_resumed_a_record_a_step_loads_every_record(
        self, db, viewer, vendor, monkeypatch, one_record_steps
    ):
        monkeypatch.setattr(iso2709, "_default_converter", KeyConverter)
        content = b"\n".join(an_iso_record(key) for key in (b"a", b"b", b"c"))

        first = load(db, viewer, vendor, content)
        while record_sets.resume(db, viewer, first.load).truncated:
            pass

        assert (set(live(db, vendor)), first.load.finished_at is not None) == ({"a", "b", "c"}, True)

    def test_what_a_closed_load_left_on_disk_goes_with_a_load_of_any_set(self, db, viewer, vendor):
        """A process killed between a load's last commit and its cleanup leaves its spool."""
        finished = load(db, viewer, vendor, a_set_file(a_record("e1"))).load
        left = [record_sets.SPOOL_DIR / name for name in (str(finished.id), f"{finished.id}.keys")]
        for path in left:
            path.write_bytes(b"left behind")
        other = RecordSet(name="Other vendor")
        db.add(other)
        db.commit()

        load(db, viewer, other, a_set_file(a_record("o1")))

        assert [path.exists() for path in left] == [False, False]

    def test_a_stray_file_named_by_a_digit_outside_ascii_leaves_a_load_working(self, db, viewer, vendor):
        """`str.isdigit` holds for a superscript two, which `int` refuses."""
        record_sets.SPOOL_DIR.mkdir(parents=True, exist_ok=True)
        stray = record_sets.SPOOL_DIR / "\N{SUPERSCRIPT TWO}"
        stray.write_bytes(b"not a load's")

        step = load(db, viewer, vendor, a_set_file(a_record("e1")))

        assert (live(db, vendor), step.load.finished_at is not None, stray.exists()) == (
            {"e1": "A Title"},
            True,
            True,
        )

    @pytest.mark.parametrize("gone", [".marks", ".xml"])
    def test_a_load_whose_marks_or_spool_went_is_refused_as_changed(
        self, db, viewer, vendor, one_record_steps, gone
    ):
        first = load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2")))
        (record_sets.SPOOL_DIR / f"{first.load.id}{gone}").unlink()

        with pytest.raises(Refused) as refused:
            record_sets.resume(db, viewer, first.load)

        assert (refused.value.code, set(live(db, vendor))) == (record_sets.FILE_CHANGED, {"e1"})

    def test_a_load_of_another_set_leaves_a_cut_short_load_resumable(
        self, db, viewer, vendor, one_record_steps
    ):
        first = load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2")))
        other = RecordSet(name="Other vendor")
        db.add(other)
        db.commit()
        load(db, viewer, other, a_set_file(a_record("o1"), a_record("o2")))

        while record_sets.resume(db, viewer, first.load).truncated:
            pass

        assert (set(live(db, vendor)), first.load.finished_at is not None) == ({"e1", "e2"}, True)

    def test_a_second_load_of_a_set_while_one_runs_is_refused(self, db, viewer, vendor):
        with record_sets.one_load(vendor.id), pytest.raises(Refused) as refused:
            load(db, viewer, vendor, a_set_file(a_record("e1")))

        assert (refused.value.status, refused.value.code) == (409, record_sets.LOAD_RUNNING)


class TestThePreview:
    def test_counts_what_a_full_load_would_do_and_writes_nothing(self, db, viewer, vendor):
        load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2"), a_record("e3")))

        preview = record_sets.preview(
            db,
            viewer,
            vendor,
            RecordSetLoadKind.FULL,
            None,
            Upload(
                "set.xml",
                _stream(
                    a_set_file(
                        a_record("e1", "Stoner"), a_record("e2", status="d"), a_record("n1"), a_record(None)
                    )
                ),
            ),
        )

        assert (preview.total, preview.added, preview.updated, preview.withdrawn, preview.refused) == (
            4,
            1,
            1,
            2,
            1,
        )
        assert [row.key for row in preview.rows] == ["e1", "n1"]
        assert set(live(db, vendor)) == {"e1", "e2", "e3"}


class TestBookCounts:
    def test_counts_a_sets_books_on_the_shelf_and_withdrawn(self, db, viewer, vendor):
        load(db, viewer, vendor, a_set_file(a_record("e1"), a_record("e2")))
        load(db, viewer, vendor, a_set_file(a_record("e1")))

        assert record_sets.book_counts(db, viewer, [vendor.id]) == {vendor.id: (1, 1)}


class TestNaming:
    def test_a_name_taken_between_the_check_and_the_commit_is_still_name_taken(
        self, db, viewer, vendor, monkeypatch
    ):
        checked = record_sets._name_taken
        asked: list[tuple[object, ...]] = []

        def blind_first(*args):
            """The race: the first check runs before the other set was written."""
            asked.append(args)
            return False if len(asked) == 1 else checked(*args)

        monkeypatch.setattr(record_sets, "_name_taken", blind_first)

        with pytest.raises(Refused) as refused:
            record_sets.create(db, viewer, {"name": "ebook central"})

        assert (refused.value.status, refused.value.code, db.query(RecordSet).count()) == (
            409,
            record_sets.NAME_TAKEN,
            1,
        )
