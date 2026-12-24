"""Meetings, typed in by hand or read from a calendar invitation that arrived by email."""

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from database.db import get_db
from database.models import LeadRepository


def _unfold(text: str) -> List[str]:
    return re.sub(r"\r?\n[ \t]", "", text).splitlines()


def parse_invite(ics: str) -> Optional[Dict[str, Any]]:
    """The first event of an iCalendar file: id, start (UTC), title, addresses and whether it is a cancellation. None if unusable."""
    method, inside, event, people = "", False, {}, set()
    for line in _unfold(ics):
        name, _, value = line.partition(":")
        key, *params = name.split(";")
        key = key.upper()
        if key == "METHOD":
            method = value.strip().upper()
        elif key == "BEGIN" and value.strip().upper() == "VEVENT":
            inside = True
        elif key == "END" and value.strip().upper() == "VEVENT":
            break
        elif inside and key in ("ATTENDEE", "ORGANIZER"):
            found = re.search(r"mailto:([^;\s]+@[^;\s]+)", line, re.IGNORECASE)
            if found:
                people.add(found.group(1).lower())
        elif inside and key in ("UID", "SUMMARY", "STATUS"):
            event[key] = value.strip()
        elif inside and key == "DTSTART":
            zone = next((p.split("=", 1)[1].strip('"') for p in params if p.upper().startswith("TZID=")), None)
            raw = value.strip()
            try:
                if raw.endswith("Z"):
                    at = datetime.strptime(raw, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
                elif zone:
                    at = datetime.strptime(raw, "%Y%m%dT%H%M%S").replace(tzinfo=ZoneInfo(zone))
                else:
                    continue                                  # a time without a zone would be a guess
            except (ValueError, ZoneInfoNotFoundError):
                continue
            event["start"] = at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not event.get("UID") or not event.get("start"):
        return None
    return {"uid": event["UID"][:300], "start": event["start"], "title": event.get("SUMMARY", "Meeting")[:200], "people": people,
            "cancelled": method == "CANCEL" or event.get("STATUS", "").upper() == "CANCELLED"}


def record_invite(org_id: str, ics: str, contacted: Set[str]) -> bool:
    """Saves a meeting with someone we have emailed, linked to their client record. Returns True when something changed."""
    invite = parse_invite(ics)
    if not invite:
        return False
    who = next(iter(sorted(invite["people"] & contacted)), None)
    if not who:
        return False
    with get_db() as db:
        lead = db.execute("""SELECT dm.lead_id AS id FROM decision_makers dm JOIN leads l ON l.id = dm.lead_id WHERE l.org_id = ? AND LOWER(dm.email) = ?
                             UNION SELECT lead_id FROM outreach_events WHERE org_id = ? AND LOWER(recipient_email) = ? AND lead_id IS NOT NULL
                             UNION SELECT lead_id FROM sequence_enrollments WHERE org_id = ? AND LOWER(recipient_email) = ? AND lead_id IS NOT NULL
                             LIMIT 1""", (org_id, who, org_id, who, org_id, who)).fetchone()
        if not lead:
            return False
        old = db.execute("SELECT id FROM meeting_bookings WHERE org_id = ? AND ical_uid = ?", (org_id, invite["uid"])).fetchone()
        status = "cancelled" if invite["cancelled"] else "booked"
        if old:
            db.execute("UPDATE meeting_bookings SET booking_time = ?, status = ?, title = ? WHERE id = ?",
                       (invite["start"], status, invite["title"], old["id"]))
        elif invite["cancelled"]:
            return False
        else:
            db.execute("""INSERT INTO meeting_bookings (org_id, lead_id, booking_time, cal_link, founder_prep_brief, ical_uid, status, title,
                          attendee_email, source) VALUES (?, ?, ?, '', '', ?, 'booked', ?, ?, 'calendar_invite')""",
                       (org_id, lead["id"], invite["start"], invite["uid"], invite["title"], who))
        db.commit()
    if not invite["cancelled"]:
        LeadRepository.advance_stage(lead["id"], "meeting_booked", org_id, "calendar invitation")
    return True
