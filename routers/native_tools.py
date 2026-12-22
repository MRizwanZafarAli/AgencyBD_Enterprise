"""Small self-hosted tools: address checks, technology lookup, copy scoring."""

from engines.native_copy_coach import NativeCopyCoach
from engines.native_multimodal_generator import NativeMultimodalGenerator
from engines.native_sales_intelligence import NativeSalesIntelligence
from engines.native_smartlead_router import NativeSmartleadRouter
from engines.native_smtp_verifier import NativeSMTPVerifier
from engines.native_tech_stack_fingerprinter import NativeTechStackFingerprinter
from engines.native_visitor_deanonymizer import NativeVisitorDeanonymizer
from engines.native_waterfall_orchestrator import NativeWaterfallOrchestrator
from fastapi import Depends
from pydantic import BaseModel
from security.auth import Principal
from security.auth import require_permission
from typing import Dict
from typing import List
from typing import Optional
from fastapi import APIRouter

router = APIRouter()


native_verifier = NativeSMTPVerifier()


native_fingerprinter = NativeTechStackFingerprinter()


native_deanonymizer = NativeVisitorDeanonymizer()


native_sales_intel = NativeSalesIntelligence()


native_waterfall = NativeWaterfallOrchestrator()


class EmailVerifyRequest(BaseModel):
    email: str


class DomainAuditRequest(BaseModel):
    domain: str


class IPDeanonymizeRequest(BaseModel):
    ip_address: str


class SalesTranscriptRequest(BaseModel):
    transcript: str
    founder_speaker_label: Optional[str] = "Alex"


class VideoPitchRequest(BaseModel):
    prospect_name: str
    company_name: str
    domain: str
    lcp_score: Optional[float] = None
    missing_headers: Optional[List[str]] = None
    proof_point: Optional[str] = None


class CopyScoreRequest(BaseModel):
    subject: str
    body: str


class WaterfallEnrichRequest(BaseModel):
    first_name: str
    last_name: str
    company_name: str
    domain: str
    title: Optional[str] = "Decision Maker"


class SmartleadRouteRequest(BaseModel):
    recipient_mx_host: str
    available_inboxes: List[Dict[str, str]]


class SpintaxRequest(BaseModel):
    template_text: str


@router.post("/api/native/verify_email")
def native_verify_email_endpoint(req: EmailVerifyRequest, principal: Principal = Depends(require_permission("pipeline:run"))):
    return native_verifier.verify_email(req.email)


@router.post("/api/native/fingerprint_tech")
def native_fingerprint_tech_endpoint(req: DomainAuditRequest, principal: Principal = Depends(require_permission("pipeline:run"))):
    return native_fingerprinter.analyze_domain(req.domain)


@router.post("/api/native/deanonymize_visitor")
def native_deanonymize_visitor_endpoint(req: IPDeanonymizeRequest, principal: Principal = Depends(require_permission("pipeline:run"))):
    return native_deanonymizer.resolve_ip(req.ip_address)


@router.post("/api/native/analyze_sales_call")
def native_analyze_sales_call_endpoint(req: SalesTranscriptRequest, principal: Principal = Depends(require_permission("pipeline:run"))):
    return native_sales_intel.analyze_transcript(req.transcript, req.founder_speaker_label or "Alex")


@router.post("/api/native/generate_video_storyboard")
def native_generate_video_storyboard_endpoint(req: VideoPitchRequest, principal: Principal = Depends(require_permission("pipeline:run"))):
    return NativeMultimodalGenerator.generate_video_pitch_storyboard(
        prospect_name=req.prospect_name,
        company_name=req.company_name,
        domain=req.domain,
        lcp_score=req.lcp_score,
        missing_headers=req.missing_headers,
        proof_point=req.proof_point,
    )


@router.post("/api/native/score_copy")
def native_score_copy_endpoint(req: CopyScoreRequest, principal: Principal = Depends(require_permission("pipeline:run"))):
    return NativeCopyCoach.score_draft(req.subject, req.body)


@router.post("/api/native/waterfall_enrich")
def native_waterfall_enrich_endpoint(req: WaterfallEnrichRequest, principal: Principal = Depends(require_permission("pipeline:run"))):
    return native_waterfall.run_waterfall_enrichment(
        first_name=req.first_name,
        last_name=req.last_name,
        company_name=req.company_name,
        domain=req.domain,
        title=req.title or "Decision Maker"
    )


@router.post("/api/native/route_smartlead")
def native_route_smartlead_endpoint(req: SmartleadRouteRequest, principal: Principal = Depends(require_permission("pipeline:run"))):
    return NativeSmartleadRouter.match_esp_sender(req.recipient_mx_host, req.available_inboxes)


@router.post("/api/native/parse_spintax")
def native_parse_spintax_endpoint(req: SpintaxRequest, principal: Principal = Depends(require_permission("pipeline:run"))):
    return {"generated_variant": NativeSmartleadRouter.parse_spintax(req.template_text)}


class ObjectionSimulateRequest(BaseModel):
    objection_text: str


@router.post("/api/native/simulate_objection")
def native_simulate_objection_endpoint(req: ObjectionSimulateRequest, principal: Principal = Depends(require_permission("leads:read"))):
    return NativeSalesIntelligence().simulate_objection(req.objection_text)


@router.get("/api/native/objection_battlecards")
def native_objection_battlecards_endpoint(principal: Principal = Depends(require_permission("leads:read"))):
    return NativeSalesIntelligence().list_battlecards()
