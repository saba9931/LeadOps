"""Lekha lead workflow API (FastAPI on Vercel). BLD-12.
Access code on every data route. No database: each call is processed on its own (duplicates are found inside the batch sent).
Keys are read from server environment variables: GEMINI_API_KEY, GROQ_API_KEY, ACCESS_CODE. Nothing is stored."""
import os, sys, json, hmac, urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from core.schema import RawLead
from core.llm import GeminiLLM, GroqLLM, LLMError, CostTracker, StubLLM
from core.agents import Agents
from core.pipeline import Pipeline
from core import ingest

app = FastAPI(title="Lekha lead workflow", docs_url=None, redoc_url=None)
IST = timezone(timedelta(hours=5, minutes=30))
CUSTOMERS = json.load(open(ROOT / "data" / "customers.json"))

def llms():
    out = []
    if os.environ.get("FORCE_RULES_ONLY") == "1": return out
    if os.environ.get("USE_STUB") == "1": return [StubLLM()]
    # Free tiers allow only a few calls a minute per model, so a second and third model take over when one is busy.
    # Each model keeps its own limit. The audit log names the model that really answered.
    # Order = first choice first. Free tiers allow only a few calls a minute per model, so the next model takes over when one is busy or refuses.
    # Each model has its own limit. The audit log names the model that really answered. Chosen from the live connection test of 1 Dec 2026.
    for make in (lambda: GroqLLM(model="openai/gpt-oss-120b"), _lite, lambda: GroqLLM(model="qwen/qwen3.8-27b"), GeminiLLM, lambda: GroqLLM(model="openai/gpt-oss-20b")):
        try: out.append(make())
        except LLMError: pass
    return out

def _lite():
    m = GeminiLLM(model="gemini-flash-lite-latest"); m.picked = True; return m

def need_code(x_access_code: str | None):
    want = os.environ.get("ACCESS_CODE", "")
    if not want or not x_access_code or not hmac.compare_digest(want.encode(), x_access_code.encode()):
        raise HTTPException(401, "Access code missing or wrong")

class Batch(BaseModel):
    leads: list[RawLead]
    arrived: str | None = None
    rules_only: bool = False          # the control room's "stop AI" switch
    state: dict | None = None         # what the rules and router must remember between chunks of one big file

def _get_state(p) -> dict:
    return {"seen": [[k[0], k[1], v] for k, v in p.rules.seen.items()], "used": [[r, d.isoformat(), n] for (r, d), n in p.router.used.items()]}

def _set_state(p, st: dict | None):
    if not st: return
    from datetime import date
    p.rules.seen = {(a, b): c for a, b, c in st.get("seen", [])}
    p.router.used = {(r, date.fromisoformat(d)): n for r, d, n in st.get("used", [])}

def _run(b: Batch) -> dict:
    if len(b.leads) > 25: raise HTTPException(413, "At most 25 leads per call (free-tier model limits)")
    cost = CostTracker(); ag = Agents([] if b.rules_only else llms(), cost); p = Pipeline(ag, CUSTOMERS); _set_state(p, b.state)
    t = datetime.fromisoformat(b.arrived) if b.arrived else datetime.now(IST).replace(tzinfo=None)
    rows = [{"decision": d.model_dump(), "message": p.messages.get(d.lead_id)} for d in p.process_batch(b.leads, t)]
    return {"mode": "rules_only" if (b.rules_only or not ag.llms) else "live", "rows": rows, "arrived": t.isoformat(), "state": _get_state(p),
            "cost": {"spent_inr": round(cost.spent, 4), "calls": cost.calls, "ceiling_inr": cost.ceiling, "stopped": cost.stopped},
            "audit": [a.model_dump() for a in ag.audit]}

@app.get("/api/health")
def health():
    m = [x.name for x in llms()]
    return {"ok": True, "mode": "live" if m else "rules_only", "models": m, "access_code_set": bool(os.environ.get("ACCESS_CODE"))}

@app.get("/api/evidence")
def evidence(): return Response(open(ROOT / "config" / "evidence.json", "rb").read(), media_type="application/json")

