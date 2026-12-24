"""
Drafts a first-touch email from MEASURED findings only.

Every sentence about the prospect comes from a stored audit finding (with its measured value). If there are no findings of at
least medium severity there is nothing true and specific to say, so no draft is produced. The agency's own claims come only
from the identity you configured; nothing about past results is stated unless you set AGENCYBD_CASE_STUDY.
"""

import re
from typing import Any, Dict, List, Optional

from agents.plain_words import sentence
from config.settings import settings

MAX_FINDINGS = 3
USABLE = ("critical", "high", "medium")


def _bullet(f: Dict[str, Any]) -> str:
    """Vulnerability findings are phrased as hedged observations; the public record text is not copied into outreach."""
    cve = re.search(r"CVE-\d{4}-\d+", str(f.get("measured", "")))
    product = re.match(r"^(.+?) \(seen in", f["finding"])
    if cve and product:
        return (f"- Your site appears to run {product.group(1)}, which is listed in public vulnerability records ({cve.group(0)}). "
                "It may already be patched by your host; worth confirming the patch level.")
    plain = sentence(f)
    return f"- {plain}" if plain else f"- {f['finding'].rstrip('.')}. ({str(f['measured'])[:140]})"


def draft_from_brief(brief: Dict[str, Any], contact_first_name: str, domain: str) -> Optional[Dict[str, Any]]:
    health = brief.get("digital_health") or {}
    findings: List[Dict[str, Any]] = [f for f in health.get("top_findings", []) if f.get("severity") in USABLE and f.get("measured")]
    if not findings:
        return None
    bullets: Dict[str, Dict[str, Any]] = {}
    for f in findings:                      # two settings that read the same way are said once
        bullets.setdefault(_bullet(f), f)
        if len(bullets) == MAX_FINDINGS:
            break
    agency = settings.agency
    lines = [f"Hi {contact_first_name},", "",
             f"I looked at the public pages of {domain} and noticed {'a few things' if len(bullets) > 1 else 'something'} you may want to know:", ""]
    lines += list(bullets)
    lines += ["", (f"{agency.case_study_metric}. " if agency.case_study_metric else "")
              + "If it helps, I can send you the full list with what to change. No obligation."]
    if agency.booking_link:
        lines += ["", f"If it is easier to talk, here is my calendar: {agency.booking_link}"]
    lines += ["", f"{agency.founder_name}", agency.name]
    return {"subject": f"A quick note about {domain}", "body": "\n".join(lines),
            "evidence_ids": sorted({i for f in bullets.values() for i in f.get("evidence_ids", [])})}
