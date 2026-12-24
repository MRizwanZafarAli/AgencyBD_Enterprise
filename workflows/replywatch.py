"""Reads replies to OUR outreach from a sending mailbox, so follow-ups stop by themselves.

Safety: the mailbox is opened read-only and fetched with BODY.PEEK (nothing is marked read, moved or deleted). Only messages from an address this
workspace has actually emailed are stored; everything else in the mailbox is skipped without being saved. Opt-in per mailbox."""

import email
import email.policy
import imaplib
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Set

from agents.inbound_webhook_router import InboundWebhookRouter
from database.db import get_db
from net.fetcher import SafeFetcher
from security.crypto import decrypt_secret
from core import errorlog

logger = logging.getLogger("AgencyBD.replywatch")

FIRST_LOOK_DAYS = 14
MAX_PER_POLL = 100
FETCH_BYTES = 120_000
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
KNOWN_IMAP = {"smtp.gmail.com": "imap.gmail.com", "smtp.office365.com": "outlook.office365.com", "smtp-mail.outlook.com": "outlook.office365.com"}
AUTO_SUBJECT = re.compile(r"^\s*(automatic reply|auto[- ]?reply|out of (the )?office|autoreply)", re.IGNORECASE)
ADDRESS = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def imap_host_for(smtp_host: str) -> str:
    host = (smtp_host or "").strip().lower()
    return KNOWN_IMAP.get(host) or (("imap." + host[5:]) if host.startswith("smtp.") else host)


def connect_tls(host: str, port: int, user: str, password: str) -> imaplib.IMAP4:
    SafeFetcher.resolve_and_validate_hostname(host)          # a mail host is a network address like any other: no internal targets
    box = imaplib.IMAP4_SSL(host, port, timeout=20)
    box.login(user, password)
    return box


def contacted_addresses(org_id: str) -> Set[str]:
    with get_db() as db:
        rows = db.execute("""SELECT LOWER(recipient_email) FROM outreach_events WHERE org_id = ? AND event_type = 'sent'
                             UNION SELECT LOWER(recipient_email) FROM sequence_enrollments WHERE org_id = ?""", (org_id, org_id)).fetchall()
    return {r[0] for r in rows if r[0]}


def body_of(msg: email.message.Message) -> str:
    """The text a person wrote. HTML-only mail has its quoted history and tags removed."""
    part = msg.get_body(preferencelist=("plain", "html")) if hasattr(msg, "get_body") else None
    if part is None:
        return ""
    try:
        text = part.get_content()
    except (LookupError, ValueError):
        text = (part.get_payload(decode=True) or b"").decode("utf-8", errors="replace")
    if part.get_content_type() == "text/html":
        text = re.sub(r"(?is)<(blockquote|style|script)\b.*?</\1>", " ", text)
        text = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", text)
        text = re.sub(r"<[^>]+>", " ", text)
    return text.strip()


def _is_auto_reply(msg: email.message.Message) -> bool:
    auto = str(msg.get("Auto-Submitted", "")).strip().lower()
    return bool((auto and auto != "no") or msg.get("X-Autoreply") or str(msg.get("Precedence", "")).lower() == "auto_reply"
                or AUTO_SUBJECT.match(str(msg.get("Subject", ""))))


def _stop(org_id: str, address: str, status: str, reason: str) -> None:
    """Ends every follow-up for this address, including ones already waiting for a person to approve them."""
    with get_db() as db:
        db.execute("""UPDATE sequence_enrollments SET status = ?, stop_reason = ?
                      WHERE org_id = ? AND LOWER(recipient_email) = ? AND status IN ('active', 'awaiting_approval')""", (status, reason, org_id, address))
        db.execute("""UPDATE outbound_drafts SET status = 'rejected', decided_at = CURRENT_TIMESTAMP
                      WHERE org_id = ? AND LOWER(recipient_email) = ? AND status = 'pending_approval' AND enrollment_id IS NOT NULL""", (org_id, address))
        db.commit()


