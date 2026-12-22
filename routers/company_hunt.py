"""Company briefs, website checks and the local business hunt."""

from database.models import LeadRepository
from fastapi import Depends
from fastapi import HTTPException
from intel import advisor
from intel import local_hunt
from intel.company_brief import CompanyBriefEngine
from intel.presence import PresenceRescueEngine
from intel.resolver import CompanyResolver
from llm import reasoning as llm_reasoning
from pydantic import BaseModel
from security.auth import Principal
from security.auth import require_permission
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from fastapi import APIRouter

router = APIRouter()
_DEMO_SITES: Dict[str, Dict[str, Any]] = {}


class ResolveCompanyRequest(BaseModel):
    company_name: str
    hint_domain: Optional[str] = None


class PresenceEvaluationRequest(BaseModel):
    business_name: str
    city: str
    domain: Optional[str] = None


@router.post("/api/companies/resolve")
def resolve_company_endpoint(req: ResolveCompanyRequest, principal: Principal = Depends(require_permission("leads:create"))):
    org = principal.org_id
    return CompanyResolver.resolve_domain_from_name(req.company_name, req.hint_domain, org_id=org)


@router.get("/api/companies/{company_id}/brief")
def get_company_brief_endpoint(company_id: int, principal: Principal = Depends(require_permission("leads:read"))):
    """Read-only: builds the brief from evidence already stored. Never fetches or audits."""
    try:
        return CompanyBriefEngine.generate_brief(company_id, principal.org_id, refresh=False)
    except LookupError:
        raise HTTPException(status_code=404, detail="Company not found")


@router.post("/api/companies/{company_id}/brief")
def refresh_company_brief_endpoint(company_id: int, principal: Principal = Depends(require_permission("pipeline:run"))):
    """Fetches the homepage, runs the Website Doctor, stores new evidence, and returns the refreshed brief."""
    try:
        return CompanyBriefEngine.generate_brief(company_id, principal.org_id, refresh=True)
    except LookupError:
        raise HTTPException(status_code=404, detail="Company not found")


@router.post("/api/companies/presence")
def evaluate_presence_endpoint(req: PresenceEvaluationRequest, principal: Principal = Depends(require_permission("leads:read"))):
    return PresenceRescueEngine.evaluate_presence(req.business_name, req.city, req.domain, org_id=principal.org_id)


class LocalHuntRequest(BaseModel):
    category: str
    city: str
    limit: int = 20
    provider: Optional[str] = None  # "google" | "osm"; default google if keyed, else osm


class LocalHuntSaveRequest(BaseModel):
    name: str
    city: str
    domain: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    rating: float = 0.0
    reviews: int = 0
    classification: str
    place_id: Optional[str] = None
    category: Optional[str] = None
    provider: Optional[str] = None
    pitch_strategy: Optional[Dict[str, Any]] = None
    notes: Optional[str] = None


@router.get("/api/hunt/local/providers")
def local_hunt_providers(principal: Principal = Depends(require_permission("leads:read"))):
    return local_hunt.provider_status()


@router.post("/api/hunt/local")
def local_hunt_search(req: LocalHuntRequest, principal: Principal = Depends(require_permission("pipeline:run"))):
    """Finds local businesses and ranks how winnable they are. Results are not stored until you save one."""
    return local_hunt.hunt(req.category, req.city, req.limit, req.provider, org_id=principal.org_id)


@router.post("/api/hunt/local/save")
def local_hunt_save(req: LocalHuntSaveRequest, principal: Principal = Depends(require_permission("leads:create"))):
    """Saves one result as a lead with full pitch strategy attached."""
    key = req.domain or f"nosite-{(req.place_id or req.name).lower().replace(' ', '-')[:60]}.invalid"
    note_parts = [f"WEB PRESENCE: {req.classification}"]
    if req.pitch_strategy:
        if req.pitch_strategy.get("angle"):
            note_parts.append(f"PITCH ANGLE: {req.pitch_strategy.get('angle')}")
        if req.pitch_strategy.get("value_estimate"):
            note_parts.append(f"EST VALUE: {req.pitch_strategy.get('value_estimate')}")
        if req.pitch_strategy.get("cold_pitch_hook"):
            note_parts.append(f"COLD HOOK: {req.pitch_strategy.get('cold_pitch_hook')}")
    if req.notes:
        note_parts.append(req.notes)

    channel = "google_maps" if req.provider == "google" else "map_osm"
    lead = LeadRepository.create_or_get_lead(
        company_name=req.name, domain=key, phone=req.phone, address=req.address, rating=req.rating or 0.0,
        reviews_count=req.reviews, source_channel=channel, source_query=f"{req.category or ''} in {req.city}".strip(),
        notes=" | ".join(note_parts), org_id=principal.org_id)
    return lead


