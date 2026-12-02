"""ANL-08: explainable points score built from the 600 past outcomes, using only fields L7 allows.
Run: python analysis/score_model.py   -> config/score_table.json, outputs/ANL-08_model_card.md, outputs/score_eval.json
"""
import sys, io, json, contextlib
sys.path.insert(0, '.')
import numpy as np, pandas as pd
with contextlib.redirect_stdout(io.StringIO()):
    from analysis.as_is import P
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import RepeatedStratifiedKFold
from sklearn.metrics import roc_auc_score

FACTORS = ['Source', 'Business type', 'Employees', 'Email type', 'GSTIN given', 'Visited pricing page', 'Asked for']
# Left out on purpose: City and City tier (L7: routing only), 'Hours to first contact' and 'Outcome' (not known when a lead arrives).
D = P.copy(); D['Asked for'] = D['Asked for'].fillna('None').astype(str); D['won'] = D['won'].astype(int)
for f in FACTORS: D[f] = D[f].astype(str)
y = D['won'].values
X = pd.get_dummies(D[FACTORS], drop_first=False).astype(float)

def fit(Xtr, ytr, C=0.3):
    return LogisticRegression(C=C, max_iter=2000).fit(Xtr, ytr)

# 1. honest check: repeated 5-fold cross-validation (the model never scores rows it trained on)
cv = []
for C in (0.1, 0.3, 1.0):
    a = []
    for tr, te in RepeatedStratifiedKFold(n_splits=5, n_repeats=10, random_state=7).split(X, y):
        a.append(roc_auc_score(y[te], fit(X.iloc[tr], y[tr], C).predict_proba(X.iloc[te])[:, 1]))
    cv.append((C, float(np.mean(a)), float(np.std(a))))
C_best = max(cv, key=lambda t: t[1])[0]
m = fit(X, y, C_best)
coef = pd.Series(m.coef_[0], index=X.columns)

# 2. points table: per factor, the lowest value gets 0; the best possible lead gets 100
rel, floor = {}, 0.0
for f in FACTORS:
    cols = [c for c in X.columns if c.startswith(f + '_')]
    c = coef[cols]; lo = c.min(); floor += lo
    rel[f] = {k[len(f) + 1:]: float(v - lo) for k, v in c.items()}
best = sum(max(v.values()) for v in rel.values())
scale = 100.0 / best
table = {f: {k: int(round(v * scale)) for k, v in vals.items()} for f, vals in rel.items()}
def points(row): return sum(table[f][row[f]] for f in FACTORS)
D['pts'] = D.apply(points, axis=1)

# 3. cross-validated AUC of the rounded points table itself
cvp = []
for tr, te in RepeatedStratifiedKFold(n_splits=5, n_repeats=10, random_state=7).split(X, y):
    mm = fit(X.iloc[tr], y[tr], C_best); cc = pd.Series(mm.coef_[0], index=X.columns); t = {}
    bst = 0
    for f in FACTORS:
        cols = [c for c in X.columns if c.startswith(f + '_')]; lo = cc[cols].min()
        t[f] = {k[len(f) + 1:]: v - lo for k, v in cc[cols].items()}; bst += max(t[f].values())
    s = D.iloc[te].apply(lambda r: sum(t[f][r[f]] for f in FACTORS), axis=1)
    cvp.append(roc_auc_score(y[te], s))

# 4. bands: Hot is roughly the top tenth (about what the team could phone inside 30 minutes), Warm the next third
q = D['pts'].quantile([.65, .90]).values
cut_warm, cut_hot = int(round(q[0])), int(round(q[1]))
D['band'] = np.where(D['pts'] >= cut_hot, 'hot', np.where(D['pts'] >= cut_warm, 'warm', 'cold'))
bands = D.groupby('band')['won'].agg(['count', 'sum', 'mean']).round(3)
base = float(y.mean())
ev = {'rows': len(D), 'base_win_rate': round(base, 3), 'cv_auc_logistic': {str(c): [round(a, 3), round(s, 3)] for c, a, s in cv},
      'chosen_C': C_best, 'cv_auc_points_table_mean': round(float(np.mean(cvp)), 3), 'cv_auc_points_table_sd': round(float(np.std(cvp)), 3),
      'in_sample_auc_points': round(float(roc_auc_score(y, D['pts'])), 3), 'current_sheet_auc': 0.569,
      'cut_warm': cut_warm, 'cut_hot': cut_hot, 'bands': bands.reset_index().to_dict('records'),
      'hot_lift_vs_base': round(float(bands.loc['hot', 'mean'] / base), 2)}
# stand-in check: does the score sort leads by city tier or free mail in a way the old sheet did?
D['tier'] = P['City tier'].astype(str).values
ev['mean_points_by_city_tier'] = D.groupby('tier')['pts'].mean().round(1).to_dict()
ev['hot_share_by_city_tier'] = D.groupby('tier')['band'].apply(lambda s: round(float((s == 'hot').mean()), 3)).to_dict()
ev['mean_points_by_email'] = D.groupby('Email type')['pts'].mean().round(1).to_dict()
json.dump(ev, open('outputs/score_eval.json', 'w'), indent=1)
json.dump({'version': '1', 'rule': 'L7: no city, name, language or anything standing in for them. City is used only for routing.',
           'factors': table, 'bands': {'hot': cut_hot, 'warm': cut_warm, 'cold': 0}, 'max_points': 100}, open('config/score_table.json', 'w'), indent=1)
print(json.dumps(ev, indent=1)); print(json.dumps(table, indent=1))
