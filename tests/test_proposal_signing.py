"""A proposal is signed once, in time, and signing really moves the deal to won."""

import uuid

import pytest
from fastapi.testclient import TestClient

from api import app
from database.db import get_db, init_db
from database.models import LeadRepository
from security.auth import SecurityService


@pytest.fixture
def setup():
    init_db()
    org = f"org_sign_{uuid.uuid4().hex[:8]}"
    client = TestClient(app)
    hdr = {"Authorization": f"Bearer {SecurityService.create_jwt_token('lead', org, 'growth_lead')}"}
    lead = LeadRepository.create_or_get_lead(company_name="Acme", domain=f"{org}.example", org_id=org)

    def create(**extra):
        return client.post("/api/proposals/create", headers=hdr, json={
            "lead_id": lead["id"], "title": "Site fix", "scope_items": ["Fix titles"], "price_amount": 500, **extra})

    return client, org, lead, create


def _status(org, lead):
    return LeadRepository.get_lead(lead["id"], org)["status"]


def test_signing_marks_the_deal_won_and_keeps_evidence(setup):
    client, org, lead, create = setup
    path = create().json()["share_path"]
    assert client.post(f"{path}/accept", data={"signed_by": "Dana Lee"}).status_code == 200
    assert _status(org, lead) == "won"
    with get_db() as db:
        row = db.execute("SELECT * FROM interactive_proposals WHERE org_id = ?", (org,)).fetchone()
    assert row["signed_by"] == "Dana Lee" and len(row["terms_sha256"]) == 64 and row["signed_ip"]


def test_a_signature_cannot_be_replaced(setup):
    client, org, _, create = setup
    path = create().json()["share_path"]
    client.post(f"{path}/accept", data={"signed_by": "Dana Lee"})
    assert client.post(f"{path}/accept", data={"signed_by": "Someone Else"}).status_code == 409
    with get_db() as db:
        assert db.execute("SELECT signed_by FROM interactive_proposals WHERE org_id = ?", (org,)).fetchone()[0] == "Dana Lee"


def test_an_old_proposal_cannot_be_signed(setup):
    client, org, lead, create = setup
    path = create().json()["share_path"]
    with get_db() as db:
        db.execute("UPDATE interactive_proposals SET created_at = datetime('now', '-31 days') WHERE org_id = ?", (org,))
        db.commit()
    assert "expired" in client.get(path).text
    assert client.post(f"{path}/accept", data={"signed_by": "Dana Lee"}).status_code == 410
    assert _status(org, lead) != "won"


def test_booking_link_must_be_a_web_address(setup):
    *_, create = setup
    assert create(booking_link="javascript:alert(1)").status_code == 422
