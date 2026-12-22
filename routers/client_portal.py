"""One private page per client: their proposals, invoices, meetings and the reports you chose to share. Read-only, expiring, revocable."""

import html
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse

from database.db import get_db
from reports import monthly
from routers.report_shares import HEADERS, _public_base, _reachable
from security.auth import Principal, require_permission

router = APIRouter(tags=["Client portal and monthly reports"])


def _lead(db, org_id: str, lead_id: int):
    row = db.execute("SELECT id, company_name, domain FROM leads WHERE id = ? AND org_id = ?", (lead_id, org_id)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Client not found")
    return row


@router.post("/api/clients/{lead_id}/monthly-report")
def monthly_report(lead_id: int, principal: Principal = Depends(require_permission("pipeline:run"))):
    with get_db() as db:
        lead = _lead(db, principal.org_id, lead_id)
    try:
        return monthly.export(principal.org_id, lead["domain"])
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/api/clients/{lead_id}/portal-link")
def make_link(lead_id: int, principal: Principal = Depends(require_permission("outreach:dispatch"))):
    """A new link replaces the old one, so there is only ever one way in."""
    token = secrets.token_urlsafe(24)
    expires = (datetime.now(timezone.utc) + timedelta(days=90)).strftime("%Y-%m-%d %H:%M:%S")
    with get_db() as db:
        _lead(db, principal.org_id, lead_id)
        db.execute("DELETE FROM portal_links WHERE org_id = ? AND lead_id = ?", (principal.org_id, lead_id))
        db.execute("INSERT INTO portal_links (token, org_id, lead_id, expires_at) VALUES (?, ?, ?, ?)", (token, principal.org_id, lead_id, expires))
        db.commit()
    base = _public_base()
    return {"url": f"{base}/c/{token}" if base else f"/c/{token}", "path": f"/c/{token}", "expires_at": expires, "reachable_by_prospects": _reachable(base)}


@router.delete("/api/clients/{lead_id}/portal-link")
def remove_link(lead_id: int, principal: Principal = Depends(require_permission("outreach:dispatch"))):
    with get_db() as db:
        db.execute("DELETE FROM portal_links WHERE org_id = ? AND lead_id = ?", (principal.org_id, lead_id))
        db.commit()
    return {"ok": True}


@router.get("/c/{token}", response_class=HTMLResponse)
def portal(token: str):
    """Public. Shows only what was already meant for the client: no drafts, no internal notes, no prices we have not sent."""
    e = lambda v: html.escape(str(v if v is not None else ""))
    with get_db() as db:
        link = db.execute("SELECT * FROM portal_links WHERE token = ? AND expires_at > CURRENT_TIMESTAMP", (token,)).fetchone()
        if not link:
            return HTMLResponse("<!doctype html><meta charset='utf-8'><title>Link not available</title><h1>This link is not available</h1>", 404, HEADERS)
        org, lead_id = link["org_id"], link["lead_id"]
        lead = _lead(db, org, lead_id)
        proposals = db.execute("""SELECT title, status, token FROM interactive_proposals WHERE org_id = ? AND lead_id = ? AND status != 'draft'
                                  ORDER BY id DESC""", (org, lead_id)).fetchall()
        invoices = db.execute("""SELECT number, description, amount, currency, status, due_date FROM invoices
                                 WHERE org_id = ? AND lead_id = ? AND status IN ('sent', 'paid') ORDER BY id DESC""", (org, lead_id)).fetchall()
        meetings = db.execute("""SELECT title, booking_time FROM meeting_bookings WHERE lead_id = ? AND COALESCE(status, 'booked') = 'booked'
                                 AND booking_time >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now') ORDER BY booking_time""", (lead_id,)).fetchall()
        prefix = f"report_{org}_{(lead['domain'] or '').replace('.', '_')}_"
        reports = db.execute("""SELECT token, filename, created_at FROM report_shares WHERE org_id = ? AND revoked_at IS NULL
                                AND expires_at > CURRENT_TIMESTAMP AND substr(filename, 1, ?) = ? ORDER BY created_at DESC""",
                             (org, len(prefix), prefix)).fetchall()

    def block(title, items):
        return f"<h2>{title}</h2>" + ("<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>" if items else "<p>Nothing yet.</p>")

    body = (block("Proposals", [f'<a href="/p/{e(p["token"])}">{e(p["title"])}</a> ({e(p["status"])})' for p in proposals])
            + block("Invoices", [f'{e(i["number"])}: {e(i["description"])}, {e(i["currency"])} {i["amount"]:,.2f}, '
                                 f'{"paid" if i["status"] == "paid" else "due " + e(i["due_date"])}' for i in invoices])
            + block("Upcoming meetings", [f'{e(m["title"])}: {e(m["booking_time"].replace("T", " ").replace(":00Z", " UTC"))}' for m in meetings])
            + block("Reports", [f'<a href="/a/{e(r["token"])}">Website report, {e(r["created_at"][:10])}</a>' for r in reports]))
    return HTMLResponse(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(lead["company_name"])}</title><style>body{{font:15px/1.6 -apple-system,Segoe UI,sans-serif;color:#0f172a;max-width:680px;margin:0 auto;padding:24px}}
h2{{font-size:16px;border-bottom:1px solid #e2e8f0}}</style></head><body><h1>{e(lead["company_name"])}</h1>{body}</body></html>""", headers=HEADERS)
