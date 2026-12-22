import sqlite3
import time

import pytest

from workflows import housekeeping as hk


def _db(path):
    c = sqlite3.connect(path); c.execute("create table t(x)"); c.execute("insert into t values (7)"); c.commit(); c.close()
    return path


def test_backs_up_once_a_day_and_copies_to_the_second_folder(tmp_path, monkeypatch):
    src, dest, second = _db(tmp_path / "live.db"), tmp_path / "backups", tmp_path / "usb"
    second.mkdir()
    monkeypatch.setenv("AGENCYBD_BACKUP_COPY_DIR", str(second))
    made = hk.backup_if_due(src=src, dest=dest)
    assert sqlite3.connect(second / made.name).execute("select x from t").fetchone()[0] == 7
    assert hk.backup_if_due(src=src, dest=dest) is None
    assert hk.backup_if_due(now=time.time() + hk.BACKUP_EVERY_SECONDS + 1, src=src, dest=dest) is not None


def test_a_missing_second_drive_is_reported_and_the_local_backup_stays(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENCYBD_BACKUP_COPY_DIR", str(tmp_path / "unplugged"))
    with pytest.raises(RuntimeError, match="not available"):
        hk.backup_if_due(src=_db(tmp_path / "live.db"), dest=tmp_path / "backups")
    assert len(list((tmp_path / "backups").glob("*.db"))) == 1
    assert not (tmp_path / "unplugged").exists()
