import sys, json; sys.path.insert(0, '.')
from datetime import datetime
from core.llm import StubLLM, LLM, LLMError
from core import agents as A
from core.agents import Agents
from core.schema import AiPayload
from tests.test_pipeline import pipe, lead, MON

class Flaky(LLM):
    def __init__(self, name, fail_first=0, err="HTTP 429: rate limit"):
        self.name, self.fail_first, self.err, self.calls = name, fail_first, err, 0
        self.inner = StubLLM()
    def complete(self, s, u):
        self.calls += 1
        if self.calls <= self.fail_first: raise LLMError(self.err)
        return self.inner.complete(s, u)

def setup_function(_): A._BREAK.clear(); A._CACHE.clear()

def test_a_rate_limited_model_rests_and_the_next_one_answers():
    bad, good = Flaky("bad", fail_first=99), Flaky("good")
    from core.pipeline import Pipeline
    pl = Pipeline(Agents([bad, good]))
    d1 = pl.process(lead(lead_id="A"), MON); first = bad.calls
    d2 = pl.process(lead(lead_id="B", company="Rao Traders"), MON)
    assert d1.outbox.status == "sent_in_simulation" and d2.outbox.status == "sent_in_simulation"
    assert first >= 1 and bad.calls == first, "the failing model should not be called again while it is resting"

def test_if_every_model_is_resting_a_short_wait_then_one_more_try(monkeypatch):
    monkeypatch.setattr(A.time, "sleep", lambda s: A._BREAK.clear())           # pretend the wait passed
    only = Flaky("only", fail_first=1, err="HTTP 429: Please try again in 1.5s")
    out = Agents([only])._call("checker", {"x": 1}, "L1", lambda d: d)
    assert out == {"verdict": "pass", "failed_checks": []} and only.calls == 2

def test_if_the_wait_is_long_it_gives_up_instead_of_hammering(monkeypatch):
    slept = []; monkeypatch.setattr(A.time, "sleep", lambda s: slept.append(s))
    only = Flaky("only", fail_first=99, err="HTTP 429: Please try again in 25s")
    out = Agents([only])._call("checker", {"x": 1}, "L1", lambda d: d)
    again = Agents([only])._call("checker", {"x": 1}, "L2", lambda d: d)
    assert out is None and again is None and only.calls == 1 and not slept

def test_parallel_calls_are_spread_over_the_models():
    ms = [Flaky(f"m{i}") for i in range(5)]
    ag = Agents(ms)
    for i in range(10): ag._call("checker", {"x": i}, f"L{i}", lambda d: d)
    assert [m.calls for m in ms] == [2, 2, 2, 2, 2]

def test_rest_time_follows_what_the_provider_asks():
    assert A.rest_for("Please try again in 7.4s") == 8.4 and A.rest_for("try again in 850ms") == 2.0
    assert A.rest_for('"retryDelay": "12s"') == 13.0 and A.rest_for("HTTP 429") == A.COOLDOWN and A.rest_for("try again in 9m1s") == A.MAX_REST

def test_a_non_transient_error_does_not_trigger_a_pause(monkeypatch):
    slept = []; monkeypatch.setattr(A.time, "sleep", lambda s: slept.append(s))
    out = Agents([Flaky("x", fail_first=99, err="HTTP 400: bad request")])._call("checker", {"x": 1}, "L1", lambda d: d)
    assert out is None and not slept

def test_when_model_and_code_read_the_request_differently_a_person_looks():
    pl = pipe(StubLLM({"triage": {"intent": "pricing_question", "urgency": "this_week", "plan_interest": "not_stated", "confidence": 0.95, "needs_human": False, "reason_code": "x"}}))
    d = pl.process(lead(form_message="I want a demo please"), MON)
    assert d.triage.needs_human and d.triage.reason_code == "ai_rule_disagree"

def test_when_model_and_code_agree_no_person_is_needed():
    d = pipe().process(lead(form_message="I want a demo please"), MON)
    assert not d.triage.needs_human

def test_the_same_question_twice_is_answered_once_and_marked_as_reused():
    m = Flaky("m"); ag = Agents([m]); ag.reuse = True
    a = ag._call("checker", {"x": 1}, "L1", lambda d: d); b = ag._call("checker", {"x": 1}, "L1", lambda d: d)
    assert a == b and m.calls == 1
    assert [r.model for r in ag.audit] == ["m", "cache of m"] and ag.audit[1].cost_inr == 0 and ag.audit[1].result.get("cached")

def test_a_different_question_is_not_taken_from_the_cache():
    m = Flaky("m"); ag = Agents([m]); ag.reuse = True
    ag._call("checker", {"x": 1}, "L1", lambda d: d); ag._call("checker", {"x": 2}, "L2", lambda d: d)
    assert m.calls == 2
