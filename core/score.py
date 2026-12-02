"""Explainable points score (ANL-08). Reads config/score_table.json. Every point is shown with its reason (US-08)."""
import json
from pathlib import Path
from .schema import AiPayload, ScoreFactor, ScoreOut
T = json.load(open(Path(__file__).resolve().parent.parent / "config" / "score_table.json"))
LABEL = {"Source": "Source", "Business type": "Business type", "Employees": "Size", "Email type": "Email type",
         "GSTIN given": "GSTIN given", "Visited pricing page": "Visited pricing page", "Asked for": "Asked for"}

def score(lead_values: dict) -> ScoreOut:
    """lead_values holds the seven allowed fields by their table names. City is deliberately not accepted (L7)."""
    fs, total = [], 0
    for f, tbl in T["factors"].items():
        v = str(lead_values.get(f, "None")); p = tbl.get(v, 0); total += p
        fs.append(ScoreFactor(factor=LABEL[f], value=v, points=p))
    band = "hot" if total >= T["bands"]["hot"] else "warm" if total >= T["bands"]["warm"] else "cold"
    return ScoreOut(lead_id=lead_values.get("lead_id", ""), points=total, band=band, hot_threshold=T["bands"]["hot"], factors=fs)
