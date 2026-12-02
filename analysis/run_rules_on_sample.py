"""ANL-05/06 check: run the rules layer over the 500 sample leads and count what it catches."""
import sys, json, collections
sys.path.insert(0, '.')
import pandas as pd
from analysis.as_is import L, E, C
from core.schema import RawLead
from core.rules import Rules, can_auto_send

def to_raw(r):
    g = lambda k: (None if pd.isna(r[k]) else r[k])
    return RawLead(lead_id=r['Lead ID'], arrived_day=int(r['Day']), source=r['Source'], campaign=g('Campaign'), company=r['Company'],
        business_type=r['Business type'], city=r['City'], employees=str(r['Employees (reported)']), role=g('Role'),
        email_type=r['Email type'], mobile_masked=r['Mobile (masked)'], phone_check=r['Phone check'], gstin_given=r['GSTIN given'],
        consent_email=r['Consent: email'], consent_whatsapp=r['Consent: WhatsApp'], consent_call=r['Consent: call'],
        do_not_disturb=r['Do Not Disturb'], asked_for=g('Asked for'), pages_viewed=int(r['Pages viewed']),
        visited_pricing_page=r['Visited pricing page'], attended_webinar=r['Attended webinar'], form_message=g('Form message'))

cust = [{'account_id': r['Account ID'], 'company': r['Company'], 'mobile_masked': r['Mobile (masked)']} for _, r in E.iterrows()]
rules = Rules(cust)
leads = [to_raw(r) for _, r in L.sort_values(['Day','Lead ID']).iterrows()]
out = [rules.process(l)[0] for l in leads]
st = collections.Counter(c.status for c in out)
print('status counts:', dict(st))
ok = [c for c in out if c.status == 'ok']
sendable = sum(can_auto_send(c, 'email')[0] or can_auto_send(c, 'whatsapp')[0] for c in out)
print('leads where an automated first touch is allowed:', sendable)
# privacy check: nothing personal in any AI payload
bad = [c.lead_id for c in ok if any(k in json.dumps(c.ai_payload.model_dump()).lower() for k in ('khan','traders','@'))]
print('payload privacy leaks:', len(bad))
# DND check against the as-is: leads on DND with no demo/callback request must never be callable
raw = {l.lead_id: l for l in leads}
viol = [c.lead_id for c in out if raw[c.lead_id].do_not_disturb == 'Yes' and raw[c.lead_id].asked_for not in ('Demo requested','Callback requested')
        and any(p.channel in ('call','whatsapp','email') and p.allowed for p in c.permissions)]
print('DND leads (no exception) with any channel allowed:', len(viol))
print('keys of ai_payload:', sorted(ok[0].ai_payload.model_dump().keys()))
json.dump({'status_counts': dict(st), 'sendable': sendable}, open('outputs/rules_on_sample.json','w'), indent=1)
