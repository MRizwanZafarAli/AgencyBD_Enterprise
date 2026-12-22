"""Which messages and which kinds of lead actually get replies and wins. Counted from real sends and real inbound mail only."""

import json
from typing import Any, Dict, List

from fastapi import APIRouter, Depends

from database.db import get_db
from security.auth import Principal, require_permission

router = APIRouter(tags=["What works"])

ENOUGH = 30                 # below this many recipients a rate says little, and the screen says so


def what_works(org_id: str) -> Dict[str, Any]:
    with get_db() as db:
        steps = db.execute("""SELECT LOWER(d.recipient_email) AS who, d.sent_at AS at, s.name AS seq, d.step_number AS step, d.lead_id
                              FROM outbound_drafts d JOIN sequence_enrollments e ON e.id = d.enrollment_id
                              JOIN sequences s ON s.id = e.sequence_id WHERE d.org_id = ? AND d.status = 'sent'""", (org_id,)).fetchall()
        singles = db.execute("""SELECT LOWER(recipient_email) AS who, created_at AS at, payload_json, lead_id FROM outreach_events
                                WHERE org_id = ? AND event_type = 'sent' AND payload_json IS NOT NULL""", (org_id,)).fetchall()
        replies = db.execute("""SELECT LOWER(sender_email) AS who, received_at AS at FROM inbox_messages
                                WHERE org_id = ? AND direction = 'inbound' AND category NOT IN ('out_of_office')""", (org_id,)).fetchall()
        leads = {r["id"]: r for r in db.execute("SELECT id, source_channel, status FROM leads WHERE org_id = ?", (org_id,))}

    sends = [(r["who"], r["at"], f"{r['seq']} · step {r['step']}", r["lead_id"]) for r in steps]
    for r in singles:
        try:
            subject = json.loads(r["payload_json"]).get("subject")
        except (ValueError, AttributeError):
            subject = None
        if subject:
            sends.append((r["who"], r["at"], f"Single email · {subject[:80]}", r["lead_id"]))
    sends.sort(key=lambda s: s[1] or "")

    first_reply: Dict[str, str] = {}
    for r in replies:
        if r["who"] not in first_reply or r["at"] < first_reply[r["who"]]:
            first_reply[r["who"]] = r["at"]

    # a reply belongs to the last message sent before it, not to every message that person ever received
    credit: Dict[str, int] = {}
    for i, (who, at, _, _) in enumerate(sends):
        if who in first_reply and (at or "") <= first_reply[who]:
            credit[who] = i

    def table(key_of) -> List[Dict[str, Any]]:
        groups: Dict[str, Dict[str, set]] = {}
        for i, (who, _, label, lead_id) in enumerate(sends):
            key = key_of(label, lead_id)
            if key is None:
                continue
            g = groups.setdefault(key, {"sent": set(), "replied": set(), "won": set()})
            g["sent"].add(who)
            if credit.get(who) == i:
                g["replied"].add(who)
                if lead_id in leads and leads[lead_id]["status"] == "won":
                    g["won"].add(who)
        rows = [{"name": k, "sent": len(g["sent"]), "replied": len(g["replied"]), "won": len(g["won"]),
                 "reply_rate": round(100 * len(g["replied"]) / len(g["sent"]), 1), "enough": len(g["sent"]) >= ENOUGH} for k, g in groups.items()]
        return sorted(rows, key=lambda r: (not r["enough"], -r["reply_rate"], -r["sent"]))

    return {"by_message": table(lambda label, lead_id: label),
            "by_lead_source": table(lambda label, lead_id: leads[lead_id]["source_channel"] if lead_id in leads else None),
            "enough": ENOUGH}


@router.get("/api/analytics/what-works")
def get_what_works(principal: Principal = Depends(require_permission("leads:read"))):
    return what_works(principal.org_id)
