"""A person's confirmation as the free alternative to a paid verifier: what it unlocks and what it never overrides."""

import pytest

from compliance.data_rights import erase_person
from database.db import get_db
from database.models import ContactRepository, LeadRepository
from outbound import confirm
from outbound.providers.registry import MailboxRegistry
from outbound.verify import EmailVerificationGate, VerifierVendor

ORG = "org_default"
PAGE = "https://acme.example/team"


@pytest.fixture(autouse=True)
def mail_dns(monkeypatch):
    monkeypatch.setattr("outbound.verify.lookup_mx", lambda domain: ["mx.acme.example"])
    monkeypatch.setattr("outbound.verify.configured_vendor", lambda: None)


def _say(email, org=ORG):
    return confirm.record(org, email, "tier:growth_lead", "Sara Khan", "company_website", PAGE, "acme.example")


class _Vendor(VerifierVendor):
    def __init__(self, status):
        self.status = status

    def check(self, email):
        return self.status, self.status


def test_confirmation_unlocks_only_its_own_workspace():
    gate = EmailVerificationGate()
    assert not gate.verify("dana@acme.example", ORG).is_deliverable
    _say("dana@acme.example")
    got = gate.verify("Dana@Acme.example", ORG)
    assert got.is_deliverable and got.provider == "person_confirmed" and "Sara Khan" in got.reason
    assert not gate.verify("dana@acme.example", "org_other").is_deliverable
    assert not gate.verify("dana@acme.example").is_deliverable


def test_a_vendor_no_is_never_overridden():
    _say("gone@acme.example")
    assert EmailVerificationGate(vendor=_Vendor("invalid")).verify("gone@acme.example", ORG).status == "invalid"


@pytest.mark.parametrize("basis,evidence,name", [
    ("company_website", "https://elsewhere.example/team", "Sara Khan"),
    ("company_website", "seen it", "Sara Khan"),
    ("from_contact", "yes", "Sara Khan"),
    ("guessed", PAGE, "Sara Khan"),
    ("company_website", PAGE, ""),
])
def test_a_confirmation_needs_a_name_and_real_grounds(basis, evidence, name):
    with pytest.raises(ValueError):
        confirm.record(ORG, "dana@acme.example", "u", name, basis, evidence, "acme.example")


def test_two_bounces_pause_every_confirmed_address():
    for who in ("a", "b", "c"):
        _say(f"{who}@acme.example")
    MailboxRegistry.record_event(ORG, "a@acme.example", "bounced")
    assert confirm.active(ORG, "c@acme.example")
    MailboxRegistry.record_event(ORG, "b@acme.example", "bounced")
    assert confirm.active(ORG, "c@acme.example") is None
    with pytest.raises(ValueError, match="paused"):
        _say("d@acme.example")


def test_erasing_a_person_removes_the_confirmation():
    _say("dana@acme.example")
    erase_person(ORG, "dana@acme.example")
    with get_db() as db:
        assert db.execute("SELECT COUNT(*) FROM contact_confirmations").fetchone()[0] == 0


def test_confirm_from_the_client_page(client):
    from security.auth import SecurityService

    def headers(role):
        return {"Authorization": f"Bearer {SecurityService.create_jwt_token('tier:' + role, ORG, role)}"}

    lead = LeadRepository.create_or_get_lead(company_name="Acme", domain="acme.example", source_channel="manual", org_id=ORG)
    c = ContactRepository.add_decision_maker(lead["id"], "Dana", "Lee", "Owner", "dana@acme.example", org_id=ORG)
    url = f"/api/clients/{lead['id']}/contacts/{c['id']}/confirm"
    body = {"basis": "company_website", "evidence": PAGE, "your_name": "Sara Khan"}
    assert client.post(url, json=body, headers=headers("auditor")).status_code == 403
    assert client.post(url, json=body, headers=headers("sdr_rep")).status_code == 200
    seen = client.get(f"/api/clients/{lead['id']}", headers=headers("sdr_rep")).json()["contacts"][0]
    assert seen["verification_status"] == "verified" and seen["confirmed_by"] == "Sara Khan"


def test_the_email_hub_no_longer_sends_to_any_domain_with_mail(monkeypatch):
    from routers import email_hub
    monkeypatch.setattr(email_hub, "lookup_mx", lambda domain: ["mx.acme.example"])
    assert not email_hub.evaluate_email_correctness("guess@acme.example", ORG)["is_deliverable"]
    _say("guess@acme.example")
    assert email_hub.evaluate_email_correctness("guess@acme.example", ORG)["is_deliverable"]
