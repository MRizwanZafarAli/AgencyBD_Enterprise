"""
The one way an email leaves the Email Hub.

Order matters: every refusal happens before anything is sent, and a `sent` event is written only
after the mail server has accepted the message. There is no sandbox or simulated success.
"""

import json
from typing import Any, Dict, Optional

from compliance.footer import ComplianceFooterBuilder
from database.db import get_db
from database.models import LeadRepository
from outbound.providers.base import OutboundMessage
from outbound.providers.registry import MailboxRegistry
from outbound.providers.smtp import SmtpProvider
from policy.engine import PolicyEngine
from workflows import client_notes, controls


class SendRefused(Exception):
    """Nothing was sent. `status` is the HTTP status that describes why."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def own_addresses(org_id: str) -> set:
    return {m["email"].lower() for m in MailboxRegistry.list_mailboxes(org_id)}


def _pick_mailbox(org_id: str, recipient: str, mailbox_id: Optional[int]) -> Dict[str, Any]:
    if mailbox_id:
        chosen = next((m for m in MailboxRegistry.list_mailboxes(org_id) if m["id"] == mailbox_id), None)
        if not chosen or not chosen.get("is_active") or chosen.get("reputation_status") == "paused":
            raise SendRefused(409, "That mailbox is missing or paused.")
        if not chosen["has_credentials"]:
            raise SendRefused(409, f"{chosen['email']} has no SMTP settings, so nothing can be sent from it.")
        if chosen["sent_last_24h"] >= chosen["effective_daily_cap"]:
            raise SendRefused(429, f"{chosen['email']} has reached its limit of {chosen['effective_daily_cap']} a day.")
        return chosen
    chosen = MailboxRegistry.select_best_mailbox(
        org_id, recipient_domain=recipient.split("@")[-1], require_credentials=True
    )
    if not chosen:
        raise SendRefused(409, "No mailbox is ready to send. Add one with SMTP settings, or wait for the daily limit.")
    return chosen


def deliver(
    org_id: str,
    user_id: str,
    recipient: str,
    subject: str,
    body: str,
    verification: Dict[str, Any],
    country_code: str = "",
    mailbox_id: Optional[int] = None,
    lead_id: Optional[int] = None,
    recipient_name: str = "",
    company_name: str = "",
) -> Dict[str, Any]:
    """Sends one message a person with the send permission has chosen to send."""
    if controls.is_halted(org_id):
        raise SendRefused(403, "Outbound email sending is halted workspace-wide. Resume sending to proceed.")

    # A message to one of our own mailboxes is a test: there is no prospect to protect.
    is_self_test = recipient in own_addresses(org_id)
    requires_lia = False
    if not is_self_test:
        country = (country_code or "").strip().upper()
        if not country:
            raise SendRefused(400, "Set the recipient's country first. Mail rules differ by country.")
        decision = PolicyEngine.evaluate(org_id, "outbound_first_touch", {
            "recipient_email": recipient,
            "country_code": country,
            "email_verification_status": "verified" if verification.get("is_deliverable") else verification.get("status"),
        })
        if not decision.allowed:
            detail = decision.reason
            if not verification.get("is_deliverable"):
                detail = f"Email deliverability check failed ({verification.get('status')}): {verification.get('reason')}"
            raise SendRefused(422, detail)
        from compliance.country_policy import CountryComplianceEngine
        requires_lia = CountryComplianceEngine.evaluate(country).requires_lia

    mailbox = _pick_mailbox(org_id, recipient, mailbox_id)

    plain_footer, html_footer, headers = ComplianceFooterBuilder.build_footer(
        recipient_email=recipient, org_id=org_id, include_lia=requires_lia
    )
    html_body = body.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>")
    result = SmtpProvider().send(OutboundMessage(
        to_email=recipient,
        from_email=mailbox["email"],
        subject=subject,
        body_text=body + plain_footer,
        body_html=f"<div style='font-family:sans-serif;font-size:14px;line-height:1.6'>{html_body}</div>{html_footer}",
        headers=headers,
        org_id=org_id,
        lead_id=str(lead_id) if lead_id else None,
    ))

    payload = json.dumps({
        "subject": subject, "body": body, "recipient_name": recipient_name,
        "company_name": company_name, "provider": "smtp", "error": result.error, "by": user_id,
    })
    event = "sent" if result.success else "failed"
    with get_db() as db:
        if result.success:
            db.execute("UPDATE mailboxes SET sent_today = sent_today + 1 WHERE id = ?", (mailbox["id"],))
        db.execute(
            "INSERT INTO outreach_events (org_id, mailbox_id, lead_id, recipient_email, event_type, message_id, payload_json)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (org_id, mailbox["id"], lead_id, recipient, event, result.provider_message_id, payload),
        )
        if result.success and lead_id and str(user_id).startswith("user:"):    # first person to write to a client becomes its owner
            db.execute("UPDATE leads SET owner_user_id = ? WHERE id = ? AND org_id = ? AND owner_user_id IS NULL", (int(user_id[5:]), lead_id, org_id))
        db.commit()

    if not result.success:
        raise SendRefused(502, f"Not sent. The mail server did not accept it: {result.error}")

    if lead_id:
        LeadRepository.advance_stage(lead_id, "sequence_active", org_id, "email sent")
        client_notes.add(org_id, lead_id, "note", f"Email sent to {recipient} from {mailbox['email']}: {subject}",
                         None, user_id)

    return {
        "ok": True,
        "status": "sent",
        "message_id": result.provider_message_id,
        "recipient": recipient,
        "mailbox": mailbox["email"],
        "provider": "smtp",
        "message": f"Email sent to {recipient} from {mailbox['email']}.",
    }
