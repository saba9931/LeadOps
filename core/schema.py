"""Interface objects for the workflow (OWN-01 / BLD-02).
Every module reads and returns exactly these shapes. Personal data lives only in PiiVault.
Nothing in AiPayload, TriageOut, BriefOut or AuditRecord may hold a name, mobile or email (L4).
"""
from __future__ import annotations
from typing import Literal, Optional
from pydantic import BaseModel, Field

# ---- fixed vocabularies (see config/categories.json) -------------------------------------------
Intent = Literal["demo_request", "callback_request", "pricing_question", "product_information",
                 "gst_concern", "support_issue", "not_a_buyer", "unclear"]
Urgency = Literal["act_now", "this_week", "no_rush"]
PlanInterest = Literal["starter", "growth", "pro", "not_stated"]
Channel = Literal["email", "whatsapp", "call"]
LeadStatus = Literal["ok", "merged", "diverted_to_support", "unreachable", "junk"]
Band = Literal["hot", "warm", "cold"]
RouteType = Literal["first_choice", "fallback", "manager_queue", "support", "partner_report_only"]
Verdict = Literal["pass", "block"]
OutboxStatus = Literal["sent_in_simulation", "held", "blocked"]

# ---- 1. raw lead as it arrives -----------------------------------------------------------------
class RawLead(BaseModel):
    lead_id: str
    arrived_day: int = 0                      # day number in the sample; the API also takes a timestamp
    source: str
    campaign: Optional[str] = None
    company: str
    business_type: str
    city: str
    employees: str                            # size band as reported
    role: Optional[str] = None
    email_type: Literal["Free mail", "Company domain"]
    mobile_masked: str
    phone_check: Literal["Valid format", "Invalid format"] = "Valid format"
    gstin_given: Literal["Yes", "No"] = "No"
    consent_email: Literal["Yes", "No"] = "No"
    consent_whatsapp: Literal["Yes", "No"] = "No"
    consent_call: Literal["Yes", "No"] = "No"
    do_not_disturb: Literal["Yes", "No"] = "No"
    asked_for: Optional[str] = None
    pages_viewed: int = 0
    last_rep_contact: Optional[str] = None   # ISO time of the last rep note in the CRM (L6: counts for 48 hours, client answer, Q3)
    visited_pricing_page: Literal["Yes", "No"] = "No"
    attended_webinar: Literal["Yes", "No"] = "No"
    form_message: Optional[str] = None        # untrusted free text, never sent to an AI

# ---- 2. what an outside AI may see: exactly the L4 list ----------------------------------------
class AiPayload(BaseModel):
    lead_id: str
    business_type: str
    size_band: str
    city: str
    source: str
    plan_interest: PlanInterest = "not_stated"
    behaviour: dict = Field(default_factory=dict)   # pages_viewed_band, pricing_page, webinar, asked_for, message_intent

# ---- 3. personal data, kept in code only -------------------------------------------------------
class PiiVault(BaseModel):
    lead_id: str
    company: str
    mobile_masked: str
    email_type: str
    form_message: Optional[str] = None

# ---- 4. output of the rules layer --------------------------------------------------------------
class Permission(BaseModel):
    channel: Channel
    allowed: bool
    reason: str                               # plain words
    rule: Optional[str] = None                # e.g. "L2"

class LeadClean(BaseModel):
    lead_id: str
    status: LeadStatus
    status_reason: str = ""
    merge_group: Optional[str] = None
    merged_into: Optional[str] = None
    customer_account: Optional[str] = None
    flags: list[str] = Field(default_factory=list)
    permissions: list[Permission] = Field(default_factory=list)
    in_conversation: bool = False             # from the CRM activity log (assumption, see questions)
    ai_payload: Optional[AiPayload] = None    # None when status is not ok (nothing goes to AI)

# ---- 5. agents and score -----------------------------------------------------------------------
class TriageOut(BaseModel):
    lead_id: str
    intent: Intent
    urgency: Urgency
    plan_interest: PlanInterest = "not_stated"
    confidence: float = Field(ge=0, le=1)
    needs_human: bool = False
    reason_code: str = ""

class ScoreFactor(BaseModel):
    factor: str
    value: str
    points: int

class ScoreOut(BaseModel):
    lead_id: str
    points: int
    band: Band
    hot_threshold: int
    factors: list[ScoreFactor]

class RouteOut(BaseModel):
    lead_id: str
    rep_id: Optional[str]
    route_type: RouteType
    fallback_reason: str = ""
    partner_flag: bool = False
    clock_start: Optional[str] = None         # ISO time, only for hot leads
    clock_due: Optional[str] = None
    alert_manager: bool = False

class BriefOut(BaseModel):
    lead_id: str
    summary: str
    reasons: list[str]
    next_step: str
    message_draft: str                        # contains {NAME}; code fills it in after the Checker passes
    claim_ids: list[str] = Field(default_factory=list)

class CheckOut(BaseModel):
    lead_id: str
    verdict: Verdict
    failed_checks: list[str] = Field(default_factory=list)

class OutboxRecord(BaseModel):
    lead_id: str
    channel: Optional[Channel] = None
    template_id: Optional[str] = None
    status: OutboxStatus
    reason: str
    at: str

class AuditRecord(BaseModel):
    at: str
    step: str                                 # triage | brief | checker
    lead_id: str
    payload_sent: dict                        # the exact payload, for the privacy scan
    model: str
    prompt_version: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_inr: float = 0.0
    result: dict = Field(default_factory=dict)

class Decision(BaseModel):
    lead_id: str
    final_status: str                         # e.g. routed, blocked, diverted, needs_human, unreachable
    needs_human: bool
    human_reason: str = ""
    clean: LeadClean
    triage: Optional[TriageOut] = None
    score: Optional[ScoreOut] = None
    route: Optional[RouteOut] = None
    brief: Optional[BriefOut] = None
    check: Optional[CheckOut] = None
    outbox: Optional[OutboxRecord] = None
    audit: list[AuditRecord] = Field(default_factory=list)
