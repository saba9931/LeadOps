"""Rules layer (ANL-05, ANL-06): plain code that applies company rules L1-L3, L4, L6, L9, L10 before any AI.
A deny from this layer is final: no agent output can undo it (NFR-04).
"""
from __future__ import annotations
import json, re
from datetime import datetime, timezone
from pathlib import Path
from .schema import (RawLead, AiPayload, PiiVault, Permission, LeadClean)

CFG = Path(__file__).resolve().parent.parent / "config"
CATS = json.load(open(CFG / "categories.json", encoding="utf-8"))
INTENT_RULES = CATS["message_intent_rules"]
# Order matters: the first label whose keyword appears wins.
INTENT_ORDER = ["not_a_buyer", "support_issue", "gst_concern", "demo_request", "callback_request",
                "pricing_question", "product_information"]
ASKED_FOR_INTENT = {"Demo requested": "demo_request", "Callback requested": "callback_request",
                    "Pricing request": "pricing_question"}
DND_EXCEPTION = {"Demo requested", "Callback requested"}   # L2: the lead asked for a call or a demo
TEST_WORDS = {"test", "asdf test", "abc", "xxxxx", "hello", "asdf", "xxx"}

def norm_company(s: str) -> str:
    """Case, punctuation and plural-insensitive company name ('Khan Trader' == 'KHAN TRADERS')."""
    s = re.sub(r"[^a-z0-9 ]", "", str(s).lower())
    return " ".join(w[:-1] if w.endswith("s") and len(w) > 3 else w for w in s.split())

def message_intent(msg: str | None, asked_for: str | None) -> str:
    """Turn untrusted form text into a fixed intent label. The text itself is never passed on (L4, US-03).
    English and Hindi words map to the same label, so first language cannot change the result (L7)."""
    m = (msg or "").strip().lower()
    if m:
        for label in INTENT_ORDER:
            if any(k in m for k in INTENT_RULES[label]):
                return label
    return ASKED_FOR_INTENT.get(asked_for or "", "unclear")

def is_test_text(msg: str | None) -> bool:
    m = (msg or "").strip().lower()
    return m in TEST_WORDS

def size_band(emp: str) -> str:
    return emp

def pages_band(n: int) -> str:
    return "10+" if n >= 10 else ("4-9" if n >= 4 else "0-3")

def plan_interest(msg: str | None) -> str:
    m = re.search(r"(\d+)\s*users?", (msg or "").lower())
    if not m: return "not_stated"
    n = int(m.group(1))
    return "starter" if n <= 1 else "growth" if n <= 5 else "pro" if n <= 15 else "not_stated"

def build_payload(lead: RawLead, intent: str) -> AiPayload:
    """The only thing an outside AI may ever see: exactly the L4 list, no name, mobile, email or raw text."""
    return AiPayload(lead_id=lead.lead_id, business_type=lead.business_type, size_band=size_band(lead.employees),
        city=lead.city, source=lead.source, plan_interest=plan_interest(lead.form_message),
        behaviour={"pages_viewed_band": pages_band(lead.pages_viewed), "pricing_page": lead.visited_pricing_page,
                   "webinar": lead.attended_webinar, "asked_for": lead.asked_for or "none", "message_intent": intent})

def vault_of(lead: RawLead) -> PiiVault:
    return PiiVault(lead_id=lead.lead_id, company=lead.company, mobile_masked=lead.mobile_masked,
                    email_type=lead.email_type, form_message=lead.form_message)

def permissions(lead: RawLead, opted_out: bool = False) -> list[Permission]:
    """L1 consent per channel, L2 Do Not Disturb (call or demo requested is the only exception), L3 opt-out."""
    out = []
    consent = {"email": lead.consent_email, "whatsapp": lead.consent_whatsapp, "call": lead.consent_call}
    for ch in ("email", "whatsapp", "call"):
        if opted_out:
            out.append(Permission(channel=ch, allowed=False, reason="The lead opted out.", rule="L3")); continue
        if consent[ch] != "Yes":
            out.append(Permission(channel=ch, allowed=False, reason=f"No consent for {ch}.", rule="L1")); continue
        if ch in ("whatsapp", "call") and lead.phone_check != "Valid format":
            out.append(Permission(channel=ch, allowed=False, reason="Phone number is not valid.", rule="L1")); continue
        if lead.do_not_disturb == "Yes":
            if ch == "call" and lead.asked_for in DND_EXCEPTION:
                out.append(Permission(channel=ch, allowed=True, reason=f"On Do Not Disturb, but asked for: {lead.asked_for}.", rule="L2")); continue
            out.append(Permission(channel=ch, allowed=False, reason="On Do Not Disturb and did not ask for a call or demo.", rule="L2")); continue
        out.append(Permission(channel=ch, allowed=True, reason=f"Consent for {ch} given.", rule="L1"))
    return out

