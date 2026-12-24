"""Erasing one person on request, and deleting old message text after a set time.

Erasing keeps one thing on purpose: the keyed suppression entry, so the person is never contacted again."""

import os
from typing import Dict

from compliance.suppression import KeyedSuppressionVault
from database.db import get_db

MIN_RETENTION_DAYS = 90


def erase_person(org_id: str, email: str) -> Dict[str, int]:
    address = email.strip().lower()
    KeyedSuppressionVault.suppress(address, entity_type="email", reason="erasure_request", source="data_rights", org_id=org_id)
    out: Dict[str, int] = {}
    with get_db() as db:
        def run(name: str, sql: str, *args) -> None:
            out[name] = db.execute(sql, args).rowcount

        db.execute("""UPDATE meeting_bookings SET decision_maker_id = NULL WHERE decision_maker_id IN
                      (SELECT id FROM decision_makers WHERE org_id = ? AND LOWER(email) = ?)""", (org_id, address))
        run("meetings", "UPDATE meeting_bookings SET attendee_email = NULL, title = 'Meeting' WHERE org_id = ? AND LOWER(attendee_email) = ?", org_id, address)
        run("contacts", "DELETE FROM decision_makers WHERE org_id = ? AND LOWER(email) = ?", org_id, address)
        run("confirmations", "DELETE FROM contact_confirmations WHERE org_id = ? AND email = ?", org_id, address)
        run("messages", "DELETE FROM inbox_messages WHERE org_id = ? AND (LOWER(sender_email) = ? OR LOWER(recipient_email) = ?)", org_id, address, address)
        run("drafts", "DELETE FROM outbound_drafts WHERE org_id = ? AND LOWER(recipient_email) = ?", org_id, address)
        run("follow_ups", "DELETE FROM sequence_enrollments WHERE org_id = ? AND LOWER(recipient_email) = ?", org_id, address)
        # sends stay in the counts, with nothing that identifies the person
        run("send_records", "UPDATE outreach_events SET recipient_email = 'erased', payload_json = NULL WHERE org_id = ? AND LOWER(recipient_email) = ?", org_id, address)
        db.commit()
    return out


def retention_days() -> int:
    """0 (the default) keeps everything. Anything shorter than 90 days is raised to 90, so a typo cannot wipe recent mail."""
    try:
        days = int(os.getenv("AGENCYBD_RETENTION_DAYS", "0"))
    except ValueError:
        return 0
    return max(days, MIN_RETENTION_DAYS) if days > 0 else 0


def apply_retention() -> int:
    days = retention_days()
    if not days:
        return 0
    cut = f"-{days} days"
    with get_db() as db:
        n = db.execute("DELETE FROM inbox_messages WHERE received_at < datetime('now', ?)", (cut,)).rowcount
        n += db.execute("DELETE FROM outbound_drafts WHERE status IN ('rejected', 'failed') AND created_at < datetime('now', ?)", (cut,)).rowcount
        n += db.execute("""UPDATE outreach_events SET payload_json = json_remove(payload_json, '$.body')
                           WHERE created_at < datetime('now', ?) AND json_valid(payload_json) AND json_extract(payload_json, '$.body') IS NOT NULL""",
                        (cut,)).rowcount
        db.commit()
    return n
