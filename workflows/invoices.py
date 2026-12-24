"""One place that numbers and stores invoices. Nothing here takes a payment or sends anything."""

from datetime import datetime, timezone
from typing import Any, Dict

from database.db import get_db


def create(org_id: str, lead_id: int, amount: float, currency: str, description: str, due_date: str, created_by: str) -> Dict[str, Any]:
    year = datetime.now(timezone.utc).year
    with get_db() as db:
        db.execute("BEGIN IMMEDIATE")                    # two people saving at once must not get the same number
        last = db.execute("SELECT MAX(CAST(substr(number, 10) AS INTEGER)) FROM invoices WHERE org_id = ? AND number LIKE ?",
                          (org_id, f"INV-{year}-%")).fetchone()[0]
        number = f"INV-{year}-{(last or 0) + 1:04d}"
        cur = db.execute("""INSERT INTO invoices (org_id, lead_id, number, description, amount, currency, due_date, created_by)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                         (org_id, lead_id, number, description.strip(), round(amount, 2), currency, due_date, created_by))
        db.commit()
        return dict(db.execute("SELECT * FROM invoices WHERE id = ?", (cur.lastrowid,)).fetchone())
