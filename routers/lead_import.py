"""Brings your own list of businesses in from a spreadsheet saved as CSV. Nothing is guessed: a row without a real website is skipped and reported."""

import csv
import io
import re
from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from database.db import get_db
from database.models import ContactRepository, LeadRepository
from security.auth import Principal, require_permission

router = APIRouter(tags=["Lead import"])

MAX_ROWS = 1000
DOMAIN = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$")
EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[a-z]{2,}$")
# headings people actually use -> our field
HEADINGS = {"company": "company", "company name": "company", "business": "company", "business name": "company", "name": "company",
            "website": "website", "domain": "website", "url": "website", "site": "website",
            "phone": "phone", "telephone": "phone", "email": "email", "e-mail": "email",
            "contact": "contact", "contact name": "contact", "person": "contact", "title": "title", "job title": "title",
            "address": "address", "notes": "notes", "note": "notes"}


class ImportRequest(BaseModel):
    csv_text: str = Field(..., max_length=1_000_000)


def parse(text: str) -> List[Dict[str, str]]:
    text = text.lstrip("\ufeff")
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    header = [HEADINGS.get(h.strip().lower(), "") for h in next(reader, [])]
    if "company" not in header or "website" not in header:
        raise ValueError("The first line needs headings that include Company and Website.")
    rows = []
    for values in reader:
        if any(v.strip() for v in values):
            rows.append({k: v.strip()[:500] for k, v in zip(header, values) if k})
        if len(rows) > MAX_ROWS:
            raise ValueError(f"Import at most {MAX_ROWS} rows at a time.")
    return rows


@router.post("/api/leads/import")
def import_leads(req: ImportRequest, principal: Principal = Depends(require_permission("leads:create"))):
    try:
        rows = parse(req.csv_text)
    except (ValueError, csv.Error) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    org = principal.org_id
    out = {"created": 0, "already_there": 0, "contacts_added": 0, "skipped": []}
    for line, row in enumerate(rows, start=2):
        company = row.get("company", "")
        domain = re.sub(r"^https?://", "", row.get("website", "").lower()).split("/")[0].split("?")[0].removeprefix("www.")
        if not company or not DOMAIN.match(domain):
            out["skipped"].append({"line": line, "reason": "no company name" if not company else "no usable website"})
            continue
        with get_db() as db:
            existing = db.execute("SELECT id FROM leads WHERE org_id = ? AND domain = ?", (org, domain)).fetchone()
        try:
            lead = LeadRepository.create_or_get_lead(company_name=company, domain=domain, phone=row.get("phone") or None,
                                                     address=row.get("address") or None, notes=row.get("notes") or None,
                                                     source_channel="csv_import", org_id=org)
        except Exception:                               # one bad row must not lose the rest
            out["skipped"].append({"line": line, "reason": "could not be saved (the website may belong to another workspace)"})
            continue
        out["already_there" if existing else "created"] += 1
        address = row.get("email", "").lower()
        if address and not EMAIL.match(address):
            out["skipped"].append({"line": line, "reason": "email ignored: not an address"})
        elif address:
            with get_db() as db:
                known = db.execute("SELECT 1 FROM decision_makers WHERE LOWER(email) = ?", (address,)).fetchone()
            if not known:
                first, _, last = row.get("contact", "").partition(" ")
                ContactRepository.add_decision_maker(lead_id=lead["id"], first_name=first, last_name=last, title=row.get("title", ""),
                                                           email=address, email_source="csv_import", org_id=org)
                out["contacts_added"] += 1
    return out
