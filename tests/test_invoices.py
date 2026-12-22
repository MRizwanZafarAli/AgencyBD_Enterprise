import uuid

from fastapi.testclient import TestClient

from api import app
from database.models import LeadRepository
from security.auth import SecurityService


def test_numbering_status_rules_totals_and_permissions():
    org = f"org_inv_{uuid.uuid4().hex[:6]}"
    c = TestClient(app)
    hdr = lambda role: {"Authorization": f"Bearer {SecurityService.create_jwt_token('u', org, role)}"}
    lead = LeadRepository.create_or_get_lead(company_name="Acme", domain=f"{org}.example", org_id=org)
    body = {"lead_id": lead["id"], "amount": 500, "currency": "GBP", "description": "Site fix", "due_date": "2000-01-01"}
    a = c.post("/api/invoices", json=body, headers=hdr("growth_lead")).json()
    b = c.post("/api/invoices", json={**body, "currency": "USD", "amount": 100}, headers=hdr("growth_lead")).json()
    assert a["number"].endswith("-0001") and b["number"].endswith("-0002")
    step = lambda i, s: c.post(f"/api/invoices/{i}/status", json={"status": s}, headers=hdr("growth_lead")).status_code
    assert step(a["id"], "paid") == 409                                   # a draft has not been sent
    assert step(a["id"], "sent") == 200 and step(b["id"], "sent") == 200 and step(b["id"], "paid") == 200
    totals = c.get(f"/api/invoices?lead_id={lead['id']}", headers=hdr("auditor")).json()["totals"]
    assert totals == {"GBP": {"owed": 500.0, "overdue": 500.0, "paid": 0.0}, "USD": {"owed": 0.0, "overdue": 0.0, "paid": 100.0}}
    assert c.post("/api/invoices", json=body, headers=hdr("sdr_rep")).status_code == 403
    assert c.post("/api/invoices", json={**body, "lead_id": 999999}, headers=hdr("growth_lead")).status_code == 404
    assert c.post("/api/invoices", json={**body, "amount": -1}, headers=hdr("growth_lead")).status_code == 422
