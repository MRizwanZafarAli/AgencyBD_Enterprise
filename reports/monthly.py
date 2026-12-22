"""What changed on a client's website since about a month ago, from audits that actually ran. No audit, no claim."""

import html
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from config.settings import settings
from database.db import get_db
from database.models import AuditRunRepository
from reports.client_report import client_report

MIN_GAP_DAYS = 21


def _audits(org_id: str, domain: str) -> List[Dict[str, Any]]:
    with get_db() as db:
        return [dict(r) for r in db.execute("""SELECT id, overall_score, created_at FROM audit_runs
                                               WHERE org_id = ? AND domain = ? AND status = 'completed' ORDER BY created_at DESC, id DESC""", (org_id, domain))]


def build(org_id: str, domain: str) -> Dict[str, Any]:
    runs = _audits(org_id, domain)
    if len(runs) < 2:
        raise ValueError("A monthly report needs two completed checks of this site. Run the check again later.")
    now = runs[0]
    cut = (datetime.strptime(now["created_at"][:19], "%Y-%m-%d %H:%M:%S") - timedelta(days=MIN_GAP_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    before = next((r for r in runs[1:] if r["created_at"] <= cut), runs[-1])
    old, new = ({f["check_id"]: f for f in AuditRunRepository.get_findings(r["id"], org_id=org_id) if f["severity"] != "info"} for r in (before, now))
    return {"domain": domain, "before": before, "now": now,
            "fixed": [old[k] for k in old.keys() - new.keys()], "new": [new[k] for k in new.keys() - old.keys()],
            "open": [new[k] for k in new.keys() & old.keys()]}


def export(org_id: str, domain: str) -> Dict[str, Any]:
    d = build(org_id, domain)
    e = lambda v: html.escape(str(v if v is not None else ""))
    section = lambda title, rows: (f"<h2>{title} ({len(rows)})</h2>" + ("<ul>" + "".join(f"<li>{e(f['finding'])}</li>" for f in rows) + "</ul>" if rows else "<p>None.</p>"))
    cta = f'<p><a href="{e(settings.agency.booking_link)}">Book a call</a></p>' if settings.agency.booking_link else ""
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Monthly website report: {e(domain)}</title>
<style>body{{font:14px/1.5 -apple-system,Segoe UI,sans-serif;color:#0f172a;max-width:760px;margin:0 auto;padding:24px}}h2{{font-size:16px;border-bottom:1px solid #e2e8f0}}</style></head><body>
<h1>Monthly website report</h1><p>{e(domain)} · prepared by {e(settings.agency.name)}</p>
<p><strong>Health score: {e(d['now']['overall_score'])}/100</strong> (it was {e(d['before']['overall_score'])}/100).</p>
<p>Compares the check of {e(d['before']['created_at'][:10])} with the check of {e(d['now']['created_at'][:10])}.</p>
{section("Fixed", d["fixed"])}{section("New", d["new"])}{section("Still open", d["open"])}{cta}</body></html>"""
    name = f"report_{org_id}_{domain.replace('.', '_')}_monthly_{datetime.now(timezone.utc):%Y%m%d%H%M%S}.html"
    (client_report.storage_dir / name).write_text(page, encoding="utf-8")
    return {"html_filename": name, "fixed": len(d["fixed"]), "new": len(d["new"]), "open": len(d["open"])}
