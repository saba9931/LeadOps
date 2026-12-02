"""The whole workflow for one lead: rules -> triage -> score -> route -> brief -> checker -> simulated outbox. BLD-09 to BLD-11."""
from __future__ import annotations
from datetime import datetime, timezone
from .schema import RawLead, Decision, OutboxRecord
from .rules import Rules, can_auto_send
from .score import score
from .routing import Router
from .agents import Agents

class Pipeline:
    def __init__(self, agents: Agents, customers=None, rules: Rules | None = None, router: Router | None = None):
        self.agents, self.rules, self.router = agents, rules or Rules(customers), router or Router()
        self.outbox: list[OutboxRecord] = []; self.messages: dict[str, str] = {}

    def _out(self, lead_id, channel, status, reason, tpl=None):
        r = OutboxRecord(lead_id=lead_id, channel=channel, template_id=tpl, status=status, reason=reason, at=datetime.now(timezone.utc).isoformat()); self.outbox.append(r); return r

    def process(self, lead: RawLead, arrived: datetime) -> Decision:
        return self.process_batch([lead], arrived, workers=1)[0]

    def process_batch(self, leads, arrived: datetime, workers: int = 6) -> list:
        """Same steps as before, but the slow AI calls for all leads run side by side (Vercel stops a request after 60 s).
        Steps that keep state (duplicates, rep capacity) still run one lead at a time, in arrival order, so results do not change."""
        from concurrent.futures import ThreadPoolExecutor
        pool = ThreadPoolExecutor(max_workers=max(1, workers))
        try:
            ctx = {}
            for lead in leads:                                   # 1. rules, in order
                clean, vault = self.rules.process(lead, arrived)
                ctx[lead.lead_id] = {"lead": lead, "clean": clean, "vault": vault, "d": Decision(lead_id=lead.lead_id, final_status="", needs_human=False, clean=clean), "done": False}
            ok = [c for c in ctx.values() if c["clean"].status == "ok"]
            for c, t in zip(ok, pool.map(lambda c: self.agents.triage(c["clean"].ai_payload), ok)):   # 2. triage, in parallel
                c["tri"] = t
            pending = []
            for lead in leads:                                   # 3. divert, score, route: one at a time, in order
                c = ctx[lead.lead_id]; clean, d = c["clean"], c["d"]
                if clean.status != "ok":
                    d.route = self.router.route(clean, None, lead.city, lead.source, lead.asked_for, arrived)
                    d.final_status = {"diverted_to_support": "diverted", "merged": "merged", "unreachable": "unreachable", "junk": "junk"}[clean.status]
                    d.human_reason = clean.status_reason; d.needs_human = False
                    d.outbox = self._out(lead.lead_id, None, "blocked", clean.status_reason); c["done"] = True; continue
                tri = d.triage = c["tri"]
                # the agent may spot what keyword rules missed: it can divert or flag, it cannot delete anything (L9, L10)
                if tri.intent == "support_issue":
                    clean.status, clean.status_reason = "diverted_to_support", "Triage read this as a support request. Check against customer list (L10)."
                    d.route = self.router.route(clean, None, lead.city, lead.source, lead.asked_for, arrived)
                    d.final_status, d.needs_human, d.human_reason = "diverted", True, clean.status_reason
                    d.outbox = self._out(lead.lead_id, None, "blocked", clean.status_reason); c["done"] = True; continue
                d.score = score({"lead_id": lead.lead_id, "Source": lead.source, "Business type": lead.business_type, "Employees": lead.employees,
                                 "Email type": lead.email_type, "GSTIN given": lead.gstin_given, "Visited pricing page": lead.visited_pricing_page, "Asked for": lead.asked_for or "None"})
                d.route = self.router.route(clean, d.score, lead.city, lead.source, lead.asked_for, arrived)
                pending.append(c)
            for c, r in zip(pending, pool.map(lambda c: self.agents.brief(c["clean"].ai_payload, c["d"].triage, c["d"].score, c["d"].route), pending)):   # 4. brief, in parallel
                c["d"].brief, c["dropped"] = r
            for c, k in zip(pending, pool.map(lambda c: self.agents.check(c["d"].brief), pending)):   # 5. checker, in parallel
                c["d"].check = k
            for c in pending:                                    # 6. outbox gates, one at a time
                lead, clean, vault, d = c["lead"], c["clean"], c["vault"], c["d"]
                tri, rt, b, ck, dropped = d.triage, d.route, d.brief, d.check, c["dropped"]
                reasons = []
                if tri.needs_human: reasons.append(f"Triage unsure ({tri.reason_code}).")
                if tri.intent == "not_a_buyer": reasons.append("Triage thinks this is not a buyer. A person confirms before it is marked junk.")
                if rt.alert_manager: reasons.append("Hot lead without its first-choice rep: " + rt.fallback_reason)
                if rt.route_type == "manager_queue": reasons.append("No rep available. " + rt.fallback_reason)
                if dropped: reasons.append(f"Brief tried unapproved claims {dropped}; they were removed.")
                late_block = False
                if ck.verdict == "block":
                    d.outbox = self._out(lead.lead_id, None, "blocked", "Checker blocked: " + ", ".join(ck.failed_checks)); reasons.append("Message blocked: " + ", ".join(ck.failed_checks))
                else:
                    for ch in ("email", "whatsapp"):
                        ok_, why = can_auto_send(clean, ch)
                        if ok_:
                            final = b.message_draft.replace("{NAME}", self.agents.safe_name(vault.company))
                            bad = self.agents.text_checks(final)          # the finished text is checked again, after the name is added
                            if bad:
                                d.outbox = self._out(lead.lead_id, None, "blocked", "Final text blocked: " + ", ".join(bad)); reasons.append("Message blocked: " + ", ".join(bad)); late_block = True
                            else:
                                self.messages[lead.lead_id] = final
                                d.outbox = self._out(lead.lead_id, ch, "sent_in_simulation", why, "ack_v1")
                            break
                    else:
                        d.outbox = self._out(lead.lead_id, None, "held", "No channel is allowed for an automatic message: " + can_auto_send(clean, "email")[1])
                d.needs_human = bool(reasons); d.human_reason = " ".join(reasons)
                d.final_status = "blocked" if (ck.verdict == "block" or late_block) else "routed"
            out = []
            for lead in leads:
                d = ctx[lead.lead_id]["d"]
                d.audit = [a for a in self.agents.audit if a.lead_id == lead.lead_id]
                out.append(d)
            order = {l.lead_id: i for i, l in enumerate(leads)}
            self.outbox.sort(key=lambda r: order.get(r.lead_id, 10**9))   # keep the outbox in arrival order
            return out
        finally:
            pool.shutdown(wait=False)
