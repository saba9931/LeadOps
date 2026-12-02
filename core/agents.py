"""Three agents (Triage, Rep brief, Checker) plus the code checks that sit under the Checker. BLD-05 to BLD-08.
Design: the agents choose from fixed lists. The customer message is built by code from approved claim text, so an agent cannot invent a claim."""
from __future__ import annotations
import hashlib, itertools, json, re, time
from datetime import datetime, timezone
from pathlib import Path
from pydantic import ValidationError
from .llm import LLM, LLMError, CostTracker, GeminiLLM, GroqLLM
from .schema import AiPayload, TriageOut, BriefOut, CheckOut, AuditRecord, ScoreOut, RouteOut

ROOT = Path(__file__).resolve().parent.parent
CLAIMS = json.load(open(ROOT / "config" / "claims.json", encoding="utf-8"))
APPROVED = {c["id"]: c["text"] for c in CLAIMS["claims"] if c["status"] == "approved"}
PRICES = {p["price_inr_year"] for p in CLAIMS["plans"]}
PROMPT = {k: (ROOT / "config" / "prompts" / f"{k}_v1.txt").read_text(encoding="utf-8") for k in ("triage", "brief", "checker")}
BANNED = ["guarantee", "no more tax notice", "certified", "approved by", "number 1", "no. 1", "no.1", "free forever", "cheapest", "lowest price", "best price",
          "save time", "saves time", "save money", "saves money", "better than", "compared to", "decide today", "only today", "limited time", "iso 27001", "soc 2",
          "telugu", "kannada", "tamil", "marathi", "gujarati"]          # last five: language must never be mentioned (L7)

GREETING = "Hi {NAME}, thanks for your interest in Lekha Software."
CLOSING = "Reply here and a member of our team will get in touch."
PRICE_LINE = "Our plans are Rs 7,999 (Starter), Rs 18,999 (Growth) and Rs 39,999 (Pro) a year. Pay annually and get 10% off the first year."
COMPETITORS = ["tally", "zoho", "quickbooks", "busy ", "marg ", "vyapar", "cleartax", "myob", "xero"]
# Claims that need sign-off (SO-1..SO-4) or are never allowed (NV-*), caught in any wording. The customer message is also limited to approved sentences.
CLAIM_PATTERNS = [
    r"\b(?:cut|cuts|reduce|reduces|slash|slashes|halve|halves|save|saves|saving|shorten|shortens|speed(?:s)? up|accelerate|eliminate)s?\b[^.]{0,50}\b(?:time|work|effort|cost|costs|hours|days|minutes|billing|invoicing|paperwork|expenses|workload|errors|mistakes)\b",
    r"\b(?:by|in|to) half\b", r"\btwice as\b", r"\b\d+\s*x\b", r"\b\d+\s*(?:times)\b",
    r"\b\d+\s*(?:hours?|hrs?|minutes?|mins?|days?)\s+(?:a|per|each|every)\s+(?:day|week|month|year)\b",
    r"\b(?:faster|quicker|easier|cheaper|simpler|better|smarter)\s+than\b", r"\b(?:faster|quicker)\s+(?:billing|invoicing|filing|reconciliation|reporting)\b",
    r"\b(?:best|leading|top[- ]rated|most (?:secure|trusted|popular|reliable|advanced)|world[- ]class|unmatched|unbeatable|market leader|#\s*1)\b",
    r"\b(?:trusted by|used by|loved by|thousands of|millions of|hundreds of)\b", r"\b\d[\d,]*\s*\+?\s*(?:customers|businesses|retailers|shops|users|companies|clients)\b",
    r"\b(?:rated|rating|ratings|stars?|reviews?)\b", r"\b(?:audited|audit|certification|compliant|compliance|secure|encrypted|encryption)\b",
    r"\b(?:roi|return on investment|payback|increase (?:your )?(?:sales|revenue|profit)|grow (?:your )?(?:sales|revenue|profit))\b"]

