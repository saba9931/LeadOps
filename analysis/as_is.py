"""ANL-01: measure how leads are handled today, from the case data pack. Run: python analysis/as_is.py"""
import json, re, sys
import pandas as pd
F = '/mnt/user-data/uploads/0dd51406-3-case-data-pack.xlsx'
def load(sheet, key):
    raw = pd.read_excel(F, sheet_name=sheet, header=None, keep_default_na=False, na_values=[''])
    i = raw.index[raw.iloc[:, 0].astype(str).str.strip() == key][0]
    df = raw.iloc[i+1:].copy(); df.columns = raw.iloc[i].tolist()
    return df.dropna(how='all').reset_index(drop=True)
L = load('Leads (sample)', 'Lead ID'); C = load('CRM activity log', 'Lead ID')
E = load('Existing customers', 'Account ID'); P = load('Past outcomes', 'Case')
M = L.merge(C, on='Lead ID')
M['hfa'] = pd.to_numeric(M['Hours to first action'], errors='coerce')
acted = M[M['First action'] != 'None']
def norm(s):
    s = re.sub(r'[^a-z0-9 ]', '', str(s).lower()); return ' '.join(w[:-1] if w.endswith('s') and len(w) > 3 else w for w in s.split())
M['cn'] = M['Company'].map(norm)
R = {}
R['leads'] = len(M)
R['never_acted'] = int((M['First action'] == 'None').sum())
R['hours_to_first_action'] = {'n': int(len(acted)), 'median': round(float(acted['hfa'].median()), 1),
    'p25': round(float(acted['hfa'].quantile(.25)), 1), 'p75': round(float(acted['hfa'].quantile(.75)), 1),
    'within_30_min': int((acted['hfa'] <= 0.5).sum()), 'within_24h': int((acted['hfa'] <= 24).sum()), 'over_72h': int((acted['hfa'] > 72).sum())}
R['hours_to_assign_median'] = round(float(pd.to_numeric(M['Hours to assign']).median()), 1)
R['assigned_how'] = M['Assigned how'].value_counts().to_dict()
R['first_action_channel'] = acted['First action'].value_counts().to_dict()
# consent (L1)
ch = {'Call': 'Consent: call', 'Email': 'Consent: email', 'WhatsApp': 'Consent: WhatsApp'}
R['no_consent_first_contact'] = {k: int(((acted['First action'] == k) & (acted[v] == 'No')).sum()) for k, v in ch.items()}
R['no_consent_first_contact']['total'] = sum(R['no_consent_first_contact'].values()); R['contacted_total'] = int(len(acted))
# DND (L2)
dnd = M[M['Do Not Disturb'] == 'Yes']; exc = dnd['Asked for'].isin(['Demo requested', 'Callback requested'])
R['dnd'] = {'total': int(len(dnd)), 'asked_for_exception': int(exc.sum()), 'no_exception': int((~exc).sum()),
    'no_exception_contacted': int(((~exc) & (dnd['First action'] != 'None')).sum()),
    'no_exception_called': int(((~exc) & (dnd['First action'] == 'Call')).sum())}
# customers (L10)
cust = M[M['Mobile (masked)'].isin(E['Mobile (masked)'])]
R['existing_customers_in_leads'] = {'matches': int(len(cust)), 'called_by_sales': int((cust['First action'] == 'Call').sum()),
    'still_status_new_or_contacted_or_lost': cust['Status now'].value_counts().to_dict(),
    'support_type_messages': int(cust['Form message'].isin(['My account login is not working, please help.', 'Need help with my existing invoices, not able to export.']).sum())}
# duplicates (L9)
ok = M[M['Phone check'] == 'Valid format']; dup = ok[ok.duplicated('Mobile (masked)', keep=False)]
R['duplicates'] = {'rows': int(len(dup)), 'groups': int(dup['Mobile (masked)'].nunique()),
    'extra_rows': int(len(dup) - dup['Mobile (masked)'].nunique()),
    'same_company_after_normalising': bool(dup.groupby('Mobile (masked)')['cn'].nunique().eq(1).all()),
    'crm_status_merged': int((M['Status now'] == 'Merged').sum())}
R['invalid_phone'] = {'rows': int((M['Phone check'] == 'Invalid format').sum()),
    'called': int(((M['Phone check'] == 'Invalid format') & (M['First action'] == 'Call')).sum()),
    'fake_numbers': M[M['Phone check'] == 'Invalid format']['Mobile (masked)'].value_counts().to_dict()}
# junk and non-buyers
test = ['test', 'asdf test', 'abc', 'xxxxx', 'hello']
nb = ['Looking for an accounts job, do you have openings?', 'I am a commerce student working on a project, can I get free access?', 'Want to see your product features and pricing for market research.']
M['nonbuyer'] = M['Form message'].isin(test + nb) | M['Role'].isin(['Student', 'Job seeker'])
R['non_buyers'] = {'looks_like_junk_or_non_buyer': int(M['nonbuyer'].sum()), 'called_by_sales': int((M['nonbuyer'] & (M['First action'] == 'Call')).sum()),
    'crm_marked_junk': int((M['Status now'] == 'Junk').sum())}
# current score vs outcomes
def score(r):
    s = 15 if r['Email type'] == 'Company domain' else -10
    s += {'1 to 5': 0, '6 to 20': 10, '21 to 100': 20, '101 to 250': 10, '250+': 0}[r['Employees']]
    s += 10 if r['GSTIN given'] == 'Yes' else 0
    s += 10 if r['Visited pricing page'] == 'Yes' else 0
    s += {'Demo requested': 20, 'Callback requested': 10, 'Pricing request': 5}.get(r['Asked for'], 0)
    s += {'Event': 10, 'CA partner referral': 10, 'Paid social': -5}.get(r['Source'], 0)
    return s + (-10 if r['City tier'] == 3 else 0)
P['won'] = (P['Outcome'] == 'Won').astype(int); P['score'] = P.apply(score, axis=1)
from sklearn.metrics import roc_auc_score
R['current_score'] = {'auc': round(float(roc_auc_score(P['won'], P['score'])), 3), 'uses_city_tier_breach_of_L7': True,
    'won_rate': round(float(P['won'].mean()), 3), 'won': int(P['won'].sum()), 'contacted': int(len(P)),
    'win_rate_by_city_tier': P.groupby('City tier')['won'].mean().round(3).to_dict(),
    'win_rate_by_email': P.groupby('Email type')['won'].mean().round(3).to_dict(),
    'win_rate_by_source': P.groupby('Source')['won'].mean().round(3).to_dict()}
# demand against capacity
reps = json.load(open('config/reps.json'))['reps']
R['capacity'] = {'inside_active': sum(r['capacity'] for r in reps if r['role'] == 'inside' and r['status'] == 'Active'),
    'field': sum(r['capacity'] for r in reps if r['role'] == 'field'), 'partner': 20,
    'leads_per_working_day_at_6500_a_month': round(6500 / 26)}
cities_r3 = ['Hyderabad', 'Bengaluru', 'Hubballi']
R['r3_leave_cities_share_of_sample'] = round(float(M['City'].isin(cities_r3).mean()), 3)
R['assigned_to_R3'] = int((M['Assigned to'] == 'R3').sum())
json.dump(R, open('outputs/as_is_figures.json', 'w'), indent=1, default=str)
print(json.dumps(R, indent=1, default=str))
