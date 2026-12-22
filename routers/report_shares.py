"""Prospect links for audit reports: an unguessable, expiring, revocable address that opens one report without signing in."""

import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from database.db import get_db
from reports.client_report import client_report
from security.auth import Principal, require_permission

logger = logging.getLogger("AgencyBD.report_shares")
router = APIRouter(tags=["Prospect report links"])

HEADERS = {"X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}


class ShareRequest(BaseModel):
    filename: str = Field(..., max_length=300)
    days: int = Field(30, ge=1, le=90)


def _public_base() -> str:
    return os.getenv("AGENCYBD_PUBLIC_BASE_URL", "").strip().rstrip("/")


def _reachable(base: str) -> bool:
    return bool(base) and not re.search(r"//(localhost|127\.|0\.0\.0\.0|\[::1\]|10\.|192\.168\.)", base)


def _own_report(org_id: str, filename: str) -> bool:
    return (filename.startswith(f"report_{org_id}_") and filename.endswith(".html") and "/" not in filename and "\\" not in filename
            and (client_report.storage_dir / filename).is_file())


@router.post("/api/reports/share")
def share_report(req: ShareRequest, principal: Principal = Depends(require_permission("outreach:draft"))):
    if not _own_report(principal.org_id, req.filename):
        raise HTTPException(status_code=404, detail="Report not found")
    token = secrets.token_urlsafe(24)
    expires = (datetime.now(timezone.utc) + timedelta(days=req.days)).strftime("%Y-%m-%d %H:%M:%S")
    with get_db() as db:
        db.execute("INSERT INTO report_shares (token, org_id, filename, created_by, expires_at) VALUES (?, ?, ?, ?, ?)",
                   (token, principal.org_id, req.filename, principal.user_id, expires))
        db.commit()
    base = _public_base()
    return {"path": f"/a/{token}", "url": f"{base}/a/{token}" if base else f"/a/{token}", "expires_at": expires,
            "reachable_by_prospects": _reachable(base)}


@router.get("/api/reports/shares")
def list_shares(principal: Principal = Depends(require_permission("leads:read"))):
    with get_db() as db:
        rows = db.execute("""SELECT token, filename, created_at, expires_at, revoked_at, views, last_viewed_at FROM report_shares
                             WHERE org_id = ? ORDER BY created_at DESC LIMIT 100""", (principal.org_id,)).fetchall()
    return {"shares": [dict(r) for r in rows]}


@router.post("/api/reports/shares/{token}/revoke")
def revoke_share(token: str, principal: Principal = Depends(require_permission("outreach:draft"))):
    with get_db() as db:
        n = db.execute("UPDATE report_shares SET revoked_at = CURRENT_TIMESTAMP WHERE token = ? AND org_id = ? AND revoked_at IS NULL",
                       (token, principal.org_id)).rowcount
        db.commit()
    if not n:
        raise HTTPException(status_code=404, detail="Link not found")
    return {"ok": True}


def _gone() -> HTMLResponse:
    return HTMLResponse("<!doctype html><meta charset='utf-8'><title>Link not available</title><h1>This link is not available</h1>"
                        "<p>It may have expired. Ask the sender for a new one.</p>", status_code=404, headers=HEADERS)


@router.get("/a/{token}", response_class=HTMLResponse)
def view_shared_report(token: str):
    """Public. Unknown, expired and withdrawn links look the same, so nothing can be learned by guessing."""
    with get_db() as db:
        row = db.execute("""SELECT * FROM report_shares WHERE token = ? AND revoked_at IS NULL AND expires_at > CURRENT_TIMESTAMP""",
                         (token,)).fetchone()
        if not row or not _own_report(row["org_id"], row["filename"]):
            return _gone()
        db.execute("UPDATE report_shares SET views = views + 1, last_viewed_at = CURRENT_TIMESTAMP WHERE token = ?", (token,))
        db.commit()
    if row["views"] == 0:
        try:
            from workflows.inbox import WorkItemRepository
            WorkItemRepository.add(row["org_id"], "custom", "An audit report you shared was opened",
                                   f"{row['filename']} was opened for the first time.", priority=70, dedupe_key=f"report_view:{token[:16]}")
        except Exception:
            logger.exception("could not record the first view")
    html = (client_report.storage_dir / row["filename"]).read_text(encoding="utf-8")
    html = re.sub(r"<!--\s*INTERNAL_NOTES:.*?-->", "", html, flags=re.DOTALL | re.IGNORECASE)
    return HTMLResponse(html.replace("<head>", '<head><meta name="viewport" content="width=device-width, initial-scale=1">', 1), headers=HEADERS)