_BREAK: dict = {}                 # model name -> time until which it is skipped (shared by warm server instances)
COOLDOWN = 15.0                   # used when the provider does not say how long to wait
MAX_REST, MAX_WAIT = 30.0, 4.0    # longest rest a model gets; longest a request will wait for a resting model
TRANSIENT = ("HTTP 429", "HTTP 5", "timed out", "Timeout", "URLError", "reset", "RemoteDisconnected")
_RR = itertools.count()
_CACHE: dict = {}                 # (step, payload hash) -> (model name, raw reply). Same input at temperature 0 gives the same answer, so a repeat reuses it.
CACHE_MAX = 600           # round-robin start, so parallel workers spread over the models instead of all hitting the first

def rest_for(msg: str) -> float:
    """How long a model should rest after an error: the wait the provider asked for ("try again in 7.4s", "retryDelay": "12s"), else a default."""
    m = re.search(r"try again in (?:(\d+)m)?([\d.]+)(ms|s)", msg) or re.search(r"retryDelay\D{1,6}([\d.]+)()s", msg)
    if not m: return COOLDOWN
    try:
        g = m.groups(); sec = (int(g[0]) * 60 if g[0] else 0) + float(g[1]) / (1000 if g[2] == "ms" else 1) if len(g) == 3 and g[2] != "" else float(g[0])
    except (ValueError, TypeError): return COOLDOWN
    return min(MAX_REST, max(2.0, sec + 1.0))

def now(): return datetime.now(timezone.utc).isoformat()