def _bounce(org_id: str, msg: email.message.Message, raw: bytes, contacted: Set[str]) -> int:
    """A delivery report for a permanent failure: stop writing to that address. Temporary failures (4.x.x) are ignored."""
    text = raw.decode("utf-8", errors="replace")
    if not re.search(r"(?im)^Status:\s*5\.\d+\.\d+|\b55[0-4][ -]5\.\d+\.\d+", text):
        return 0
    failed = re.findall(r"(?im)^(?:Final|Original)-Recipient:[^;]*;\s*(\S+)", text) or ADDRESS.findall(text)
    hits = {a.strip("<>").lower() for a in failed} & contacted
    from compliance.suppression import KeyedSuppressionVault
    from outbound.providers.registry import MailboxRegistry
    for address in hits:
        KeyedSuppressionVault.suppress(address, entity_type="email", reason="hard_bounce", source="reply_watch", org_id=org_id)
        MailboxRegistry.record_event(org_id=org_id, recipient_email=address, event_type="bounced", payload={"subject": str(msg.get("Subject", ""))[:200]})
        _stop(org_id, address, "stopped", "bounced")
        with get_db() as db:
            db.execute("UPDATE decision_makers SET verification_status = 'invalid', mx_verified = 0 WHERE org_id = ? AND LOWER(email) = ?", (org_id, address))
            db.commit()
    return len(hits)


def _invite(org_id: str, msg: email.message.Message, contacted: Set[str]) -> None:
    """A calendar invitation (including one a booking service sends on a prospect's behalf) becomes a meeting."""
    from workflows import meetings
    for part in msg.walk():
        if part.get_content_type() == "text/calendar":
            try:
                meetings.record_invite(org_id, part.get_content(), contacted)
            except (LookupError, ValueError):
                logger.warning("unreadable calendar invitation")
            return


def handle(org_id: str, mailbox_id: Optional[int], mailbox_email: str, raw: bytes, contacted: Set[str]) -> str:
    """One message. Returns 'reply', 'auto_reply', 'bounce', 'duplicate' or 'ignored'."""
    from engines.native_imap_sync import imap_sync_engine
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    sender = (ADDRESS.findall(str(msg.get("From", ""))) or [""])[-1].lower()
    if sender.split("@")[0] in ("mailer-daemon", "postmaster"):
        return "bounce" if _bounce(org_id, msg, raw, contacted) else "ignored"
    _invite(org_id, msg, contacted)
    if sender not in contacted:
        return "ignored"
    message_id = str(msg.get("Message-ID", "")).strip() or None
    subject = str(msg.get("Subject", "")) or "(no subject)"
    body = body_of(msg) or "(empty message)"
    if _is_auto_reply(msg):                                  # they have not answered: keep the follow-ups, just show it
        with get_db() as db:
            if message_id and db.execute("SELECT 1 FROM inbox_messages WHERE org_id = ? AND message_id = ?", (org_id, message_id)).fetchone():
                return "duplicate"
            db.execute("""INSERT INTO inbox_messages (org_id, mailbox_id, direction, sender_email, recipient_email, subject, body, category, sentiment,
                          message_id, status) VALUES (?, ?, 'inbound', ?, ?, ?, ?, 'out_of_office', 'neutral', ?, 'unread')""",
                       (org_id, mailbox_id, sender, mailbox_email, subject, body, message_id))
            db.commit()
        return "auto_reply"
    res = imap_sync_engine.ingest_inbound_message(org_id=org_id, mailbox_id=mailbox_id, sender_email=sender, recipient_email=mailbox_email,
                                                  subject=subject, body=body, message_id=message_id,
                                                  in_reply_to=str(msg.get("In-Reply-To", "")).strip() or None)
    if res.get("status") == "duplicate":
        return "duplicate"
    _stop(org_id, sender, "replied", "replied")
    return "reply"


