"""An email counts as sent only when a mail server accepted it, and only a sender can send."""

import uuid

import pytest
from fastapi.testclient import TestClient

from api import app
from database.db import get_db, init_db
from outbound.providers.base import SendResult
from outbound.providers.registry import MailboxRegistry
from outbound.providers.smtp import SmtpProvider
from security.auth import SecurityService

GOOD = {"syntax_valid": True, "is_disposable": False, "is_spamtrap": False, "is_suppressed": False,
        "is_deliverable": True, "status": "verified", "reason": "ok", "mx_records": ["mx.test"]}


@pytest.fixture
def org(monkeypatch):
    init_db()
    # The fake mail host does not resolve; the host safety check has its own tests.
    monkeypatch.setattr("net.fetcher.SafeFetcher.resolve_and_validate_hostname", lambda *a, **k: "203.0.113.1")
    monkeypatch.setattr("routers.email_hub.evaluate_email_correctness", lambda *a, **k: dict(GOOD))
    return f"org_gw_{uuid.uuid4().hex[:8]}"


@pytest.fixture
def client():
    return TestClient(app)


def _as(role, org_id):
    return {"Authorization": f"Bearer {SecurityService.create_jwt_token(role, org_id, role)}"}


def _mailbox(org_id, cap=20):
    return MailboxRegistry.register_mailbox(
        org_id=org_id, email=f"me@{org_id}.example", display_name="Me", daily_cap=cap, skip_warmup=True,
        smtp_host="smtp.example.com", smtp_username="me", smtp_password="test-only",
    )


def _smtp(monkeypatch, ok):
    calls = []

    def fake(self, message):
        calls.append(message.to_email)
        return SendResult(success=ok, provider="smtp", status="sent" if ok else "failed",
                          provider_message_id="<id@test>" if ok else None, error=None if ok else "connection refused")

    monkeypatch.setattr(SmtpProvider, "send", fake)
    return calls


def _count(org_id, event):
    with get_db() as db:
        return db.execute("SELECT COUNT(*) FROM outreach_events WHERE org_id = ? AND event_type = ?",
                          (org_id, event)).fetchone()[0]


BODY = {"to_email": "buyer@acme.example", "subject": "A short idea", "body": "Hello, one idea for your site.",
        "country_code": "US"}


def test_failed_smtp_is_an_error_and_is_never_counted_as_sent(client, org, monkeypatch):
    _mailbox(org)
    _smtp(monkeypatch, ok=False)
    res = client.post("/api/email/send", json=BODY, headers=_as("growth_lead", org))
    assert res.status_code == 502
    assert "Not sent" in res.json()["detail"]
    assert _count(org, "sent") == 0
    assert _count(org, "failed") == 1


def test_no_mailbox_means_nothing_is_sent_and_none_is_invented(client, org, monkeypatch):
    calls = _smtp(monkeypatch, ok=True)
    res = client.post("/api/email/send", json=BODY, headers=_as("growth_lead", org))
    assert res.status_code == 409
    assert calls == []
    assert MailboxRegistry.list_mailboxes(org) == []


def test_sales_rep_can_draft_but_cannot_send_by_any_route(client, org, monkeypatch):
    _mailbox(org)
    calls = _smtp(monkeypatch, ok=True)
    rep = _as("sdr_rep", org)
    assert client.post("/api/email/send", json=BODY, headers=rep).status_code == 403
    draft = client.post("/api/email/send", json={**BODY, "as_draft": True}, headers=rep).json()["draft_id"]
    assert client.post(f"/api/email/drafts/{draft}/send", headers=rep).status_code == 403
    bulk = {"recipients": [{"email": "buyer@acme.example"}], "subject": "Hi", "body": "Hello there, an idea.",
            "country_code": "US", "as_draft": False}
    assert client.post("/api/email/bulk-send", json=bulk, headers=rep).status_code == 403
    assert calls == []


def test_approved_draft_is_sent_once_and_shows_on_the_client(client, org, monkeypatch):
    _mailbox(org)
    calls = _smtp(monkeypatch, ok=True)
    from database.models import LeadRepository
    lead = LeadRepository.create_or_get_lead(company_name="Acme", domain=f"{org}.acme.example", org_id=org)
    draft = client.post("/api/email/send", json={**BODY, "lead_id": lead["id"], "as_draft": True},
                        headers=_as("sdr_rep", org)).json()["draft_id"]
    lead_hdr = _as("growth_lead", org)
    assert client.post(f"/api/email/drafts/{draft}/send", headers=lead_hdr).status_code == 200
    assert client.post(f"/api/email/drafts/{draft}/send", headers=lead_hdr).status_code == 409
    assert calls == ["buyer@acme.example"]
    with get_db() as db:
        note = db.execute("SELECT body FROM client_notes WHERE org_id = ? AND lead_id = ?", (org, lead["id"])).fetchone()
    assert note and "buyer@acme.example" in note["body"]


def test_failed_draft_send_stays_in_the_queue(client, org, monkeypatch):
    _mailbox(org)
    _smtp(monkeypatch, ok=False)
    hdr = _as("growth_lead", org)
    draft = client.post("/api/email/send", json={**BODY, "as_draft": True}, headers=hdr).json()["draft_id"]
    assert client.post(f"/api/email/drafts/{draft}/send", headers=hdr).status_code == 502
    with get_db() as db:
        status = db.execute("SELECT status FROM outbound_drafts WHERE id = ?", (draft,)).fetchone()["status"]
    assert status == "pending_approval"


def test_unknown_country_is_never_sent(client, org, monkeypatch):
    _mailbox(org)
    calls = _smtp(monkeypatch, ok=True)
    res = client.post("/api/email/send", json={**BODY, "country_code": ""}, headers=_as("growth_lead", org))
    assert res.status_code == 400
    assert calls == []


def test_daily_limit_applies_to_a_chosen_mailbox(client, org, monkeypatch):
    box = _mailbox(org, cap=1)
    calls = _smtp(monkeypatch, ok=True)
    hdr = _as("growth_lead", org)
    body = {**BODY, "from_mailbox_id": box["id"]}
    assert client.post("/api/email/send", json=body, headers=hdr).status_code == 200
    assert client.post("/api/email/send", json=body, headers=hdr).status_code == 429
    assert len(calls) == 1


def test_auto_send_policy_never_lets_a_sales_rep_send(client, org, monkeypatch):
    from policy.engine import PolicyEngine
    from outbound.verify import EmailVerificationGate
    _mailbox(org)
    calls = _smtp(monkeypatch, ok=True)
    PolicyEngine.set_tenant_policy(org, "outbound_first_touch", "L3")

    class Verified:
        status, is_deliverable, reason = "verified", True, "ok"

    monkeypatch.setattr(EmailVerificationGate, "verify", lambda self, email, org_id=None: Verified())
    res = client.post("/api/outbound/sequence/step", headers=_as("sdr_rep", org), json={
        "recipient_email": "buyer@acme.example", "country_code": "US", "subject": "Idea",
        "body": "A body that is long enough to pass.", "step_number": 1})
    assert res.status_code == 200
    assert res.json()["status"] == "pending_approval"
    assert calls == []