@router.post("/api/hunt/local/batch_save")
def local_hunt_batch_save(items: List[LocalHuntSaveRequest], principal: Principal = Depends(require_permission("leads:create"))):
    """Saves multiple hunt results as leads in a single 1-click batch action."""
    saved_leads = []
    for req in items:
        key = req.domain or f"nosite-{(req.place_id or req.name).lower().replace(' ', '-')[:60]}.invalid"
        note_parts = [f"WEB PRESENCE: {req.classification}"]
        if req.pitch_strategy:
            if req.pitch_strategy.get("angle"):
                note_parts.append(f"PITCH ANGLE: {req.pitch_strategy.get('angle')}")
            if req.pitch_strategy.get("value_estimate"):
                note_parts.append(f"EST VALUE: {req.pitch_strategy.get('value_estimate')}")
        channel = "google_maps" if req.provider == "google" else "map_osm"
        lead = LeadRepository.create_or_get_lead(
            company_name=req.name, domain=key, phone=req.phone, address=req.address, rating=req.rating or 0.0,
            reviews_count=req.reviews, source_channel=channel, source_query=f"{req.category or ''} in {req.city}".strip(),
            notes=" | ".join(note_parts), org_id=principal.org_id)
        saved_leads.append(lead)
    return {"saved_count": len(saved_leads), "leads": saved_leads}


class LocalHuntProbeRequest(BaseModel):
    name: str
    city: str
    website: Optional[str] = None


@router.post("/api/hunt/local/probe_presence")
def local_hunt_probe_presence(req: LocalHuntProbeRequest, principal: Principal = Depends(require_permission("pipeline:run"))):
    """Probes web presence and DNS/SSL reachability for a specific business."""
    return local_hunt.probe_presence_live(req.name, req.city, req.website, org_id=principal.org_id)


DEMO_TTL_SECONDS = 14 * 24 * 3600


class DemoSiteRequest(BaseModel):
    name: str
    category: str = "Local Business"
    city: str = ""
    address: Optional[str] = None
    phone: Optional[str] = None
    offer: str = "web_design"


