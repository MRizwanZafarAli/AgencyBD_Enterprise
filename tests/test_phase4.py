import uuid
from datetime import date

from fastapi.testclient import TestClient

from api import app
from database.db import get_db, init_db
from database.models import LeadRepository
from security.auth import SecurityService
from workflows.later import follow_up_date


def test_follow_up_date_needs_both_a_request_and_a_time():
    today = date(2026, 1, 1)
    assert follow_up_date("Please get back to me next month.", today) == date(2026, 1, 31)
    assert follow_up_date("Can you call in two weeks?", today) == date(2026, 1, 15)
    for text in ("We launched in two weeks.", "Do not contact me next year.", "Thanks, sounds good.", ""):
        assert follow_up_date(text, today) is None


def test_monthly_report_and_client_page():
    init_db()
    org = f"org_p4_{uuid.uuid4().hex[:6]}"
    lead = LeadRepository.create_or_get_lead(company_name="Acme <b>", domain=f"{org}.example", org_id=org)
    c = TestClient(app)
    hdr = {"Authorization": f"Bearer {SecurityService.create_jwt_token('u', org, 'growth_lead')}"}
    url = f"/api/clients/{lead['id']}/monthly-report"
    assert c.post(url, headers=hdr).status_code == 409                          # no history, no claim
    with get_db() as db:
        def run(score, at, checks):
            rid = db.execute("INSERT INTO audit_runs (org_id, domain, overall_score, created_at) VALUES (?, ?, ?, ?)", (org, f"{org}.example", score, at)).lastrowid
            for check in checks:
                db.execute("INSERT INTO audit_findings (org_id, audit_run_id, category, check_id, severity, finding) VALUES (?, ?, 'seo', ?, 'high', ?)",
                           (org, rid, check, f"{check} problem"))
        run(50, "2026-01-01 10:00:00", ["a", "b"])
        run(70, "2026-02-01 10:00:00", ["b", "c"])
        db.execute("INSERT INTO invoices (org_id, lead_id, number, description, amount, status, due_date) VALUES (?, ?, 'INV-1', 'secret draft', 5, 'draft', '2030-01-01')", (org, lead["id"]))
        db.execute("INSERT INTO invoices (org_id, lead_id, number, description, amount, status, due_date) VALUES (?, ?, 'INV-2', 'sent work', 9, 'sent', '2030-01-01')", (org, lead["id"]))
        db.commit()
    made = c.post(url, headers=hdr).json()
    assert (made["fixed"], made["new"], made["open"]) == (1, 1, 1)
    link = c.post(f"/api/clients/{lead['id']}/portal-link", headers=hdr).json()
    page = c.get(link["path"])
    assert page.status_code == 200 and "sent work" in page.text and "secret draft" not in page.text and "Acme <b>" not in page.text
    assert made["html_filename"] not in page.text                               # a report appears only once shared
    share = c.post("/api/reports/share", json={"filename": made["html_filename"]}, headers=hdr).json()
    assert share["path"] in c.get(link["path"]).text
    c.delete(f"/api/clients/{lead['id']}/portal-link", headers=hdr)
    assert c.get(link["path"]).status_code == 404


def test_an_ask_me_later_reply_creates_one_dated_task():
    from engines.native_imap_sync import imap_sync_engine
    init_db()
    org = f"org_al_{uuid.uuid4().hex[:6]}"
    lead = LeadRepository.create_or_get_lead(company_name="Later Co", domain=f"{org}.example", org_id=org)
    who = f"jo@{org}.example"
    with get_db() as db:
        db.execute("INSERT INTO outreach_events (org_id, lead_id, recipient_email, event_type) VALUES (?, ?, ?, 'sent')", (org, lead["id"], who))
        db.commit()
    imap_sync_engine.ingest_inbound_message(org_id=org, mailbox_id=1, sender_email=who, recipient_email="me@agency.example", subject="Re: hello",
                                                  body="Busy now, please get back to me next month.\n\n> can we talk in two weeks?")
    with get_db() as db:
        tasks = db.execute("SELECT body, due_date FROM client_notes WHERE org_id = ? AND kind = 'task'", (org,)).fetchall()
    assert len(tasks) == 1 and "next month" in tasks[0]["body"] and "two weeks" not in tasks[0]["body"]


def test_a_brand_new_database_upgrades_without_errors(tmp_path, monkeypatch, caplog):
    import database.db as dbm
    monkeypatch.setattr(dbm, "DB_PATH", tmp_path / "new.db")
    with caplog.at_level("ERROR", logger="AgencyBD.db"):
        dbm.init_db()
    assert not [r.getMessage() for r in caplog.records]
    import sqlite3
    names = {r[0] for r in sqlite3.connect(tmp_path / "new.db").execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert {"idx_leads_org_domain", "idx_dm_org_email"} <= names
