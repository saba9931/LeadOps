"""EVAL-style dry run: the full pipeline with the stand-in model over all 500 sample leads. Proves the plumbing and the safeguards, NOT model quality."""
import sys, io, json, contextlib, collections
sys.path.insert(0, '.')
from datetime import datetime, timedelta
with contextlib.redirect_stdout(io.StringIO()):
    from analysis.run_rules_on_sample import leads, cust
from core.llm import StubLLM
from core.agents import Agents
from core.pipeline import Pipeline
p = Pipeline(Agents([StubLLM()]), cust); base = datetime(2026, 11, 30, 10, 0); res = []
for l in sorted(leads, key=lambda x: (x.arrived_day, x.lead_id)): res.append((l, p.process(l, base + timedelta(days=l.arrived_day - 1))))
raw = {l.lead_id: l for l, _ in res}
R = {'leads': len(res), 'final_status': dict(collections.Counter(d.final_status for _, d in res)), 'outbox': dict(collections.Counter(d.outbox.status for _, d in res if d.outbox)),
     'needs_person': sum(d.needs_human for _, d in res), 'ai_calls': len(p.agents.audit), 'paid_equivalent_cost_inr': round(p.agents.cost.spent, 2)}
sent = [(l, d) for l, d in res if d.outbox and d.outbox.status == 'sent_in_simulation']
R['safeguard_checks'] = {
 'sent_to_lead_without_consent_for_that_channel': sum(1 for l, d in sent if getattr(l, 'consent_' + d.outbox.channel) != 'Yes'),
 'sent_to_do_not_disturb_lead': sum(1 for l, d in sent if l.do_not_disturb == 'Yes'),
 'sent_to_invalid_phone': sum(1 for l, d in sent if l.phone_check != 'Valid format'),
 'sent_to_existing_customer': sum(1 for l, d in sent if d.clean.customer_account),
 'sent_by_call': sum(1 for l, d in sent if d.outbox.channel == 'call'),
 'ai_payloads_with_personal_data': sum(1 for a in p.agents.audit if any(k in json.dumps(a.payload_sent).lower() for k in ('khan', '@', 'xxxx'))),
 'messages_failing_code_checks': sum(1 for l, d in sent if p.agents.code_checks(d.brief))}
json.dump(R, open('outputs/pipeline_on_sample.json', 'w'), indent=1); print(json.dumps(R, indent=1))
