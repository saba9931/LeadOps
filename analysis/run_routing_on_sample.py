"""ANL-09 check: score + route the sample, normal pace (by day) and a stress day (all leads at once)."""
import sys, io, json, contextlib, collections
sys.path.insert(0, '.')
from datetime import datetime, timedelta
with contextlib.redirect_stdout(io.StringIO()):
    from analysis.run_rules_on_sample import leads, out
from core.score import score
from core.routing import Router

raw = {l.lead_id: l for l in leads}
def sc(l): return score({'lead_id': l.lead_id, 'Source': l.source, 'Business type': l.business_type, 'Employees': l.employees,
    'Email type': l.email_type, 'GSTIN given': l.gstin_given, 'Visited pricing page': l.visited_pricing_page, 'Asked for': l.asked_for or 'None'})
def run(stress):
    rt, res = Router(), []
    base = datetime(2026, 11, 30, 10, 0)           # a Monday; arrival time of day is not in the data, so 10:00 is assumed
    for c in sorted(out, key=lambda c: (raw[c.lead_id].arrived_day, c.lead_id)):
        l = raw[c.lead_id]; s = sc(l) if c.status == 'ok' else None
        when = base if stress else base + timedelta(days=l.arrived_day - 1)
        res.append((c, s, rt.route(c, s, l.city, l.source, l.asked_for, when)))
    return res
R = {}
for name, stress in (('normal_pace', False), ('stress_all_in_one_day', True)):
    res = run(stress); ct = collections.Counter(r.route_type for _, _, r in res)
    hots = [(s, r) for _, s, r in res if s and s.band == 'hot']
    R[name] = {'route_types': dict(ct), 'hot_leads': len(hots), 'hot_first_choice': sum(r.route_type == 'first_choice' for _, r in hots),
               'hot_alerts_to_manager': sum(r.alert_manager for _, r in hots), 'partner_reports': sum(r.partner_flag for _, _, r in res),
               'with_clock': sum(r.clock_due is not None for _, _, r in res)}
    if not stress:
        R[name]['fallback_reasons_sample'] = [r.fallback_reason for _, _, r in res if r.route_type == 'fallback'][:2]
json.dump(R, open('outputs/routing_on_sample.json', 'w'), indent=1); print(json.dumps(R, indent=1))
