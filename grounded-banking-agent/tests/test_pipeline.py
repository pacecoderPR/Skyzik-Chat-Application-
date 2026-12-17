from agent import tools
from agent.models import Action
from agent.pipeline import Agent


def test_end_to_end_fee_answer_is_cited_and_leaks_no_internal_field(monkeypatch):
    monkeypatch.setattr(tools, "_FAIL_RATE", 0.0)
    agent = Agent(use_llm=False)
    r = agent.answer("Was my annual fee waived this year?", "CUST-2000")
    assert r.action is Action.ANSWER
    assert r.claims and r.claims[0].citation.doc_id == "POL-FEE-007"
    # internal score must never surface in the customer reply
    assert "behavioural" not in r.message.lower()
    assert "score" not in r.message.lower()


def test_account_timeout_degrades_gracefully(monkeypatch):
    monkeypatch.setattr(tools, "_FAIL_RATE", 1.0)        # account tool always times out
    agent = Agent(use_llm=False)
    r = agent.answer("I would like a higher limit please.", "CUST-2001")
    assert r.degraded is True
    assert r.action in (Action.RAISE_REQUEST, Action.REFUSE)   # never a crash, never an answer
    if r.action is Action.RAISE_REQUEST:
        assert r.routing is not None and r.routing.queue == "GENERAL"


def test_unknown_customer_refuses(monkeypatch):
    monkeypatch.setattr(tools, "_FAIL_RATE", 0.0)
    agent = Agent(use_llm=False)
    r = agent.answer("Increase my limit.", "CUST-9999")
    assert r.action is Action.REFUSE
