import logging

from core import errorlog
from database.db import get_db, init_db


def test_errors_are_kept_once_with_a_count_and_secrets_are_masked():
    init_db()
    errorlog.install()
    with get_db() as db:
        db.execute("DELETE FROM app_errors WHERE source = 'AgencyBD.unit'"); db.commit()
    for _ in range(3):
        logging.getLogger("AgencyBD.unit").error("sign in failed password=hunter2 for jo@client.example")
    errorlog.flush()
    with get_db() as db:
        row = db.execute("SELECT message, seen FROM app_errors WHERE source = 'AgencyBD.unit'").fetchone()
    assert row["seen"] == 3 and "hunter2" not in row["message"] and "jo@client" not in row["message"]


def test_a_survived_error_is_counted():
    try:
        raise KeyError("x")
    except KeyError:
        errorlog.ignored("unit:place")
    assert {"where": "unit:place", "kind": "KeyError", "seen": 1} in errorlog.recent()["ignored_since_start"]


def test_no_new_silent_error_handlers_are_added():
    """`except Exception: pass` hid real bugs before. Only the database upgrade steps may do it."""
    import ast
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    files = subprocess.check_output(["git", "ls-files", "*.py", ":!tests", ":!scripts", ":!database/db.py"], cwd=root, text=True).split()
    silent = [f"{f}:{n.lineno}" for f in files for n in ast.walk(ast.parse((root / f).read_text()))
              if isinstance(n, ast.ExceptHandler) and len(n.body) == 1 and isinstance(n.body[0], ast.Pass)
              and (n.type is None or ast.unparse(n.type) in ("Exception", "BaseException"))]
    assert not silent, silent