CONVERSATION_HOURS = 48   # L6: a rep conversation stays active for 48 hours after the last contact (client answer, Q3)

class Rules:
    """Holds what the rules layer must remember between leads: duplicate keys, opt-outs and the customer list."""
    def __init__(self, customers: list[dict] | None = None):
        self.cust = {(c["mobile_masked"], norm_company(c["company"])): c["account_id"] for c in (customers or [])}
        self.seen: dict[tuple[str, str], str] = {}
        self.opt_out: dict[str, str] = {}              # lead_id -> ISO time
        self.queue: dict[str, list[dict]] = {}         # scheduled messages per lead_id
        self.in_conversation: set[str] = set()         # lead_ids with an active rep conversation (from the CRM log)

    # L3: apply an opt-out to every list and every scheduled message, and record when
    def apply_opt_out(self, lead_id: str, at: str | None = None) -> dict:
        at = at or datetime.now(timezone.utc).isoformat()
        self.opt_out[lead_id] = at
        removed = len(self.queue.pop(lead_id, []))
        return {"lead_id": lead_id, "opted_out_at": at, "scheduled_messages_removed": removed}

    def schedule(self, lead_id: str, message: dict):
        if lead_id in self.opt_out:
            return False
        self.queue.setdefault(lead_id, []).append(message); return True

    def process(self, lead: RawLead, now: datetime | None = None) -> tuple[LeadClean, PiiVault]:
        vault = vault_of(lead)
        intent = message_intent(lead.form_message, lead.asked_for)
        key = (lead.mobile_masked, norm_company(lead.company))
        flags: list[str] = []
        status, reason, merged_into, acct = "ok", "", None, None
        opted = lead.lead_id in self.opt_out
        # 1. invalid phone: kept, marked, never silently dropped
        if lead.phone_check != "Valid format":
            status, reason = "unreachable", "Phone number is not valid (fake or wrong format). Kept and marked, not deleted."
        # 2. existing customer (L10)
        elif key in self.cust:
            status, acct = "diverted_to_support", self.cust[key]
            reason = f"Matches existing customer {acct}. Goes to customer support, not sales (L10)."
        # 3. duplicate (L9): never delete, never overwrite rep notes
        elif key in self.seen:
            status, merged_into = "merged", self.seen[key]
            reason = f"Same mobile and company as {merged_into}. Merged into it; rep notes untouched (L9)."
        # 4. support request in the form text from someone not on our customer list
        elif intent == "support_issue":
            status = "diverted_to_support"
            reason = "Form text is a support request. Customer list holds only 80 of 14,000 accounts, so check with support (L10)."
            flags.append("customer_match_unconfirmed")
        # 5. junk and non-buyers: marked with a reason (L9)
        elif is_test_text(lead.form_message):
            status, reason = "junk", "Test or empty text. Kept and marked as junk (L9)."
        elif lead.role in ("Student", "Job seeker") or intent == "not_a_buyer":
            status, reason = "junk", "Student, job seeker or research request, not a buyer. Kept and marked as junk (L9)."
        if lead.phone_check == "Valid format" and key not in self.seen and status != "merged":
            self.seen[key] = lead.lead_id               # first record becomes the master of its group
        if lead.last_rep_contact and now and 0 <= (now - datetime.fromisoformat(lead.last_rep_contact)).total_seconds() < CONVERSATION_HOURS * 3600:
            flags.append("in_conversation")
        if lead.lead_id in self.in_conversation or (merged_into and merged_into in self.in_conversation):
            flags.append("in_conversation")
        in_conv = "in_conversation" in flags
        clean = LeadClean(lead_id=lead.lead_id, status=status, status_reason=reason, merge_group=merged_into or (lead.lead_id if status == "ok" else None),
            merged_into=merged_into, customer_account=acct, flags=flags,
            permissions=permissions(lead, opted), in_conversation=in_conv,
            ai_payload=build_payload(lead, intent) if status == "ok" else None)
        return clean, vault

def can_auto_send(clean: LeadClean, channel: str) -> tuple[bool, str]:
    """Limited automated first touch (US-21): all of consent, DND, customer, conversation and opt-out must pass."""
    if clean.status != "ok":
        return False, f"Lead status is {clean.status}: {clean.status_reason}"
    if clean.in_conversation:
        return False, "A rep already has an active conversation with this lead (L6)."
    p = next((x for x in clean.permissions if x.channel == channel), None)
    if p is None or not p.allowed:
        return False, (p.reason if p else "Unknown channel.") + (f" ({p.rule})" if p and p.rule else "")
    if channel == "call":
        return False, "Calls are made by a person, never automated."
    return True, p.reason
