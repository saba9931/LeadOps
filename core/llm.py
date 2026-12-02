"""Model clients. Free-tier models only (L12 / scope). Keys come from server environment variables, never from code or the browser.
GeminiLLM and GroqLLM are written from the providers' public REST docs and have NOT been run from this workspace (no outbound access): test them on Vercel."""
from __future__ import annotations
import json, os, threading, urllib.request, urllib.error

class LLMError(Exception): ...

class LLM:
    name = "base"
    def complete(self, system: str, user: str) -> tuple[str, int, int]: raise NotImplementedError

UA = {"User-Agent": "Mozilla/5.0 (compatible; LeadOps/1.0)", "Accept": "application/json"}

def _req(url, body, headers):
    data = json.dumps(body).encode() if body is not None else None
    h = {**UA, **headers}
    if data is not None: h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data, h)
    try:
        with urllib.request.urlopen(req, timeout=15) as r: return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try: detail = e.read().decode("utf-8", "replace")
        except Exception: detail = ""
        raise LLMError(f"HTTP {e.code}: {detail}"[:600])
    except Exception as e: raise LLMError(type(e).__name__ + ": " + str(e)[:200])

def _post(url, body, headers): return _req(url, body, headers)

class GeminiLLM(LLM):
    BASE = "https://generativelanguage.googleapis.com/v1beta/"
    def __init__(self, key=None, model=None):
        self.key = key or os.environ.get("GEMINI_API_KEY"); self.model = model or os.environ.get("GEMINI_MODEL", "gemini-flash-latest"); self.name = f"gemini:{self.model}"; self.picked = False
        if not self.key: raise LLMError("GEMINI_API_KEY not set")
    def pick_model(self):
        """Google retires model names. Ask the API which Flash models this key can use and take the newest stable one."""
        d = _req(self.BASE + "models?pageSize=200", None, {"x-goog-api-key": self.key})
        ok = [m["name"].split("/")[-1] for m in d.get("models", []) if "generateContent" in m.get("supportedGenerationMethods", []) and "flash" in m["name"]]
        bad = ("lite", "image", "tts", "live", "audio", "native", "exp", "thinking")
        clean = [n for n in ok if not any(b in n for b in bad)]
        stable = [n for n in clean if "preview" not in n] or clean or ok
        if not stable: raise LLMError("No Flash model with generateContent is available for this key")
        self.model = sorted(stable)[-1]; self.name = f"gemini:{self.model}"; self.picked = True
    def _call(self, system, user):
        return _req(self.BASE + f"models/{self.model}:generateContent",
                    {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": user}]}],
                     "generationConfig": {"responseMimeType": "application/json", "temperature": 0}}, {"x-goog-api-key": self.key})
    def complete(self, system, user):
        try: d = self._call(system, user)
        except LLMError as e:
            if "HTTP 404" in str(e) and not self.picked: self.pick_model(); d = self._call(system, user)
            else: raise
        try: u = d.get("usageMetadata", {}); return d["candidates"][0]["content"]["parts"][0]["text"], u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0)
        except Exception as e: raise LLMError(f"bad response: {e}")

class GroqLLM(LLM):
    BASE = "https://api.groq.com/openai/v1/"
    # Groq changes which models an account may use. If the chosen one is refused (404), ask Groq what this key can use and take the first match.
    PREFER = ("llama-3.3-70b-versatile", "openai/gpt-oss-120b", "qwen/qwen3.8-27b", "llama-3.1-8b-instant", "openai/gpt-oss-20b")
    def __init__(self, key=None, model=None, prefer=None):
        self.key = key or os.environ.get("GROQ_API_KEY"); self.model = model or os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"); self.name = f"groq:{self.model}"
        self.prefer = prefer or self.PREFER; self.picked = False; self.json_mode = True
        if not self.key: raise LLMError("GROQ_API_KEY not set")
    def list_models(self):
        d = _req(self.BASE + "models", None, {"Authorization": f"Bearer {self.key}"})
        bad = ("whisper", "orpheus", "guard", "tts", "playai", "distil")
        return [m["id"] for m in d.get("data", []) if not any(b in m["id"] for b in bad)]
    def pick_model(self):
        have = self.list_models()
        for m in self.prefer:
            if m in have and m != self.model: self.model = m; self.name = f"groq:{m}"; self.picked = True; return
        raise LLMError("No usable Groq chat model for this key. Available: " + ", ".join(have)[:300])
    def _call(self, system, user):
        body = {"model": self.model, "temperature": 0, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if self.json_mode: body["response_format"] = {"type": "json_object"}
        return _post(self.BASE + "chat/completions", body, {"Authorization": f"Bearer {self.key}"})
    def complete(self, system, user):
        try: d = self._call(system, user)
        except LLMError as e:
            if "HTTP 404" in str(e) and not self.picked: self.pick_model(); d = self._call(system, user)
            elif "HTTP 400" in str(e) and "response_format" in str(e) and self.json_mode: self.json_mode = False; d = self._call(system, user)
            else: raise
        try: u = d.get("usage", {}); return d["choices"][0]["message"]["content"], u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
        except Exception as e: raise LLMError(f"bad response: {e}")

class StubLLM(LLM):
    """Deterministic stand-in for tests. `script` can force any reply to test the safeguards."""
    name = "stub"
    def __init__(self, script=None): self.script = script or {}
    def complete(self, system, user):
        d = json.loads(user); kind = "triage" if "behaviour" in d and "triage" not in d else "brief" if "triage" in d and "brief" not in d else "checker"
        if kind in self.script: out = self.script[kind]
        elif kind == "triage":
            mi = d["behaviour"].get("message_intent", "unclear")
            out = {"intent": mi, "urgency": "act_now" if d["behaviour"].get("asked_for") == "Demo requested" else "this_week", "plan_interest": d.get("plan_interest", "not_stated"),
                   "confidence": 0.8 if mi != "unclear" else 0.3, "needs_human": mi == "unclear", "reason_code": "stub"}
        elif kind == "brief":
            out = {"summary": "Lead looks like a fit for the plan they asked about.", "reasons": ["Asked for a demo or price"], "next_step": "Call within 30 minutes.", "claim_ids": ["AC-1", "AC-5"]}
        else: out = {"verdict": "pass", "failed_checks": []}
        s = out if isinstance(out, str) else json.dumps(out); return s, 300, 120

class CostTracker:
    """L12: keep AI cost within Rs 4 lakh a month. Free-tier calls cost Rs 0 in cash; we still count a paid-equivalent rate so the headroom is visible.
    ASSUMPTION: paid-equivalent Rs 0.02 per 1,000 tokens in and Rs 0.08 per 1,000 out (a typical small-model price, to be checked)."""
    def __init__(self, ceiling_inr=400000.0, warn_at=0.8, in_rate=0.02, out_rate=0.08):
        self.ceiling, self.warn_at, self.in_rate, self.out_rate = ceiling_inr, warn_at, in_rate, out_rate; self.spent = 0.0; self.calls = 0; self._lock = threading.Lock()
    def cost(self, t_in, t_out): return t_in / 1000 * self.in_rate + t_out / 1000 * self.out_rate
    def add(self, t_in, t_out):
        c = self.cost(t_in, t_out)
        with self._lock: self.spent += c; self.calls += 1
        return c
    @property
    def stopped(self): return self.spent >= self.ceiling
    @property
    def warning(self): return self.spent >= self.warn_at * self.ceiling
