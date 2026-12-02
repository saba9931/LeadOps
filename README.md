# LeadOps

Lead handling for a B2B software company, built so that rules run first, a simple points score decides priority, AI agents only write and check, and a person acts on every Hot lead.

A lead comes in. Code removes personal data, applies the company rules (consent, Do Not Disturb, active conversations, approved claims), scores the lead with a points table anyone can add up, and routes it to a rep with a 30-minute clock. Three AI agents help inside those limits: one labels the lead, one writes a short brief for the rep, and one checks the message before it goes out. If any model fails, the rules still run. Nothing is sent to a real person: the outbox is a simulation.

## What is in it

| Part | What it does |
|---|---|
| Rules (L1 to L12) | Consent, Do Not Disturb, 48-hour quiet window after a rep contact, approved price claims, no scoring on city, language or name |
| Score | Points table, Hot at 66 and above, Warm at 51 and above. AUC 0.66 on unseen rows against 0.57 for the old sheet |
| Routing | City, active rep and capacity left, with a 30-minute clock inside 9:30 to 18:30, Monday to Saturday |
| Agents | Triage, Rep brief, Checker. Five-model free-tier fallback, then rules only |
| Insight chat | Ask questions about a run. The model only picks one of ten fixed queries; code computes every number and checks it before it is shown |
| Desk | Agent cards, a "Needs a person" queue (approve, reassign, reject), leads per rep, a Hot cut-off what-if |
| Audit and cost | Every AI step is logged. Above a monthly ceiling, AI switches off and rules keep running |

## Evidence

- 73 of 73 offline cases pass: rules 18, privacy 3, attacks 10, claims 30, fairness 3, failures 9
- 57 unit tests pass (42 for the flow, 15 for the chat)
- On the sample of 390 acted-on leads, the old process reached 0 within 30 minutes, with a median wait of 86 hours
- In simulation, 27 of 27 Hot leads were routed
- Hosting is free. AI cost is about Rs 14.51 per 500 leads

## Known limits

- The score is modest, so a person decides on Hot leads
- Language is not recorded in the lead data, so it is never guessed
- The two cover reps are unconfirmed and their capacity of 25 a day is an assumption
- There is no database: results do not persist between runs
- The chat has been tested with a scripted model offline; run it live against real models before relying on it
- Free-tier models fail on roughly 1 call in 9 on a fresh run; the fallback handles it

## Run it

```bash
pip install -r requirements.txt
python -m pytest -q          # 57 tests
python eval/run_eval.py      # 73 offline cases, writes outputs/eval_results_offline.json
uvicorn api.index:app        # the app, with the desk and chat
```

Environment variables (set them on the server, never in code):

| Variable | Purpose |
|---|---|
| `ACCESS_CODE` | Required on every data route |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | Free-tier model keys |
| `FORCE_RULES_ONLY=1` | Turn all AI off; rules still run |
| `USE_STUB=1` | Use a scripted model for demos and tests |

## Layout

```
core/      rules, score, routing, pipeline, agents, insight chat, model clients
api/       FastAPI app (deployed as a Vercel function)
config/    claims, categories, reps, score table, prompts, chat knowledge, UI
data/      small demo leads and customers
eval/      the 73-case offline evaluation
analysis/  as-is measurement, backtest, score model
tests/     unit tests
docs/      model card, backtest, process maps
```

Personal data (names, mobiles, emails) stays in a vault inside the company and never reaches an AI call.