def _uids(box, last_uid: Optional[int], now: datetime) -> List[int]:
    if last_uid is None:
        since = now - timedelta(days=FIRST_LOOK_DAYS)
        typ, data = box.uid("SEARCH", None, f'(SINCE "{since.day:02d}-{MONTHS[since.month - 1]}-{since.year}")')
    else:
        typ, data = box.uid("SEARCH", None, f"(UID {last_uid + 1}:*)")
    if typ != "OK" or not data or not data[0]:
        return []
    return sorted(u for u in (int(x) for x in data[0].split()) if last_uid is None or u > last_uid)


def read(box, org_id: str, mailbox_id: Optional[int], mailbox_email: str, last_uid: Optional[int], now: Optional[datetime] = None) -> Dict[str, Any]:
    """Reads new messages from an open connection, oldest first, so a busy mailbox is caught up over several polls and nothing is skipped."""
    box.select("INBOX", readonly=True)
    contacted = contacted_addresses(org_id)
    counts = {"reply": 0, "auto_reply": 0, "bounce": 0, "duplicate": 0, "ignored": 0}
    newest = last_uid
    for uid in _uids(box, last_uid, now or datetime.now(timezone.utc))[:MAX_PER_POLL]:
        typ, data = box.uid("FETCH", str(uid), f"(BODY.PEEK[]<0.{FETCH_BYTES}>)")
        if typ == "OK" and data and isinstance(data[0], tuple):
            counts[handle(org_id, mailbox_id, mailbox_email, data[0][1], contacted)] += 1
        newest = uid
    return {"counts": counts, "last_uid": newest}


def poll_mailbox(row: Dict[str, Any], connect: Callable[..., Any] = connect_tls) -> Dict[str, Any]:
    """One opted-in mailbox. Never raises: a problem is stored and shown on screen, and raised as a to-do."""
    org_id, mailbox_id = row["org_id"], row["id"]
    box, error, result = None, "", {"counts": {}, "last_uid": row["reply_last_uid"]}
    try:
        box = connect(row["imap_host"] or imap_host_for(row["smtp_host"]), 993, row["smtp_username"], decrypt_secret(row["password_enc"]))
        result = read(box, org_id, mailbox_id, row["email"], row["reply_last_uid"])
    except Exception as exc:                                  # the message from a mail server can echo the login, so only the kind is kept
        logger.warning("reply check failed for mailbox %s: %s", mailbox_id, type(exc).__name__)
        error = ("The mail server refused the sign-in. Use an app password and check IMAP is switched on."
                 if isinstance(exc, imaplib.IMAP4.error) else f"Could not read the mailbox ({type(exc).__name__}).")
    finally:
        if box is not None:
            try:
                box.logout()
            except Exception:
                errorlog.ignored("workflows.replywatch:poll_mailbox")
    with get_db() as db:
        db.execute("UPDATE mailboxes SET reply_last_uid = ?, reply_checked_at = CURRENT_TIMESTAMP, reply_error = ? WHERE id = ? AND org_id = ?",
                   (result["last_uid"], error, mailbox_id, org_id))
        db.commit()
    if error:
        from workflows.inbox import WorkItemRepository
        WorkItemRepository.add(org_id, "fix_setup", f"Replies are not being read for {row['email']}", error,
                               priority=90, dedupe_key=f"replywatch:{mailbox_id}")
    return {"mailbox_id": mailbox_id, "error": error, **result["counts"]}


def poll_all(org_id: Optional[str] = None, connect: Callable[..., Any] = connect_tls) -> List[Dict[str, Any]]:
    with get_db() as db:
        rows = db.execute("""SELECT m.id, m.org_id, m.email, m.imap_host, m.reply_last_uid, c.smtp_host, c.smtp_username, c.password_enc
                             FROM mailboxes m JOIN mailbox_credentials c ON c.mailbox_id = m.id AND c.org_id = m.org_id
                             WHERE m.read_replies = 1 AND m.is_active = 1 AND (? IS NULL OR m.org_id = ?)""", (org_id, org_id)).fetchall()
    return [poll_mailbox(dict(r), connect) for r in rows]