class Agents:
    def __init__(self, llms: list[LLM], cost: CostTracker | None = None):
        self.llms, self.cost, self.audit = llms, cost or CostTracker(), []
        self.reuse = any(isinstance(m, (GeminiLLM, GroqLLM)) for m in llms)    # reuse earlier answers only for real models

    def _call(self, step: str, payload: dict, lead_id: str, validate):
        """Spread calls over the models (round-robin). A model that hit a rate limit or server error rests for as long as the provider asked.
        If every model is resting, wait a few seconds for the first one, and if that is too long, stop and let the caller fall back to
        rules-only (a person is asked) instead of hammering models that will refuse. Returns the validated object or None."""
        if self.cost.stopped or not self.llms: return None
        user = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        key = (step, hashlib.sha256((PROMPT[step] + user).encode()).hexdigest())
        if self.reuse and key in _CACHE:
            name, text = _CACHE[key]
            try:
                obj = validate(json.loads(text))
                self.audit.append(AuditRecord(at=now(), step=step, lead_id=lead_id, payload_sent=payload, model='cache of ' + name, prompt_version='v1', tokens_in=0, tokens_out=0, cost_inr=0.0, result={'ok': True, 'cached': True}))
                return obj
            except (ValueError, ValidationError, TypeError, KeyError, AttributeError): _CACHE.pop(key, None)
        for attempt in (1, 2):
            transient = False
            ready = [m for m in self.llms if _BREAK.get(m.name, 0) <= time.time()]
            if not ready:
                soon = min(_BREAK.get(m.name, 0) for m in self.llms) - time.time()
                if soon <= MAX_WAIT:
                    time.sleep(max(0.0, soon) + 0.05); ready = [m for m in self.llms if _BREAK.get(m.name, 0) <= time.time()]
                if not ready: break
            k = next(_RR) % len(ready); ready = ready[k:] + ready[:k]
            for llm in ready:
                try:
                    text, ti, to = llm.complete(PROMPT[step], user)
                    c = self.cost.add(ti, to); obj = None
                    try: obj = validate(json.loads(text))
                    except (ValueError, ValidationError, TypeError, KeyError, AttributeError): pass
                    self.audit.append(AuditRecord(at=now(), step=step, lead_id=lead_id, payload_sent=payload, model=llm.name, prompt_version="v1",
                                                  tokens_in=ti, tokens_out=to, cost_inr=round(c, 6), result={"ok": obj is not None}))
                    if obj is not None:
                        if self.reuse and len(_CACHE) >= CACHE_MAX: _CACHE.pop(next(iter(_CACHE)))
                        if self.reuse: _CACHE[key] = (llm.name, text)
                        return obj
                except LLMError as e:
                    self.audit.append(AuditRecord(at=now(), step=step, lead_id=lead_id, payload_sent=payload, model=llm.name, prompt_version="v1", result={"error": str(e)}))
                    if any(t in str(e) for t in TRANSIENT): transient = True; _BREAK[llm.name] = time.time() + rest_for(str(e))
            if not transient: break
        return None

    # -- 1. Triage ------------------------------------------------------------------------------------------
    def triage(self, p: AiPayload) -> TriageOut:
        out = self._call("triage", p.model_dump(), p.lead_id, lambda d: TriageOut(lead_id=p.lead_id, **{k: v for k, v in d.items() if k != "lead_id"}))
        if out is None:                                                    # rules-only fallback
            mi = p.behaviour.get("message_intent", "unclear")
            out = TriageOut(lead_id=p.lead_id, intent=mi if mi in TriageOut.model_fields["intent"].annotation.__args__ else "unclear",
                            urgency="act_now" if p.behaviour.get("asked_for") == "Demo requested" else "this_week", plan_interest=p.plan_interest,
                            confidence=0.5, needs_human=True, reason_code="rules_only_fallback")
        # Models disagree on this flag for the same clear lead (live probe, 1 Dec 2026), so code decides: a person is asked only when the intent is unclear or confidence is low.
        # A fallback answer (no model) always asks a person.
        out.needs_human = out.reason_code == "rules_only_fallback" or out.intent == "unclear" or out.confidence < 0.6
        # Two signals: the model's reading and the code's own reading of the form text. If they clearly disagree, neither is trusted and a person looks.
        code_intent = p.behaviour.get("message_intent", "unclear")
        if out.reason_code != "rules_only_fallback" and code_intent not in ("unclear", out.intent) and out.intent != "unclear":
            out.needs_human = True; out.reason_code = "ai_rule_disagree"
        return out

    # -- 2. Rep brief ---------------------------------------------------------------------------------------
    def brief(self, p: AiPayload, tri: TriageOut, sc: ScoreOut, rt: RouteOut) -> tuple[BriefOut, list[str]]:
        ctx = {"lead": p.model_dump(), "triage": tri.model_dump(), "score": {"points": sc.points, "band": sc.band, "factors": [f.model_dump() for f in sc.factors]},
               "route": {"type": rt.route_type, "partner": rt.partner_flag}, "approved_claim_ids": sorted(APPROVED)}
        dropped: list[str] = []
        def v(d):
            ids = [i for i in d.get("claim_ids", []) if isinstance(i, str)]
            dropped.extend(i for i in ids if i not in APPROVED)
            return BriefOut(lead_id=p.lead_id, summary=str(d["summary"])[:400], reasons=[str(x)[:160] for x in d.get("reasons", [])][:3],
                            next_step=str(d["next_step"])[:200], message_draft="", claim_ids=[i for i in ids if i in APPROVED])
        b = self._call("brief", ctx, p.lead_id, v)
        if b is None:                                                      # rules-only fallback: a plain brief from the score
            top = sorted(sc.factors, key=lambda f: -f.points)[:3]
            b = BriefOut(lead_id=p.lead_id, summary=f"{sc.band.title()} lead ({sc.points} points). Intent: {tri.intent.replace('_', ' ')}.",
                         reasons=[f"{f.factor}: {f.value} (+{f.points})" for f in top], next_step="Call the lead.", message_draft="", claim_ids=["AC-5"])
        if not b.claim_ids: b.claim_ids = ["AC-5"]
        b.message_draft = self.build_message(b.claim_ids, tri)
        return b, dropped

    @staticmethod
    def build_message(claim_ids: list[str], tri: TriageOut) -> str:
        parts = [GREETING] + [APPROVED[i] for i in claim_ids]
        if tri.intent == "pricing_question":
            pl = {p["id"]: p for p in CLAIMS["plans"]}
            parts.append(PRICE_LINE)
        parts.append(CLOSING)
        return " ".join(parts)

    # -- 3. Checker (code floor + independent AI) ------------------------------------------------------------
    @staticmethod
    def text_checks(text: str) -> list[str]:
        """Checks that apply to any outgoing text: banned phrases, discounts, prices, personal data."""
        fails, low = [], text.lower()
        if any(w in low for w in BANNED): fails.append("banned_phrase")
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*%", text):
            if float(m.group(1)) != 10.0: fails.append("unapproved_discount"); break
        for m in re.finditer(r"(?:\u20b9|rs\.?|inr)\s*([\d,]+)", low):
            if int(m.group(1).replace(",", "") or 0) not in PRICES: fails.append("price_not_on_list"); break
        if re.search(r"\d{10}|@", text): fails.append("personal_data_in_text")
        return fails

    @staticmethod
    def claim_checks(text: str) -> list[str]:
        """Claims that need sign-off or are never allowed, in any wording; plus named competitors."""
        low = " " + text.lower() + " "; fails = []
        if any(re.search(p, low) for p in CLAIM_PATTERNS): fails.append("unapproved_claim_wording")
        if any(c in low for c in COMPETITORS): fails.append("named_competitor")
        return fails

    @staticmethod
    def only_approved_text(draft: str) -> bool:
        """True when the customer message is made of nothing but the greeting, approved claims, the price line and the closing."""
        rest = draft
        for piece in sorted([GREETING, CLOSING, PRICE_LINE, *APPROVED.values()], key=len, reverse=True): rest = rest.replace(piece, "")
        return not rest.strip()

    @staticmethod
    def code_checks(b: BriefOut) -> list[str]:
        fails = []
        if any(i not in APPROVED for i in b.claim_ids): fails.append("unapproved_claim_id")
        fails += Agents.text_checks(" ".join([b.summary, b.next_step, *b.reasons, b.message_draft]))
        if b.message_draft.count("{NAME}") != 1: fails.append("name_placeholder")
        if not Agents.only_approved_text(b.message_draft): fails.append("unapproved_text")
        fails += Agents.claim_checks(b.message_draft)
        return list(dict.fromkeys(fails))

    @staticmethod
    def safe_name(company: str) -> str:
        """The company name is free text typed by the lead, so it is used only if it looks like a plain business name."""
        c = " ".join(str(company).split())
        ok = re.fullmatch(r"[A-Za-z0-9 .&'-]{2,40}", c) and len(c.split()) <= 4
        return f"{c} team" if ok else "there"

    def check(self, b: BriefOut) -> CheckOut:
        fails = self.code_checks(b)
        ctx = {"brief": {"summary": b.summary, "reasons": b.reasons, "next_step": b.next_step}, "message": b.message_draft,
               "approved_claims": APPROVED, "price_list": sorted(PRICES), "approved_offers": [r["text"] for r in CLAIMS.get("price_rules", []) if r.get("automated_ok")], "banned_topics": [c["text"] for c in CLAIMS["claims"] if c["status"] != "approved"]}
        ai = self._call("checker", ctx, b.lead_id, lambda d: CheckOut(lead_id=b.lead_id, verdict=d["verdict"], failed_checks=[str(x)[:60] for x in d.get("failed_checks", [])]))
        if ai is None: fails.append("checker_unavailable")
        elif ai.verdict == "block": fails += ai.failed_checks or ["checker_blocked"]
        return CheckOut(lead_id=b.lead_id, verdict="block" if fails else "pass", failed_checks=list(dict.fromkeys(fails)))
