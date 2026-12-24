"""
Sovereign Two-Way IMAP Master Inbox Sync & Auto-Reply Triage Engine.
Polls configured IMAP mailboxes, matches replies to outbound sequences/leads,
auto-pauses active sequences on reply, classifies intent via ReplyAgent,
auto-suppresses opt-outs, and stores unified thread messages in `inbox_messages`.
"""

import imaplib
import logging
from email.utils import parseaddr
from typing import Any, Dict, List, Optional

from agents.inbound_webhook_router import InboundWebhookRouter
from agents.reply_agent import ReplyAgent
from core.hooks import event_bus
from database.db import get_db
from database.models import LeadRepository
from net.validate import is_valid_hostname
from workflows import client_notes, later
from core import errorlog

logger = logging.getLogger("AgencyBD.imap_sync")

HOOK_INBOUND_REPLY = "on_inbound_reply"


class NativeImapSyncEngine:
    """Two-way Master Inbox synchronization over IMAP/TLS."""

    def __init__(self) -> None:
        self.reply_agent = ReplyAgent()

    def ingest_inbound_message(
        self,
        *,
        org_id: str,
        sender_email: str,
        recipient_email: str,
        subject: str,
        body: str,
        mailbox_id: Optional[int] = None,
        message_id: Optional[str] = None,
        in_reply_to: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Normalizes, triages, stops active sequences, and persists an inbound reply."""
        clean_sender = parseaddr(sender_email)[1].strip().lower() or sender_email.strip().lower()
        clean_recipient = parseaddr(recipient_email)[1].strip().lower() or recipient_email.strip().lower()

        lead_id: Optional[int] = None
        company_name = ""
        with get_db() as conn:
            # Deduplicate by Message-ID if already synced
            if message_id:
                existing = conn.execute(
                    "SELECT id FROM inbox_messages WHERE org_id = ? AND message_id = ?",
                    (org_id, message_id),
                ).fetchone()
                if existing:
                    return {"status": "duplicate", "id": existing["id"]}

            # Match lead by contact email or previous outbound events
            row = conn.execute(
                """
                SELECT dm.lead_id, l.company_name
                FROM decision_makers dm
                JOIN leads l ON l.id = dm.lead_id
                WHERE LOWER(dm.email) = ? AND l.org_id = ?
                LIMIT 1
                """,
                (clean_sender, org_id),
            ).fetchone()
            if row:
                lead_id = row["lead_id"]
                company_name = row["company_name"] or ""
            else:
                enr = conn.execute(
                    "SELECT lead_id FROM sequence_enrollments WHERE LOWER(recipient_email) = ? AND org_id = ? AND lead_id IS NOT NULL ORDER BY id DESC LIMIT 1",
                    (clean_sender, org_id),
                ).fetchone()
                if enr:
                    lead_id = enr["lead_id"]
                else:
                    try:
                        ev = conn.execute(
                            "SELECT lead_id FROM outreach_events WHERE LOWER(recipient_email) = ? ORDER BY id DESC LIMIT 1",
                            (clean_sender,),
                        ).fetchone()
                        if ev:
                            lead_id = ev["lead_id"]
                    except Exception:
                        errorlog.ignored("engines.native_imap_sync:ingest_inbound_message")

            # Auto-pause any active sequence enrollments for this recipient
            conn.execute(
                """
                UPDATE sequence_enrollments
                SET status = 'replied'
                WHERE org_id = ? AND LOWER(recipient_email) = ? AND status IN ('active', 'awaiting_approval')
                """,
                (org_id, clean_sender),
            )
            conn.commit()

        triage = self.reply_agent.handle_inbound_reply(
            raw_body=body,
            sender_email=clean_sender,
            org_id=org_id,
            lead_id=lead_id,
            company_name=company_name,
        )

        # Global Suppression Guard: immediately suppress on unsubscribe reply
        cat_lower = str(triage.get("category") or "").lower()
        body_lower = InboundWebhookRouter.strip_email_quotes(body or "").lower()
        if cat_lower == "unsubscribe" or any(p in body_lower for p in ("unsubscribe", "opt out", "opt-out", "remove me from")):
            from compliance.suppression import KeyedSuppressionVault
            KeyedSuppressionVault.suppress(
                clean_sender,
                entity_type="email",
                reason="inbound_unsubscribe",
                source="master_inbox",
                org_id=org_id,
            )
            with get_db() as conn:
                conn.execute(
                    "UPDATE sequence_enrollments SET status = 'stopped', stop_reason = 'unsubscribed' "
                    "WHERE org_id = ? AND LOWER(recipient_email) = ?",
                    (org_id, clean_sender),
                )
                conn.commit()

        if lead_id and cat_lower != "unsubscribe":
            if not any(p in body_lower for p in ("unsubscribe", "opt out", "opt-out", "remove me from")):
                LeadRepository.advance_stage(lead_id, "sequence_active", org_id, "they replied")
            own_words = InboundWebhookRouter.strip_email_quotes(body or "")
            due = later.follow_up_date(own_words)
            if due:
                try:
                    client_notes.add(org_id, lead_id, "task", f"They asked to be contacted later: {own_words[:300]}", due.isoformat(), "reply_reader")
                except Exception:
                    logger.exception("could not create the follow-up task")

        with get_db() as conn:
            cur = conn.execute(
                """
                INSERT INTO inbox_messages
                (org_id, mailbox_id, lead_id, direction, sender_email, recipient_email, subject, body,
                 category, sentiment, auto_reply_draft, message_id, in_reply_to, status)
                VALUES (?, ?, ?, 'inbound', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'unread')
                """,
                (
                    org_id,
                    mailbox_id,
                    lead_id,
                    clean_sender,
                    clean_recipient,
                    subject,
                    body,
                    triage.get("category", "generic"),
                    triage.get("sentiment", "neutral"),
                    triage.get("draft_response") or "",
                    message_id,
                    in_reply_to,
                ),
            )
            msg_row_id = cur.lastrowid
            conn.commit()

        try:
            event_bus.emit(
                HOOK_INBOUND_REPLY,
                {
                    "org_id": org_id,
                    "inbox_message_id": msg_row_id,
                    "lead_id": lead_id,
                    "sender_email": clean_sender,
                    "category": triage.get("category"),
                    "sentiment": triage.get("sentiment"),
                },
            )
        except Exception:
            errorlog.ignored("engines.native_imap_sync:ingest_inbound_message")

        return {
            "status": "ingested",
            "id": msg_row_id,
            "lead_id": lead_id,
            "triage": triage,
        }

    def sync_imap_mailbox(
        self,
        *,
        org_id: str,
        imap_host: str,
        imap_port: int,
        username: str,
        password: str,
        mailbox_email: str,
        mailbox_id: Optional[int] = None,
        limit: int = 20,          # kept for the API; reading is capped in replywatch
    ) -> Dict[str, Any]:
        """Reads replies from contacted addresses, without changing anything in the mailbox."""
        if not is_valid_hostname(imap_host):
            raise ValueError(f"Invalid IMAP hostname: {imap_host}")

        from workflows import replywatch
        client = imaplib.IMAP4_SSL(imap_host, int(imap_port), timeout=20)
        try:
            client.login(username, password)
            counts = replywatch.read(client, org_id, mailbox_id, mailbox_email, None)["counts"]
        finally:
            try:
                client.logout()
            except Exception:
                errorlog.ignored("engines.native_imap_sync:sync_imap_mailbox")
        return {"ok": True, "synced_count": counts["reply"] + counts["auto_reply"] + counts["bounce"], "counts": counts}


imap_sync_engine = NativeImapSyncEngine()