@router.post("/api/hunt/local/demo_site")
def create_local_demo_site(req: DemoSiteRequest, principal: Principal = Depends(require_permission("pipeline:run"))):
    """Generates a live 1-page interactive mockup URL with noindex guardrails and 14-day TTL."""
    import html as _html
    import re as _re
    import secrets as _sec
    import time as _time
    slug = f"{_re.sub(r'[^a-z0-9]+', '-', req.name.lower()).strip('-')[:32] or 'demo'}-{_sec.token_hex(3)}"
    n = _html.escape(req.name)
    cat = _html.escape(req.category or "Local Specialist")
    cty = _html.escape(req.city or "Your Area")
    addr = _html.escape(req.address or cty)
    ph = _html.escape(req.phone or "(Call for appointment)")
    tel_href = _re.sub(r"[^\d+]", "", req.phone or "")
    _DEMO_SITES[slug] = {
        "expires_at": _time.time() + DEMO_TTL_SECONDS,
        "html": f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<meta name="robots" content="noindex, nofollow"/>
<title>{n} — Preview Mockup</title>
<style>
body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;background:#0f172a;color:#f8fafc;line-height:1.5}}
.bar{{position:sticky;top:0;z-index:20;background:rgba(15,118,110,.95);backdrop-filter:blur(8px);color:#fff;padding:10px 20px;font-size:13px;text-align:center;font-weight:600;border-bottom:1px solid rgba(255,255,255,.15)}}
.hero{{max-width:920px;margin:48px auto;padding:0 24px}}
.pill{{display:inline-block;padding:4px 12px;border-radius:999px;background:rgba(45,212,191,.15);color:#5eead4;font-size:12px;font-weight:600}}
h1{{font-size:clamp(2rem,4vw,3.1rem);margin:14px 0 12px;line-height:1.1}}
p{{color:#cbd5e1;max-width:620px;font-size:16px}}
.cta{{display:flex;flex-wrap:wrap;gap:12px;margin-top:24px}}
.btn{{padding:12px 22px;border-radius:999px;text-decoration:none;font-weight:600;font-size:14px}}
.btn-p{{background:#14b8a6;color:#04211f}}.btn-s{{border:1px solid #334155;color:#f8fafc}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px;margin-top:40px}}
.card{{background:#1e293b;border:1px solid #334155;border-radius:16px;padding:18px}}
</style></head><body>
<div class="bar">Concept preview prepared for {n} — Book a 5-min walkthrough</div>
<section class="hero">
<span class="pill">{cat} · {cty}</span>
<h1>{n}</h1>
<p>Modern mobile-first website &amp; instant booking experience built for {n} in {cty}. Fast load speed, SSL secured, and click-to-book ready.</p>
<div class="cta">
{"<a class='btn btn-p' href='tel:" + tel_href + "'>Call " + ph + "</a>" if tel_href else "<span class='btn btn-p'>Book Online Now</span>"}
<a class="btn btn-s" href="#details">Location &amp; Hours</a>
</div>
<div id="details" class="grid">
<div class="card"><strong>Fast Mobile Booking</strong><p style="font-size:13px;margin:6px 0 0">Turn local map searches into confirmed appointments in under 30 seconds.</p></div>
<div class="card"><strong>Verified Local Trust</strong><p style="font-size:13px;margin:6px 0 0">Showcase reviews, services, and clear pricing right above the fold.</p></div>
<div class="card"><strong>Visit Us</strong><p style="font-size:13px;margin:6px 0 0">{addr}<br/>{ph}</p></div>
</div></section></body></html>""",
    }
    return {"slug": slug, "demo_url": f"/api/demo/{slug}", "expires_in_days": 14}


@router.post("/api/companies/{company_id}/brief/summary")
def summarize_company_brief(company_id: int, principal: Principal = Depends(require_permission("outreach:draft"))):
    """LLM summary of the stored brief; every sentence cites evidence ids."""
    try:
        brief = CompanyBriefEngine.generate_brief(company_id, principal.org_id, refresh=False)
    except LookupError:
        raise HTTPException(status_code=404, detail="Company not found")
    return llm_reasoning.summarize_brief(brief, principal.org_id)


@router.get("/api/companies/{company_id}/advice")
def company_advice(company_id: int, principal: Principal = Depends(require_permission("leads:read"))):
    """Recommendations from stored audit findings, mapped to your services. No AI key needed."""
    return advisor.recommendations(company_id, principal.org_id)


@router.get("/api/companies/{company_id}/audit_history")
def company_audit_history(company_id: int, principal: Principal = Depends(require_permission("leads:read"))):
    """Past checks of this site and what changed between the last two."""
    from intel import clinic
    return {"audits": clinic.history(principal.org_id, company_id), "change": clinic.change(principal.org_id, company_id)}


@router.get("/api/companies/{company_id}/teardown")
def company_teardown(company_id: int, principal: Principal = Depends(require_permission("leads:read"))):
    """A written teardown (Markdown) built only from the latest completed audit. 422 if the site has not been examined."""
    from intel import clinic
    try:
        out = clinic.teardown(principal.org_id, company_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="Company not found")
    if out is None:
        raise HTTPException(status_code=422, detail="Examine the site first; there is no completed audit to write about.")
    return out


@router.get("/api/companies/{company_id}/offer")
def company_offer(company_id: int, principal: Principal = Depends(require_permission("leads:read"))):
    """A one-page fixed-price offer (Markdown) from the latest completed check and your own service prices. Blanks are listed in `needs`; 422 without a completed check."""
    from proposals.offer import build_offer
    try:
        return build_offer(principal.org_id, company_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="Company not found")


@router.post("/api/companies/{company_id}/advice/ai")
def company_advice_ai(company_id: int, principal: Principal = Depends(require_permission("outreach:draft"))):
    """Plain-language recommendations written by the model; uncited or off-catalog items are dropped. 503 without a model."""
    return advisor.advise(company_id, principal.org_id)
