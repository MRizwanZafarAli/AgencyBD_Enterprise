import uuid

from fastapi.testclient import TestClient

from api import app
from compliance import data_rights
from database.db import is_entity_suppressed
from database.db import get_db, init_db
from security.auth import SecurityService


def test_erasing_removes_the_person_keeps_counts_and_blocks_contact():
    init_db()
    org, who = f"org_er_{uuid.uuid4().hex[:6]}", f"jo-{uuid.uuid4().hex[:6]}@client.example"
    with get_db() as db:
        db.execute("INSERT INTO outreach_events (org_id, recipient_email, event_type, payload_json) VALUES (?, ?, 'sent', '{\"body\": \"hi Jo\"}')", (org, who))
        db.execute("INSERT INTO inbox_messages (org_id, sender_email, recipient_email, subject, body) VALUES (?, ?, 'me@x.example', 's', 'b')", (org, who))
        db.commit()
    c = TestClient(app)
    hdr = lambda role: {"Authorization": f"Bearer {SecurityService.create_jwt_token('u', org, role)}"}
    url = "/api/compliance/erase"
    assert c.post(url, json={"email": who, "confirm": True}, headers=hdr("growth_lead")).status_code == 403
    assert c.post(url, json={"email": who}, headers=hdr("super_admin")).status_code == 422
    out = c.post(url, json={"email": who.upper(), "confirm": True}, headers=hdr("super_admin")).json()["erased"]
    assert out["messages"] == 1 and out["send_records"] == 1
    with get_db() as db:
        row = db.execute("SELECT recipient_email, payload_json FROM outreach_events WHERE org_id = ?", (org,)).fetchone()
    assert (row["recipient_email"], row["payload_json"]) == ("erased", None)
    assert is_entity_suppressed(who)


def test_retention_is_off_by_default_and_never_shorter_than_90_days(monkeypatch):
    monkeypatch.delenv("AGENCYBD_RETENTION_DAYS", raising=False)
    assert data_rights.apply_retention() == 0
    monkeypatch.setenv("AGENCYBD_RETENTION_DAYS", "1")
    assert data_rights.retention_days() == 90
    init_db()
    org = f"org_rt_{uuid.uuid4().hex[:6]}"
    with get_db() as db:
        for at in ("datetime('now', '-200 days')", "datetime('now', '-10 days')"):
            db.execute(f"INSERT INTO inbox_messages (org_id, sender_email, recipient_email, subject, body, received_at) VALUES (?, 'a@b.example', 'c@d.example', 's', 'b', {at})", (org,))
        db.commit()
    data_rights.apply_retention()
    with get_db() as db:
        assert db.execute("SELECT COUNT(*) FROM inbox_messages WHERE org_id = ?", (org,)).fetchone()[0] == 1
