"""Tests for backend/scheduled_backups.py: the daily archive, its rotation and its age (ticket 888)."""

import errno
import fcntl
import os
import stat
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import pytest

import backup
import config
import scheduled_backups
import settings_store
from enums import Ticker

NOW = datetime(2026, 12, 21, 3, 0)


@pytest.fixture
def folder(monkeypatch, tmp_path) -> Path:
    """`BACKUP_DIR`, not yet made."""
    path = tmp_path / "backups"
    monkeypatch.setenv("BACKUP_DIR", str(path))
    return path


def _archives(folder: Path) -> list[str]:
    return sorted(name for name in os.listdir(folder) if name.endswith(".zip"))


def _plant(folder: Path, at: datetime) -> Path:
    folder.mkdir(exist_ok=True)
    path = folder / f"endpaper-backup-{at:%Y%m%dT%H%M%SZ}.zip"
    path.write_bytes(b"")
    return path


class _Restorer(NamedTuple):
    id: int
    username: str


class TestARun:
    def test_writes_an_archive_the_restore_puts_back(self, db, folder, admin):
        assert scheduled_backups.run(db, NOW) is True
        (name,) = _archives(folder)
        counted = backup.restore(db, (folder / name).read_bytes(), _Restorer(id=1, username="admin"))
        assert counted["users"] == 1

    def test_records_the_archive_it_wrote(self, db, folder):
        scheduled_backups.run(db, NOW)
        assert settings_store.backups(db).archived_at == NOW

    def test_fails_rather_than_follow_a_link_at_the_lock(self, db, folder, tmp_path):
        folder.mkdir()
        target = tmp_path / "elsewhere"
        (folder / ".endpaper-backup.lock").symlink_to(target)
        assert scheduled_backups.run(db, NOW) is False
        assert not target.exists()

    def test_passes_over_a_name_with_a_date_no_calendar_has(self, db, folder):
        folder.mkdir()
        (folder / "endpaper-backup-20261399T000000Z.zip").write_bytes(b"")
        assert scheduled_backups.run(db, NOW) is True
        assert scheduled_backups.newest(NOW).at == NOW

    def test_writes_the_archive_for_its_owner_alone(self, db, folder):
        scheduled_backups.run(db, NOW)
        (name,) = _archives(folder)
        assert stat.S_IMODE((folder / name).stat().st_mode) == 0o600
        assert stat.S_IMODE(folder.stat().st_mode) & 0o077 == 0

    def test_takes_none_within_a_day_of_the_last(self, db, folder):
        scheduled_backups.run(db, NOW)
        scheduled_backups.run(db, NOW + timedelta(hours=23))
        assert len(_archives(folder)) == 1

    def test_takes_another_a_day_after_the_last(self, db, folder):
        scheduled_backups.run(db, NOW)
        scheduled_backups.run(db, NOW + timedelta(days=1))
        assert len(_archives(folder)) == 2

    def test_passes_over_an_archive_dated_ahead_of_it(self, db, folder):
        _plant(folder, NOW + timedelta(days=30))
        scheduled_backups.run(db, NOW)
        assert len(_archives(folder)) == 2

    def test_takes_none_while_another_process_holds_the_folder(self, db, folder):
        folder.mkdir()
        held = os.open(folder / ".endpaper-backup.lock", os.O_RDWR | os.O_CREAT)
        try:
            fcntl.flock(held, fcntl.LOCK_EX)
            assert scheduled_backups.run(db, NOW) is True
        finally:
            os.close(held)
        assert _archives(folder) == []


class TestRotation:
    def test_keeps_the_newest_seven(self, db, folder):
        planted = [_plant(folder, NOW - timedelta(days=day)) for day in range(1, 9)]
        scheduled_backups.run(db, NOW)
        kept = {folder / name for name in _archives(folder)}
        assert len(kept) == scheduled_backups.KEPT
        assert planted[-1] not in kept
        assert planted[-2] not in kept

    def test_neither_counts_nor_deletes_an_archive_dated_ahead_of_it(self, db, folder):
        ahead = [_plant(folder, NOW + timedelta(days=day)) for day in range(1, 8)]
        scheduled_backups.run(db, NOW)
        kept = {folder / name for name in _archives(folder)}
        assert kept == {*ahead, folder / f"endpaper-backup-{NOW:%Y%m%dT%H%M%SZ}.zip"}

    def test_leaves_a_file_it_did_not_write(self, db, folder):
        for day in range(1, 9):
            _plant(folder, NOW - timedelta(days=day))
        mine = folder / "endpaper-backup-by-hand.zip"
        mine.write_bytes(b"")
        scheduled_backups.run(db, NOW)
        assert mine.exists()


