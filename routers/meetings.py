"""Upcoming meetings: list, add by hand, cancel, and download as a calendar file."""

import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from database.db import get_db
from database.models import LeadRepository
from security.auth import Principal, require_permission

router = APIRouter(tags=["Meetings"])


class MeetingCreate(BaseModel):
    lead_id: int
    starts_at: datetime
    title: str = Field(..., min_length=1, max_length=200)


@router.get("/api/meetings")
def list_meetings(lead_id: Optional[int] = None, principal: Principal = Depends(require_permission("leads:read"))):
    """Meetings from an hour ago onwards; for one client, all of them."""
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with get_db() as db:
        rows = db.execute("""SELECT m.id, m.lead_id, m.booking_time AS starts_at, m.title, m.status, m.source, m.attendee_email, l.company_name
                             FROM meeting_bookings m JOIN leads l ON l.id = m.lead_id AND l.org_id = ?
                             WHERE (? IS NOT NULL AND m.lead_id = ?) OR (? IS NULL AND m.status = 'booked' AND m.booking_time >= ?)
                             ORDER BY m.booking_time LIMIT 100""", (principal.org_id, lead_id, lead_id, lead_id, since)).fetchall()
    return {"meetings": [dict(r) for r in rows]}


@router.post("/api/meetings", status_code=201)
def add_meeting(req: MeetingCreate, principal: Principal = Depends(require_permission("leads:create"))):
    if req.starts_at.tzinfo is None:
        raise HTTPException(status_code=422, detail="The time needs a time zone.")
    start = req.starts_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with get_db() as db:
        if not db.execute("SELECT 1 FROM leads WHERE id = ? AND org_id = ?", (req.lead_id, principal.org_id)).fetchone():
            raise HTTPException(status_code=404, detail="Client not found")
        cur = db.execute("""INSERT INTO meeting_bookings (org_id, lead_id, booking_time, cal_link, founder_prep_brief, status, title, source)
                            VALUES (?, ?, ?, '', '', 'booked', ?, 'manual')""", (principal.org_id, req.lead_id, start, req.title.strip()))
        db.commit()
    LeadRepository.advance_stage(req.lead_id, "meeting_booked", principal.org_id, "meeting added")
    return {"id": cur.lastrowid, "starts_at": start}


def _own(db, meeting_id: int, org_id: str):
    row = db.execute("""SELECT m.* FROM meeting_bookings m JOIN leads l ON l.id = m.lead_id AND l.org_id = ? WHERE m.id = ?""",
                     (org_id, meeting_id)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Meeting not found")
    return row


@router.post("/api/meetings/{meeting_id}/cancel")
def cancel_meeting(meeting_id: int, principal: Principal = Depends(require_permission("leads:create"))):
    with get_db() as db:
        _own(db, meeting_id, principal.org_id)
        db.execute("UPDATE meeting_bookings SET status = 'cancelled' WHERE id = ?", (meeting_id,))
        db.commit()
    return {"ok": True}


@router.get("/api/meetings/{meeting_id}/invite.ics")
def meeting_file(meeting_id: int, principal: Principal = Depends(require_permission("leads:read"))):
    with get_db() as db:
        row = _own(db, meeting_id, principal.org_id)
    try:
        at = datetime.strptime(row["booking_time"], "%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, TypeError):
        raise HTTPException(status_code=409, detail="This meeting has no exact time.")
    title = re.sub(r"[\r\n]+", " ", row["title"] or "Meeting").replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;")
    body = "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//AgencyBD//EN", "BEGIN:VEVENT", f"UID:{row['ical_uid'] or f'agencybd-{meeting_id}'}",
                        f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}", f"DTSTART:{at:%Y%m%dT%H%M%SZ}",
                        f"DTEND:{at + timedelta(minutes=30):%Y%m%dT%H%M%SZ}", f"SUMMARY:{title}", "END:VEVENT", "END:VCALENDAR", ""])
    return Response(body, media_type="text/calendar", headers={"Content-Disposition": f'attachment; filename="meeting-{meeting_id}.ics"'})
