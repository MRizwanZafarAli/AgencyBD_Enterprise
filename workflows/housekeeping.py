"""Background chores that must happen without anyone pressing a button: the daily database backup (and, per opted-in mailbox, reading replies).

Each chore is isolated: one failing never stops the others. Not started under tests."""

import logging
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Optional

from compliance import data_rights
from config.settings import DATA_DIR, DB_PATH
from core import errorlog
from scripts.backup_db import backup

logger = logging.getLogger("AgencyBD.housekeeping")

BACKUP_EVERY_SECONDS = 24 * 3600
KEEP = 14


def backup_dir() -> Path:
    return DATA_DIR / "backups"


def backup_if_due(now: Optional[float] = None, src: Optional[Path] = None, dest: Optional[Path] = None) -> Optional[Path]:
    """Takes a backup when the newest one is a day old. AGENCYBD_BACKUP_COPY_DIR (a USB drive or synced folder) gets a second copy."""
    src, dest = Path(src or DB_PATH), Path(dest or backup_dir())
    now = now or time.time()
    newest = max((p.stat().st_mtime for p in dest.glob("agency_bd-*.db")), default=0)
    if now - newest < BACKUP_EVERY_SECONDS or not src.exists():
        return None
    made = backup(src, dest, KEEP)
    second = os.getenv("AGENCYBD_BACKUP_COPY_DIR", "").strip()
    if second:
        target = Path(second).expanduser()
        if not target.is_dir():          # never create it: a missing drive must be noticed, not silently replaced by a local folder
            raise RuntimeError(f"Second backup folder is not available: {target}")
        shutil.copy2(made, target / made.name)
        for old in sorted(target.glob("agency_bd-*.db"))[:-KEEP]:
            old.unlink()
    return made


class Housekeeper(threading.Thread):
    def __init__(self, interval: int = 120):
        super().__init__(daemon=True, name="housekeeping")
        self.interval = interval
        self._halt = threading.Event()

    def stop(self) -> None:
        self._halt.set()

    def run(self) -> None:
        while not self._halt.wait(self.interval):
            try:
                made = backup_if_due()
                if made:
                    logger.info("database backup written: %s", made.name)
            except Exception:
                logger.exception("database backup failed")
            try:
                from workflows import replywatch
                replywatch.poll_all()
            except Exception:
                logger.exception("reply check failed")
            try:
                data_rights.apply_retention()
            except Exception:
                logger.exception("applying the retention period failed")
            try:
                errorlog.flush()
            except Exception:
                logger.warning("could not save the error log", exc_info=True)


def start() -> Optional[Housekeeper]:
    if os.getenv("AGENCYBD_ENV") == "test":
        return None
    worker = Housekeeper()
    worker.start()
    return worker
