"""The board follows what really happened: forward only, never out of won or lost, and a signature starts the work."""

from database.db import get_db
from database.models import ContactRepository, LeadRepository
from security.auth import SecurityService

ORG = "org_default"


def _lead(name="Acme"):
    return LeadRepository.create_or_get_lead(company_name=name, domain=f"{name.lower()}.example", source_channel="manual", org_id=ORG)["id"]


def _stage(lead_id):
    stages = LeadRepository.get_pipeline(ORG)["stages"]
    return next(k for k, v in stages.items() if any(d["id"] == lead_id for d in v["leads"]))


def _admin():
    return {"Authorization": f"Bearer {SecurityService.create_jwt_token('tier:super_admin', ORG, 'super_admin')}"}


def test_moves_forward_only_and_leaves_closed_deals_alone():
    lead = _lead()
    assert LeadRepository.advance_stage(lead, "proposal_sent", ORG, "t")
    assert not LeadRepository.advance_stage(lead, "sequence_active", ORG, "t")
    assert not LeadRepository.advance_stage(lead, "meeting_booked", "org_other", "t")
    LeadRepository.update_deal_stage(lead, "lost", ORG)
    assert not LeadRepository.advance_stage(lead, "won", ORG, "t") and _stage(lead) == "lost"


def test_a_new_contact_does_not_send_the_card_back():
    lead = _lead()
    LeadRepository.update_deal_stage(lead, "won", ORG)
    ContactRepository.add_decision_maker(lead, "Dana", "Lee", "Owner", "dana@acme.example", org_id=ORG)
    assert _stage(lead) == "won"


def test_meeting_proposal_and_signature(client):
    lead = _lead()
    res = client.post("/api/meetings", json={"lead_id": lead, "starts_at": "2030-01-05T10:00:00Z", "title": "Intro"}, headers=_admin())
    assert res.status_code == 201 and _stage(lead) == "meeting_booked"
    made = client.post("/api/proposals/create", headers=_admin(), json={"lead_id": lead, "title": "Speed work", "price_amount": 1200,
                                                                        "scope_items": ["Faster pages"]}).json()
    assert _stage(lead) == "proposal_sent"
    assert client.post(f"{made['share_path']}/accept", data={"signed_by": "Dana Lee"}).status_code == 200
    assert _stage(lead) == "won"
    bill = client.get("/api/invoices", headers=_admin()).json()["invoices"]
    assert [(b["amount"], b["status"]) for b in bill] == [(1200, "draft")]
    with get_db() as db:
        task = db.execute("SELECT * FROM work_items WHERE org_id = ? AND kind = 'handover'", (ORG,)).fetchone()
    assert "Faster pages" in task["detail"] and bill[0]["number"] in task["detail"]
    client.post(f"{made['share_path']}/accept", data={"signed_by": "Dana Lee"})
    assert len(client.get("/api/invoices", headers=_admin()).json()["invoices"]) == 1


def test_no_price_means_no_invented_invoice(client):
    lead = _lead("Beta")
    made = client.post("/api/proposals/create", headers=_admin(), json={"lead_id": lead, "title": "Audit"}).json()
    client.post(f"{made['share_path']}/accept", data={"signed_by": "Sam Roe"})
    assert client.get("/api/invoices", headers=_admin()).json()["invoices"] == []


def test_a_reply_moves_the_card_and_an_opt_out_does_not():
    from engines.native_imap_sync import imap_sync_engine
    for name, text, want in (("Gamma", "Sounds interesting, tell me more.", "sequence_active"), ("Delta", "Please unsubscribe me.", "sourced")):
        lead = _lead(name)
        who = f"dana@{name.lower()}.example"
        ContactRepository.add_decision_maker(lead, "Dana", "Lee", "Owner", who, org_id=ORG)
        imap_sync_engine.ingest_inbound_message(org_id=ORG, sender_email=who, recipient_email="us@agency.example", subject="Re: note", body=text)
        assert _stage(lead) == want