class TestAFailedRun:
    def test_deletes_a_partial_a_dead_run_left(self, db, folder):
        folder.mkdir()
        dead = folder / ".endpaper-backup-20261220T030000Z.zip.partial"
        dead.write_bytes(b"half")
        scheduled_backups.run(db, NOW)
        assert not dead.exists()

    def test_on_a_full_disk_leaves_no_partial_and_keeps_the_older_archives(self, db, folder, monkeypatch):
        older = [_plant(folder, NOW - timedelta(days=day)) for day in range(1, 8)]

        def full(_descriptor: int) -> None:
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(os, "fsync", full)
        assert scheduled_backups.run(db, NOW) is False
        assert sorted(os.listdir(folder)) == sorted([".endpaper-backup.lock", *(path.name for path in older)])

    def test_on_a_full_disk_records_no_archive(self, db, folder, monkeypatch):
        def full(_descriptor: int) -> None:
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(os, "fsync", full)
        scheduled_backups.run(db, NOW)
        assert settings_store.backups(db).archived_at is None


class TestNewest:
    def test_is_stale_where_there_is_none(self, folder):
        assert scheduled_backups.newest(NOW) == scheduled_backups.Newest(at=None, stale=True)

    def test_is_fresh_at_two_days_old(self, folder):
        _plant(folder, NOW - timedelta(days=2))
        assert scheduled_backups.newest(NOW).stale is False

    def test_is_stale_past_two_days_old(self, folder):
        _plant(folder, NOW - timedelta(days=2, seconds=1))
        assert scheduled_backups.newest(NOW).stale is True

    def test_passes_over_an_archive_dated_ahead_of_it(self, folder):
        _plant(folder, NOW + timedelta(days=1))
        assert scheduled_backups.newest(NOW).at is None


class TestTheFolder:
    def test_defaults_to_backups_under_the_data_dir(self, monkeypatch):
        monkeypatch.delenv("BACKUP_DIR", raising=False)
        assert config.backup_dir() == config.DATA_DIR / "backups"

    def test_inside_the_served_web_client_refuses_startup(self, monkeypatch):
        monkeypatch.setenv("BACKUP_DIR", str(config.STATIC_DIR / "backups"))
        with pytest.raises(RuntimeError, match="BACKUP_DIR"):
            config.validate_backup_dir()


SCHEDULED = "/api/backup/scheduled"


class TestTheCronRoute:
    def test_refuses_a_member(self, client, member, folder):
        assert client.post(SCHEDULED, headers=member["headers"]).status_code == 403
        assert not folder.exists()

    def test_answers_503_and_beats_failed_on_a_full_disk(self, client, admin, db, folder, monkeypatch):
        def full(_descriptor: int) -> None:
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(os, "fsync", full)
        assert client.post(SCHEDULED, headers=admin["headers"]).status_code == 503
        assert settings_store.heartbeats(db)[Ticker.SCHEDULED_BACKUPS].ok is False


class TestTheNewestRoute:
    def test_refuses_a_member(self, client, member, folder):
        assert client.get(SCHEDULED, headers=member["headers"]).status_code == 403

    def test_is_stale_where_none_was_taken(self, client, admin, folder):
        assert client.get(SCHEDULED, headers=admin["headers"]).json() == {"at": None, "stale": True}

    def test_names_the_archive_the_cron_route_took(self, client, admin, folder):
        client.post(SCHEDULED, headers=admin["headers"])
        body = client.get(SCHEDULED, headers=admin["headers"]).json()
        assert body["at"] is not None
        assert body["stale"] is False
