"""
A named person's confirmation that an address is real: the free alternative to a paid verifier.

It is weaker than a mailbox check, so it is narrow. It never overrides a vendor's 'invalid', an opted-out or bounced address
stays blocked, and two bounces from confirmed addresses within a week pause every confirmed send for the workspace.
Bounces are only known when reply watching reads the sending mailbox.
"""

from typing import Any, Dict, Optional
from urllib.parse import urlparse

from compliance.suppression import KeyedSuppressionVault
from database.db import get_db

BASES = {"company_website": "published on the company's website", "from_contact": "given to us by the contact"}
BOUNCE_LIMIT, BOUNCE_DAYS = 2, 7


def pause_reason(org_id: str) -> Optional[str]:
    with get_db() as db:
        bounced = db.execute(
            """SELECT COUNT(DISTINCT c.email) FROM contact_confirmations c
               JOIN outreach_events e ON e.org_id = c.org_id AND LOWER(e.recipient_email) = c.email AND e.event_type = 'bounced'
               WHERE c.org_id = ? AND e.created_at >= datetime('now', ?)""", (org_id, f"-{BOUNCE_DAYS} days")).fetchone()[0]
    if bounced >= BOUNCE_LIMIT:
        return (f"{bounced} addresses confirmed by hand bounced in the last {BOUNCE_DAYS} days, so hand-confirmed addresses are paused "
                "to protect your sending domain.")
    return None


def active(org_id: str, email: str) -> Optional[Dict[str, Any]]:
    """The confirmation that currently lets this address be written to, or None."""
    address = (email or "").strip().lower()
    with get_db() as db:
        row = db.execute("SELECT * FROM contact_confirmations WHERE org_id = ? AND email = ?", (org_id, address)).fetchone()
    if not row or KeyedSuppressionVault.is_suppressed(address, org_id) or pause_reason(org_id):
        return None
    return dict(row)


def _on_domain(url: str, domain: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    domain = domain.lower().removeprefix("www.")
    return parsed.scheme in ("http", "https") and (host == domain or host.endswith("." + domain))


def record(org_id: str, email: str, user_id: str, name: str, basis: str, evidence: str, company_domain: str) -> Dict[str, Any]:
    """Raises ValueError with a plain reason when the confirmation is not acceptable."""
    address, name, evidence = (email or "").strip().lower(), (name or "").strip(), (evidence or "").strip()
    if basis not in BASES:
        raise ValueError("Say how you know this address.")
    if len(name) < 2:
        raise ValueError("Type your name, so the record shows who confirmed it.")
    if basis == "company_website" and not any(_on_domain(evidence, d) for d in (company_domain, address.split("@")[-1])):
        raise ValueError("Paste the link to the page on the company's own website where the address appears.")
    if basis == "from_contact" and len(evidence) < 8:
        raise ValueError("Say when and how the contact gave it to you.")
    if KeyedSuppressionVault.is_suppressed(address, org_id):
        raise ValueError("This address opted out or bounced before, so it cannot be confirmed.")
    paused = pause_reason(org_id)
    if paused:
        raise ValueError(paused)
    with get_db() as db:
        db.execute("""INSERT OR REPLACE INTO contact_confirmations (org_id, email, confirmed_by, confirmed_name, basis, evidence, confirmed_at)
                      VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""", (org_id, address, user_id, name[:80], basis, evidence[:500]))
        db.commit()
    return active(org_id, address)
