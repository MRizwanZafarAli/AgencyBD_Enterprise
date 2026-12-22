import json
import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from api import app
from database.db import get_db, init_db
from database.models import LeadRepository
from routers.outcomes import what_works
from security.auth import SecurityService
from workflows import meetings


def test_a_reply_is_credited_to_the_last_message_before_it():
    init_db()
    org = f"org_ww_{uuid.uuid4().hex[:6]}"
    with get_db() as db:
        def sent(who, at, subject):
            db.execute("INSERT INTO outreach_events (org_id, recipient_email, event_type, payload_json, created_at) VALUES (?, ?, 'sent', ?, ?)",
                       (org, who, json.dumps({"subject": subject}), at))
        sent("a@x.example", "2026-01-01 10:00:00", "First"); sent("a@x.example", "2026-01-05 10:00:00", "Second"); sent("b@x.example", "2026-01-01 10:00:00", "First")
        for who, category in (("a@x.example", "interested"), ("b@x.example", "out_of_office")):
            db.execute("INSERT INTO inbox_messages (org_id, sender_email, recipient_email, subject, body, category, received_at) VALUES (?, ?, 'me@y.example', 's', 'b', ?, '2026-01-06 09:00:00')",
                       (org, who, category))
        db.commit()
    rows = {r["name"]: r for r in what_works(org)["by_message"]}
    assert (rows["Single email · First"]["sent"], rows["Single email · First"]["replied"]) == (2, 0)
    assert rows["Single email · Second"]["replied"] == 1 and rows["Single email · Second"]["enough"] is False


def invite(uid, start, method="REQUEST"):
    return (f"BEGIN:VCALENDAR\r\nMETHOD:{method}\r\nBEGIN:VEVENT\r\nUID:{uid}\r\nDTSTART{start}\r\nSUMMARY:Intro call\r\n"
            "ORGANIZER:mailto:booking@service.example\r\nATTENDEE;CN=Jo:mailto:jo@cli\r\n ent.example\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")


def test_invites_add_move_and_cancel_meetings_only_for_people_we_emailed():
    init_db()
    org = f"org_mt_{uuid.uuid4().hex[:6]}"
    lead = LeadRepository.create_or_get_lead(company_name="Acme", domain=f"{org}.example", org_id=org)
    with get_db() as db:
        db.execute("INSERT INTO outreach_events (org_id, lead_id, recipient_email, event_type) VALUES (?, ?, 'jo@client.example', 'sent')", (org, lead["id"]))
        db.commit()
    soon = datetime.now(timezone.utc) + timedelta(days=3)
    assert meetings.parse_invite(invite("u1", ":20300101T090000")) is None          # no time zone: not guessed
    assert meetings.parse_invite(invite("u1", ";TZID=Europe/London:20300701T090000"))["start"] == "2030-07-01T08:00:00Z"
    assert not meetings.record_invite(org, invite("u1", f":{soon:%Y%m%dT%H%M%SZ}"), {"other@x.example"})
    assert meetings.record_invite(org, invite("u1", f":{soon:%Y%m%dT%H%M%SZ}"), {"jo@client.example"})
    c = TestClient(app)
    hdr = {"Authorization": f"Bearer {SecurityService.create_jwt_token('u', org, 'growth_lead')}"}
    (m,) = c.get("/api/meetings", headers=hdr).json()["meetings"]
    assert m["company_name"] == "Acme" and m["source"] == "calendar_invite"
    assert "BEGIN:VEVENT" in c.get(f"/api/meetings/{m['id']}/invite.ics", headers=hdr).text
    meetings.record_invite(org, invite("u1", f":{soon:%Y%m%dT%H%M%SZ}", "CANCEL"), {"jo@client.example"})
    assert c.get("/api/meetings", headers=hdr).json()["meetings"] == []
    assert c.post("/api/meetings", json={"lead_id": lead["id"], "title": "x", "starts_at": "2030-01-01T10:00:00"}, headers=hdr).status_code == 422