@app.get("/api/demo")
def demo(x_access_code: str | None = Header(default=None)):
    need_code(x_access_code); return json.load(open(ROOT / "data" / "demo_leads.json"))

@app.post("/api/process")
def process(b: Batch, x_access_code: str | None = Header(default=None)):
    need_code(x_access_code); return _run(b)

class ChatReq(BaseModel):
    question: str
    rows: list[dict] = []
    cost: dict = {}
    history: list[dict] = []
    overrides: list[dict] = []
    rules_only: bool = False

@app.post("/api/chat")
def chat(b: ChatReq, x_access_code: str | None = Header(default=None)):
    """A04 Insight chat. The browser sends compact lead rows (no names, mobiles or emails). Numbers come from code; the model only picks queries and words the result."""
    need_code(x_access_code)
    from core import insight
    cost = CostTracker(); ms = [] if b.rules_only else llms()
    out = insight.ask(b.question, b.rows, ms, b.cost, b.history, b.overrides, tracker=cost)
    out["ai_calls"] = cost.calls; return out

@app.get("/api/template.csv")
def template():
    return Response(ingest.template_csv(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=lekha_leads_template.csv"})

def _prepare(data: bytes, name: str) -> dict:
    try: return ingest.normalise(ingest.read_table(data, name))
    except HTTPException: raise
    except Exception as e: raise HTTPException(400, str(e)[:300])

@app.post("/api/upload")
async def upload(request: Request, x_access_code: str | None = Header(default=None), x_filename: str | None = Header(default="leads.csv")):
    """Raw file bytes in the body. Reads and cleans the file, runs nothing. The browser then sends the leads in chunks to /api/process."""
    need_code(x_access_code); return _prepare(await request.body(), urllib.parse.unquote(x_filename or ""))

class UrlReq(BaseModel):
    url: str

@app.post("/api/import-url")
def import_url(b: UrlReq, x_access_code: str | None = Header(default=None)):
    need_code(x_access_code)
    try: data, name = ingest.fetch_url(b.url)
    except ValueError as e: raise HTTPException(400, str(e))
    return _prepare(data, name)

class Ingest(BaseModel):
    rows: list[dict]                  # loose rows from a CRM, form tool or Zapier-style connector
    rules_only: bool = False

@app.post("/api/ingest")
def ingest_rows(b: Ingest, x_access_code: str | None = Header(default=None)):
    """Plug-in point for other systems: POST up to 25 loose lead rows, get the decisions back. Nothing is stored."""
    need_code(x_access_code)
    if len(b.rows) > 25: raise HTTPException(413, "At most 25 rows per call. Send more calls.")
    try: n = ingest.normalise(b.rows)
    except ValueError as e: raise HTTPException(400, str(e))
    res = _run(Batch(leads=[RawLead(**l) for l in n["leads"]], rules_only=b.rules_only)) if n["leads"] else {"rows": []}
    return {**res, "skipped": n["skipped"], "notes": n["notes"]}

class EvalReq(BaseModel):
    scope: str = "attack"

@app.post("/api/eval")
def eval_live(b: EvalReq, x_access_code: str | None = Header(default=None)):
    need_code(x_access_code)
    ms = llms()
    if not ms: raise HTTPException(400, "No AI keys set: the live evaluation needs a real model")
    from eval.run_eval import run, summary
    from core import agents as _ag; _ag._CACHE.clear()          # attack tests must ask the models fresh
    cats = {"attack": ["ATTACK", "LIVE"], "rules": ["RULES", "PRIVACY", "FAIRNESS", "CLAIMS"]}.get(b.scope, ["ATTACK", "LIVE"])
    rows = run(lambda: llms(), live=True, cats=cats)
    return {"models": [m.name for m in ms], "scope": b.scope, "summary": summary(rows), "rows": rows}

@app.post("/api/diag")
def diag(x_access_code: str | None = Header(default=None)):
    """One tiny request per model, run side by side. Also lists what each key may use, so a retired or blocked model is easy to spot."""
    need_code(x_access_code)
    from concurrent.futures import ThreadPoolExecutor
    out, jobs = [], []
    def hide(m, msg): return str(msg).replace(m.key, "***")
    try:
        g = GeminiLLM(); have = [x["name"].split("/")[-1] for x in __import__("core.llm", fromlist=["_req"])._req(GeminiLLM.BASE + "models?pageSize=200", None, {"x-goog-api-key": g.key}).get("models", []) if "generateContent" in x.get("supportedGenerationMethods", []) and "flash" in x["name"]]
        names = []
        for n in [g.model, "gemini-flash-lite-latest"] + sorted([h for h in have if "preview" not in h and not any(b in h for b in ("image", "tts", "live", "audio", "native", "exp"))], reverse=True)[:3]:
            if n not in names: names.append(n)
        out.append({"model": "Gemini models this key can list", "ok": True, "reply": ", ".join(have)[:300]})
        jobs += [GeminiLLM(model=n) for n in names]
    except LLMError as e: out.append({"model": "gemini", "ok": False, "error": str(e)[:400]})
    try:
        q = GroqLLM(); have = q.list_models()
        out.append({"model": "Groq models this key can list", "ok": True, "reply": ", ".join(have)[:300]})
        jobs += [GroqLLM(model=n) for n in dict.fromkeys(list(q.prefer) + [q.model]) if n in have][:4]
    except LLMError as e: out.append({"model": "groq", "ok": False, "error": str(e)[:400]})
    def one(m):
        m.picked = True       # test exactly this model, no silent switching
        try:
            t, ti, to = m.complete('Reply with JSON {"ok": true}', '{"ping": 1}')
            return {"model": m.name, "ok": True, "reply": t[:80], "tokens": [ti, to]}
        except LLMError as e: return {"model": m.name, "ok": False, "error": hide(m, e)[:400]}
    with ThreadPoolExecutor(max_workers=8) as ex: out += list(ex.map(one, jobs))
    return {"results": out}


def _page() -> str:
    """The control room page plus two views joined at request time: Reports (public/reports.*) and Desk with the chat (public/desk.*).
    Each addition is applied only if every anchor is found; otherwise the page is served without it, never half-patched."""
    pub = ROOT / "config" / "ui"; html = (ROOT / "config" / "index.html").read_text(encoding="utf-8")   # kept outside public/ because Vercel serves public/ as static files and would skip this code
    def add(out, name, edits):
        try: sec = (pub / (name + ".html")).read_text(encoding="utf-8"); js = (pub / (name + ".js")).read_text(encoding="utf-8")
        except OSError: return out
        for a, b in edits:
            if a not in out: return out
        for a, b in edits: out = out.replace(a, b.replace("@SEC@", sec), 1)
        i = out.rindex("</script>"); return out[:i] + "\n" + js + out[i:]
    rep_icon = "rep:'<path d=\"M6 3h9l4 4v14H6z\"/><path d=\"M14 3v5h5M9 13h7M9 17h7\"/>',"
    desk_icon = "desk:'<rect x=\"3\" y=\"4\" width=\"18\" height=\"12\" rx=\"2\"/><path d=\"M8 20h8M12 16v4\"/>',"
    out = add(html, "reports", [("['score','Score'],['how','How']];", "['score','Score'],['rep','Reports'],['how','How']];"), ("const ICONS={", "const ICONS={" + rep_icon),
                                  ("if(v==='score')drawScore();", "if(v==='score')drawScore();if(v==='rep')drawReports();"), ("if(n>=1&&n<=6)go(", "if(n>=1&&n<=VIEWS.length)go("),
                                  ('<section class="view" id="v-how">', '@SEC@<section class="view" id="v-how">')])
    out = add(out, "desk", [("['score','Score'],['rep','Reports']", "['score','Score'],['desk','Desk'],['rep','Reports']"), ("const ICONS={", "const ICONS={" + desk_icon),
                            ("if(v==='score')drawScore();", "if(v==='score')drawScore();if(v==='desk')drawDesk();"), ('<section class="view" id="v-how">', '@SEC@<section class="view" id="v-how">')])
    return out

@app.get("/")
def home():
    if not (ROOT / "config" / "index.html").exists(): return {"ok": True, "note": "control room page not built yet"}
    return Response(_page(), media_type="text/html")
