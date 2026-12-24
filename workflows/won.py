"""What follows a signed proposal: a draft invoice for the agreed price, and a handover task for the people who do the work."""

import json
import re
from datetime import date, timedelta
from typing import Any, Dict

from database.db import get_db
from workflows import invoices
from workflows.inbox import WorkItemRepository

INVOICE_DUE_DAYS = 14


def after_signature(prop: Dict[str, Any], signed_by: str) -> None:
    org, lead_id = prop["org_id"], prop["lead_id"]
    with get_db() as db:
        lead = db.execute("SELECT company_name FROM leads WHERE id = ? AND org_id = ?", (lead_id, org)).fetchone()
    if not lead:
        return
    price, currency = prop.get("price_amount"), (prop.get("currency") or "").upper()
    if price and re.fullmatch(r"[A-Z]{3}", currency):
        bill = invoices.create(org, lead_id, price, currency, prop["title"][:500],
                               (date.today() + timedelta(days=INVOICE_DUE_DAYS)).isoformat(), "signature")
        money = f"Draft invoice {bill['number']} is ready ({currency} {price:,.2f}, due in {INVOICE_DUE_DAYS} days): check the terms before sending it."
    else:
        money = "No invoice was drafted because the proposal has no price."
    scope = "; ".join(str(s) for s in json.loads(prop.get("scope_json") or "[]")) or "not listed on the proposal"
    WorkItemRepository.add(org, "handover", f"Hand over {lead['company_name']} to delivery",
                           f"Signed by {signed_by}: {prop['title']}. {money} Scope: {scope}", "lead", lead_id, 90, f"handover:{prop['id']}")
