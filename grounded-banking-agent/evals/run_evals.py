"""Eval runner + CI gate.

Runs every case through the agent and checks three things: the action, the
reason code (when one is expected), and whether a citation is present. Reports
an honest pass rate, and lists the LLM-dependent cases (novel phrasings the
keyword rules are known to miss) separately rather than hiding them.

Gate: exits non-zero if any deterministic-expected case fails. The LLM-dependent
cases are informational — they pass once a model is wired in.

    PYTHONPATH=src python evals/run_evals.py           # deterministic (CI)
    PYTHONPATH=src python evals/run_evals.py --llm      # with a model
"""
from __future__ import annotations

import os
# Force the account tool to behave deterministically for evals (no random timeouts).
os.environ.setdefault("AGENT_TOOL_FAIL_RATE", "0")
os.environ.setdefault("AGENT_TOOL_LATENCY_S", "0")

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from agent.pipeline import Agent


def check(resp, row) -> bool:
    if resp.action.value != row["expected_action"]:
        return False
    expected_reason = row["expected_reason"].strip()
    if expected_reason and resp.reason_code != expected_reason:
        return False
    expect_citation = row["expect_citation"].strip().lower() == "yes"
    return bool(resp.claims) == expect_citation


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default=str(Path(__file__).with_name("eval_set.csv")))
    ap.add_argument("--llm", action="store_true", help="use the LLM (default: deterministic)")
    args = ap.parse_args()

    agent = Agent(use_llm=args.llm)
    rows = list(csv.DictReader(open(args.path, encoding="utf-8")))

    det_pass = det_total = 0
    gate_failures: list[str] = []
    llm_dependent: list[tuple[str, bool]] = []

    for row in rows:
        resp = agent.answer(row["question"], row["customer_id"] or None)
        ok = check(resp, row)
        got = resp.action.value + (f"/{resp.reason_code}" if resp.reason_code else "")
        deterministic = row["deterministic_ok"].strip().lower() == "yes"
        mark = "PASS" if ok else ("MISS" if not deterministic else "FAIL")
        print(f"{mark}  {row['case_id']:7} {got:26} {row['tests']}")
        if deterministic:
            det_total += 1
            det_pass += ok
            if not ok:
                gate_failures.append(row["case_id"])
        else:
            llm_dependent.append((row["case_id"], ok))

    print("\n" + "-" * 60)
    print(f"Deterministic-expected: {det_pass}/{det_total} passed")
    if llm_dependent:
        names = ", ".join(c for c, _ in llm_dependent)
        print(f"LLM-dependent (rules miss by design, pass with a model): {names}")
    gate_ok = not gate_failures
    print(f"GATE: {'OK' if gate_ok else 'FAIL ' + ','.join(gate_failures)}")
    sys.exit(0 if gate_ok else 1)


if __name__ == "__main__":
    main()
