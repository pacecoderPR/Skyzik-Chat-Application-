"""Command-line entry point for the agent.

    PYTHONPATH=src python -m agent.cli -c CUST-2000 "my annual fee was charged?"
    PYTHONPATH=src python -m agent.cli -c CUST-2000            # interactive REPL

Flags:
    --no-llm   force the deterministic path (no API calls)
    --json     print the full validated AgentResponse as JSON
    --trace    also print the request's trace (tokens, latency, errors)
"""
from __future__ import annotations

import argparse
import json

from . import config
from .models import AgentResponse
from .pipeline import Agent


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except Exception:
        pass  # keys can still come from the real environment


def _last_trace() -> dict | None:
    p = config.TRACE_DIR / "traces.jsonl"
    if not p.exists():
        return None
    lines = p.read_text(encoding="utf-8").splitlines()
    return json.loads(lines[-1]) if lines else None


def _print(resp: AgentResponse, show_trace: bool) -> None:
    print(f"\nAction : {resp.action.value}"
          + (f"  (reason {resp.reason_code})" if resp.reason_code else ""))
    if resp.degraded:
        print("Status : degraded — an upstream call failed")
    print(f"Reply  : {resp.message}")
    if resp.claims:
        print("Cites  :")
        for c in resp.claims:
            sec = f" {c.citation.section}" if c.citation.section else ""
            print(f'   - {c.citation.doc_id}{sec}: "{c.text}"')
    if resp.routing:
        print(f"Routed : {resp.routing.queue} / {resp.routing.request_id} "
              f"/ SLA {resp.routing.sla_hours}h")
    meta = f"trace {resp.trace_id}"
    if resp.model_used:
        meta += f" | model {resp.model_used}"
    print(meta)
    if show_trace:
        t = _last_trace()
        if t:
            keep = ("intent", "intent_method", "draft_source", "prompt_tokens",
                    "completion_tokens", "latency_s", "errors")
            print("Trace  :", json.dumps({k: t.get(k) for k in keep}, indent=2))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Grounded banking service agent")
    ap.add_argument("question", nargs="?",
                    help="the customer's question; omit for interactive mode")
    ap.add_argument("-c", "--customer",
                    help="customer id, e.g. CUST-2000 (needed for account-specific questions)")
    ap.add_argument("--no-llm", action="store_true",
                    help="force the deterministic path (no API calls)")
    ap.add_argument("--json", action="store_true", help="print the full response as JSON")
    ap.add_argument("--trace", action="store_true", help="also print the request trace")
    args = ap.parse_args(argv)

    _load_dotenv()
    agent = Agent(use_llm=not args.no_llm)

    def handle(q: str) -> None:
        resp = agent.answer(q, args.customer)
        if args.json:
            print(resp.model_dump_json(indent=2))
        else:
            _print(resp, args.trace)

    if args.question:
        handle(args.question)
        return

    print("Interactive mode — type a question, or 'quit' to exit.")
    if args.customer:
        print(f"(customer: {args.customer})")
    while True:
        try:
            q = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if q.lower() in {"quit", "exit", "q"}:
            break
        if q:
            handle(q)


if __name__ == "__main__":
    main()
