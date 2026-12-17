"""The conductor: one question in, one validated AgentResponse out.

Flow: classify -> retrieve -> (fetch account if needed, with retry/degrade)
   -> engine decides -> raise request if routing -> draft (LLM, else template)
   -> enforce citations -> assemble AgentResponse -> write trace.

Design notes:
  * The drafter never receives the raw account — only the engine's safe facts and
    the policy text — so an internal score cannot reach the model.
  * A tool timeout is a designed customer experience, not an exception.
  * OTHER (open questions) is routed to a human rather than answered, since we do
    not free-form answer outside the grounded, engine-decided intents.
"""
from __future__ import annotations

import json
import time

from . import citations, config, corpus, prompts, tools, tracing
from . import intent as intent_mod
from . import policy_engine as pe
from . import retrieval
from .llm import LLMClient
from .models import Action, AgentResponse, Claim, Routing
from .policy_engine import Intent

_ACCOUNT_ATTEMPTS = 2   # 1 try + 1 retry on UpstreamTimeout


class Agent:
    def __init__(self, use_llm: bool = True):
        docs = corpus.load_corpus()
        self.docs_by_id = corpus.corpus_by_id(docs)
        self.chunks = corpus.chunk_docs(docs)
        self.retriever = retrieval.HybridRetriever(self.chunks)
        self.client = LLMClient() if (use_llm and config.LLM_PROVIDER != "mock") else None

    # -- public entry point -------------------------------------------------
    def answer(self, question: str, customer_id: str | None = None) -> AgentResponse:
        t0 = time.perf_counter()
        trace = tracing.Trace(question=question, customer_id=customer_id)

        ir = intent_mod.classify(question, self.client)
        trace.intent, trace.intent_method = ir.intent.value, ir.method

        hits = self.retriever.retrieve(question)
        trace.retrieved = [h.chunk.chunk_id for h in hits]

        account = None
        if ir.intent in pe.ACCOUNT_DEPENDENT:
            status, account = self._get_account(customer_id, trace)
            if status != "ok":
                return self._degraded_response(status, customer_id, trace, t0)

        decision = pe.decide(ir.intent, account)
        trace.action = decision.action.value

        routing = None
        if decision.action is Action.RAISE_REQUEST and decision.route_category:
            routing = self._raise(customer_id, decision.route_category,
                                  f"{decision.intent.value}: {question[:80]}", trace)

        # grounding text for the drafter, and the set of citable doc ids
        if decision.grounding_doc_ids:
            grounding = [(d, self.docs_by_id[d].text)
                         for d in decision.grounding_doc_ids if d in self.docs_by_id]
        else:
            grounding = [(h.chunk.doc_id, h.chunk.text) for h in hits[:3]]
        allowed = {d for d, _ in grounding} | {h.chunk.doc_id for h in hits}
        trace.grounding = sorted(allowed)

        message, claims, source = self._draft(question, decision, grounding, allowed, trace)
        trace.draft_source = source

        # OTHER is not free-form answered -> route to a human
        action = Action.REFUSE if decision.intent is Intent.OTHER else decision.action

        resp = AgentResponse(
            action=action, message=message, claims=claims,
            reason_code=decision.reason_code, routing=routing,
            degraded=trace.degraded, trace_id=trace.trace_id,
            prompt_version=config.PROMPT_VERSION, model_used=trace.model_used,
        )
        trace.latency_s = time.perf_counter() - t0
        trace.write()
        return resp

    # -- account fetch with retry + graceful degradation --------------------
    def _get_account(self, customer_id: str | None, trace: tracing.Trace):
        if not customer_id:
            trace.errors.append("no customer_id for an account-dependent intent")
            return "not_found", None
        for attempt in range(1, _ACCOUNT_ATTEMPTS + 1):
            try:
                return "ok", tools.get_account_state(customer_id)
            except tools.UpstreamTimeout:
                trace.errors.append(f"account timeout (attempt {attempt})")
            except tools.CustomerNotFound:
                trace.errors.append("customer not found")
                return "not_found", None
        trace.degraded = True
        return "timeout", None

    def _degraded_response(self, status, customer_id, trace, t0) -> AgentResponse:
        routing = None
        if status == "not_found":
            msg = ("I couldn't find an account with those details, so I can't action this. "
                   "Please double-check the details or contact support.")
            action = Action.REFUSE
        else:  # timeout: log, route to a human, tell the customer plainly
            msg = ("I'm sorry — I can't reach your account details right now, so I can't action "
                   "this immediately. I've logged a reference and a colleague will follow up.")
            if customer_id:
                try:
                    sr = tools.raise_service_request(customer_id, "GENERAL",
                                                     "Account unreachable; manual follow-up")
                    routing = Routing(request_id=sr["request_id"], queue=sr["queue"],
                                      sla_hours=sr["sla_hours"])
                except Exception as exc:
                    trace.errors.append(f"degraded routing failed: {exc}")
            action = Action.RAISE_REQUEST if routing else Action.REFUSE

        resp = AgentResponse(action=action, message=msg, claims=[], routing=routing,
                             degraded=trace.degraded, trace_id=trace.trace_id,
                             prompt_version=config.PROMPT_VERSION)
        trace.action = action.value
        trace.latency_s = time.perf_counter() - t0
        trace.write()
        return resp

    def _raise(self, customer_id, category, summary, trace) -> Routing | None:
        if not customer_id:
            trace.errors.append("no customer_id to raise a service request")
            return None
        try:
            sr = tools.raise_service_request(customer_id, category, summary)
            return Routing(request_id=sr["request_id"], queue=sr["queue"], sla_hours=sr["sla_hours"])
        except tools.InvalidCategory as exc:
            trace.errors.append(f"invalid category: {exc}")
            return None

    # -- drafting: LLM, then template fallback ------------------------------
    def _draft(self, question, decision, grounding, allowed, trace):
        if self.client is not None:
            try:
                msgs = prompts.build_draft_messages(question, decision, grounding)
                res = self.client.complete(msgs, json_mode=True)
                trace.model_used = f"{res.provider}:{res.model}"
                trace.prompt_tokens += res.prompt_tokens
                trace.completion_tokens += res.completion_tokens
                data = json.loads(res.text)
                claims = [Claim.model_validate(c) for c in data.get("claims", [])]
                check = citations.enforce(claims, allowed)
                if not check.ok:
                    raise ValueError(f"{len(check.dropped)} claim(s) cited outside the allowed set")
                return data["message"], check.kept, "llm"
            except Exception as exc:
                trace.errors.append(f"llm draft -> template fallback: {exc}")
        message, claims = prompts.template_draft(decision)
        return message, citations.enforce(claims, allowed).kept, "template"
