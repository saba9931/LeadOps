"""EVAL-02: backtest on the 553 past leads that were actually reached (the 47 never reached are left out).
Honest design: every lead is scored by a model that never saw it (cross-validation), then ranked.
Run: python analysis/backtest.py  ->  outputs/backtest.json
"""
import sys, io, json, contextlib, warnings
warnings.filterwarnings('ignore'); sys.path.insert(0, '.')
with contextlib.redirect_stdout(io.StringIO()):
    from analysis.as_is import P
import numpy as np, pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import RepeatedStratifiedKFold
from sklearn.metrics import roc_auc_score

F = ['Source', 'Business type', 'Employees', 'Email type', 'GSTIN given', 'Visited pricing page', 'Asked for']
D = P.copy(); D['Asked for'] = D['Asked for'].fillna('None').astype(str)
D = D[D['Outcome'] != 'No contact reached'].reset_index(drop=True)
y = D['won'].values; n = len(D); wins = int(y.sum())
X = pd.get_dummies(D[F].astype(str)).astype(float)
hrs = D['Hours to first contact'].astype(float).values

# 1. out-of-fold scores (average over 20 repeats of 5-fold so each lead is scored by models that never saw it)
oof = np.zeros(n); cnt = np.zeros(n)
for tr, te in RepeatedStratifiedKFold(n_splits=5, n_repeats=20, random_state=5).split(X, y):
    m = LogisticRegression(C=1.0, max_iter=3000).fit(X.iloc[tr], y[tr]); oof[te] += m.predict_proba(X.iloc[te])[:, 1]; cnt[te] += 1
oof /= cnt
old = D['score'].astype(float).values
rng = np.random.default_rng(1)

def capture(score, frac):
    k = int(round(n * frac)); idx = np.argsort(-score + rng.normal(0, 1e-9, n))[:k]; return y[idx].sum() / wins
out = {'leads_reached': n, 'wins': wins, 'base_win_rate': round(wins / n, 3), 'auc_new_out_of_fold': round(float(roc_auc_score(y, oof)), 3),
       'auc_old_sheet': round(float(roc_auc_score(y, old)), 3), 'capture': {}}
# 2. capacity backtest: if reps could only work the top X% of leads, what share of the wins would sit inside that group?
for frac in (0.10, 0.20, 0.30, 0.50):
    b = {'new_score': [], 'old_sheet': []}
    for _ in range(300):                                           # bootstrap for a range
        s = rng.integers(0, n, n); yy = y[s]; w = max(yy.sum(), 1); k = int(round(n * frac))
        for name, sc in (('new_score', oof[s]), ('old_sheet', old[s])):
            idx = np.argsort(-(sc + rng.normal(0, 1e-9, n)))[:k]; b[name].append(yy[idx].sum() / w)
    out['capture'][f'top_{int(frac*100)}pct'] = {'random': round(frac, 3), 'new_score': round(capture(oof, frac), 3), 'old_sheet': round(capture(old, frac), 3),
        'new_score_90pct_range': [round(float(np.percentile(b['new_score'], 5)), 3), round(float(np.percentile(b['new_score'], 95)), 3)],
        'old_sheet_90pct_range': [round(float(np.percentile(b['old_sheet'], 5)), 3), round(float(np.percentile(b['old_sheet'], 95)), 3)]}

# 3. speed of first contact versus winning
bins = [(-1, 2, 'within 2 hours'), (2, 12, '2 to 12 hours'), (12, 24, '12 to 24 hours'), (24, 1e9, 'over 24 hours')]
sp = []
for lo, hi, name in bins:
    mk = (hrs > lo) & (hrs <= hi); sp.append({'band': name, 'leads': int(mk.sum()), 'wins': int(y[mk].sum()), 'win_rate': round(float(y[mk].mean()), 3)})
out['speed_vs_win'] = sp
out['speed_alone_auc'] = round(float(roc_auc_score(y, -hrs)), 3)
# 4. same comparison after allowing for lead quality (so fast contact is not just "good leads get called first")
def odds_ratio(idx):
    q = np.log(oof[idx] / (1 - oof[idx])); Z = np.column_stack([q, (hrs[idx] <= 12).astype(float)])
    m = LogisticRegression(C=100, max_iter=3000).fit(Z, y[idx]); return float(np.exp(m.coef_[0][1]))
ors = [odds_ratio(rng.integers(0, n, n)) for _ in range(300)]
out['fast_contact_odds_ratio'] = {'meaning': 'odds of winning if first contact is within 12 hours, versus later, after allowing for lead quality',
    'estimate': round(odds_ratio(np.arange(n)), 2), 'range_90pct': [round(float(np.percentile(ors, 5)), 2), round(float(np.percentile(ors, 95)), 2)]}
# 5. what a 30-minute rule could be worth, as a range (association, not proof)
slow = hrs > 12; fast_rate = float(y[hrs <= 12].mean()); slow_n = int(slow.sum()); extra = slow_n * (fast_rate - float(y[slow].mean()))
out['if_slow_leads_were_reached_fast'] = {'leads_reached_after_12h': slow_n, 'win_rate_fast': round(fast_rate, 3), 'win_rate_slow': round(float(y[slow].mean()), 3),
    'extra_wins_if_all_matched_fast_rate': round(extra, 1), 'extra_wins_if_half_the_gap_is_real': round(extra / 2, 1),
    'caveat': 'This is an association in past data. Fast contact may partly reflect better leads. Only a pilot can confirm it.'}
json.dump(out, open('outputs/backtest.json', 'w'), indent=1); print(json.dumps(out, indent=1))
