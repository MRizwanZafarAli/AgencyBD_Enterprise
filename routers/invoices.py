"""What clients owe and have paid. Tracking only: no payment is taken and nothing is sent from here."""

from datetime import date, datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from database.db import get_db
from security.auth import Principal, require_permission

router = APIRouter(tags=["Invoices"])

# draft -> sent -> paid; a mistake is voided, never deleted, so the numbering has no holes
NEXT = {"draft": {"sent", "void"}, "sent": {"paid", "void", "draft"}, "paid": {"sent"}, "void": set()}


class InvoiceCreate(BaseModel):
    lead_id: int
    amount: float = Field(..., gt=0, le=100_000_000)
    currency: str = Field("USD", pattern="^[A-Z]{3}$")
    description: str = Field(..., min_length=1, max_length=500)
    due_date: date


class InvoiceStatus(BaseModel):
    status: Literal["draft", "sent", "paid", "void"]


def _row(r) -> dict:
    d = dict(r)
    d["overdue"] = d["status"] == "sent" and d["due_date"] < date.today().isoformat()
    return d


@router.get("/api/invoices")
def list_invoices(lead_id: Optional[int] = None, principal: Principal = Depends(require_permission("leads:read"))):
    with get_db() as db:
        rows = [_row(r) for r in db.execute("""SELECT i.*, l.company_name FROM invoices i LEFT JOIN leads l ON l.id = i.lead_id
                                               WHERE i.org_id = ? AND (? IS NULL OR i.lead_id = ?) ORDER BY i.id DESC LIMIT 500""",
                                            (principal.org_id, lead_id, lead_id))]
    totals: dict = {}                                    # per currency: different currencies are never added together
    for r in rows:
        if r["status"] in ("sent", "paid"):
            t = totals.setdefault(r["currency"], {"owed": 0.0, "overdue": 0.0, "paid": 0.0})
            if r["status"] == "paid":
                t["paid"] = round(t["paid"] + r["amount"], 2)
            else:
                t["owed"] = round(t["owed"] + r["amount"], 2)
                if r["overdue"]:
                    t["overdue"] = round(t["overdue"] + r["amount"], 2)
    return {"invoices": rows, "totals": totals}


@router.post("/api/invoices", status_code=201)
def create_invoice(req: InvoiceCreate, principal: Principal = Depends(require_permission("outreach:dispatch"))):
    org, year = principal.org_id, datetime.now(timezone.utc).year
    with get_db() as db:
        if not db.execute("SELECT 1 FROM leads WHERE id = ? AND org_id = ?", (req.lead_id, org)).fetchone():
            raise HTTPException(status_code=404, detail="Client not found")
        db.execute("BEGIN IMMEDIATE")                    # two people saving at once must not get the same number
        last = db.execute("SELECT MAX(CAST(substr(number, 10) AS INTEGER)) FROM invoices WHERE org_id = ? AND number LIKE ?",
                          (org, f"INV-{year}-%")).fetchone()[0]
        number = f"INV-{year}-{(last or 0) + 1:04d}"
        cur = db.execute("""INSERT INTO invoices (org_id, lead_id, number, description, amount, currency, due_date, created_by)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                         (org, req.lead_id, number, req.description.strip(), round(req.amount, 2), req.currency, req.due_date.isoformat(),
                          principal.user_id))
        db.commit()
        return _row(db.execute("SELECT * FROM invoices WHERE id = ?", (cur.lastrowid,)).fetchone())


@router.post("/api/invoices/{invoice_id}/status")
def set_status(invoice_id: int, req: InvoiceStatus, principal: Principal = Depends(require_permission("outreach:dispatch"))):
    with get_db() as db:
        row = db.execute("SELECT status FROM invoices WHERE id = ? AND org_id = ?", (invoice_id, principal.org_id)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Invoice not found")
        if req.status not in NEXT[row["status"]]:
            raise HTTPException(status_code=409, detail=f"A {row['status']} invoice cannot become {req.status}.")
        db.execute("""UPDATE invoices SET status = ?, paid_at = CASE WHEN ? = 'paid' THEN CURRENT_TIMESTAMP ELSE NULL END
                      WHERE id = ? AND org_id = ?""", (req.status, req.status, invoice_id, principal.org_id))
        db.commit()
    return {"ok": True, "status": req.status}
