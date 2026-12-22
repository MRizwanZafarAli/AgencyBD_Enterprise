"""Keeps errors where a person will see them. Records are queued in memory and written by the housekeeping thread, so logging an error can never
block on the database. Messages are cut short and secrets-looking values masked."""

import collections
import logging
import re
import sys
import threading
from typing import Any, Dict, List

logger = logging.getLogger("AgencyBD.ignored")

_queue: "collections.deque" = collections.deque(maxlen=500)
_ignored: "collections.Counter" = collections.Counter()
_lock = threading.Lock()
_SECRET = re.compile(r"(?i)(password|passwd|token|secret|api[_-]?key|authorization)(\W{1,3})\S+|[A-Za-z0-9_\-]{32,}|[^\s@]+@[^\s@]+\.[a-z]{2,}")


def clean(text: str) -> str:
    return _SECRET.sub(lambda m: f"{m.group(1)}{m.group(2)}***" if m.group(1) else "***", str(text))[:300]


def ignored(where: str) -> None:
    """For an error that is deliberately survived: still counted and logged, so it is never invisible."""
    kind = sys.exc_info()[0]
    with _lock:
        _ignored[(where, kind.__name__ if kind else "?")] += 1
    logger.info("ignored %s in %s", kind.__name__ if kind else "error", where)


class _Handler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            kind = record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else ""
            _queue.append((record.name[:80], kind, clean(record.getMessage())))
        except Exception:
            self.handleError(record)


_handler = _Handler(level=logging.ERROR)


def install() -> None:
    for name in ("", "uvicorn.error"):
        log = logging.getLogger(name)
        if _handler not in log.handlers:
            log.addHandler(_handler)


def flush() -> int:
    """Writes queued errors, one row per distinct source and kind. A kind not seen before becomes a to-do."""
    from database.db import get_db
    from security import passwords
    from workflows.inbox import WorkItemRepository
    rows: List[tuple] = []
    while _queue:
        rows.append(_queue.popleft())
    new = []
    with get_db() as db:
        for source, kind, message in rows:
            done = db.execute("""UPDATE app_errors SET seen = seen + 1, message = ?, last_at = CURRENT_TIMESTAMP WHERE source = ? AND kind = ?""",
                              (message, source, kind)).rowcount
            if not done:
                db.execute("INSERT INTO app_errors (source, kind, message) VALUES (?, ?, ?)", (source, kind, message))
                new.append((source, kind, message))
        db.commit()
    for source, kind, message in new:
        WorkItemRepository.add(passwords.org_id(), "fix_setup", f"New error in {source}", message, priority=80, dedupe_key=f"error:{source}:{kind}")
    return len(rows)


def recent() -> Dict[str, Any]:
    from database.db import get_db
    flush()
    with get_db() as db:
        errors = [dict(r) for r in db.execute("SELECT source, kind, message, seen, first_at, last_at FROM app_errors ORDER BY last_at DESC LIMIT 50")]
    with _lock:
        quiet = [{"where": w, "kind": k, "seen": n} for (w, k), n in _ignored.most_common(20)]
    return {"errors": errors, "ignored_since_start": quiet}
