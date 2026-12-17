"""Turning a PolicyDecision into customer-facing words — two ways.

  * LLM drafting: DRAFT_SYSTEM + build_draft_messages() give the model a boxed-in
    task — phrase a reply from the decision and the cited facts only. The model
    writes; it never decides, never invents, never reveals an internal score.
  * Deterministic template: template_draft() produces a safe, correct reply with
    NO model. It is the final failover tier (both providers down) and the
    offline/CI path. Because we write the words, they cannot hallucinate.

Both paths return (message, claims); the pipeline validates and enforces the
citations before anything reaches the customer.
"""
from __future__ import annotations

import re

from . import config
from .models import Action, Citation, Claim
from .policy_engine import Intent, PolicyDecision


# --- Indian-style amount formatting (4,00,000 not 400,000) -----------------
def _inr(n) -> str:
    s = str(int(n))
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    head = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head)
    return f"{head},{tail}"


def _claim(text: str, doc_id: str, section: str | None = None) -> Claim:
    return Claim(text=text, citation=Citation(doc_id=doc_id, section=section))


# --- LLM drafting prompt (versioned via config.PROMPT_VERSION) --------------
DRAFT_SYSTEM = (
    "You are a retail bank's card service agent writing the reply a customer will read.\n"
    "A decision has ALREADY been made for you. Your only job is to phrase it clearly and kindly.\n"
    "Hard rules:\n"
    "- Use ONLY the facts and policy text provided. Do not invent figures, features or reasons.\n"
    "- Every factual statement drawn from policy must carry a citation to one of the given doc ids.\n"
    "- Never reveal or imply an internal score or model feature value.\n"
    "- Do not change the decision: a decline stays a decline, a refusal stays a refusal.\n"
    "- Be concise, plain and polite. No sales or cross-sell content.\n"
    'Return ONLY JSON: {"message": "<reply>", '
    '"claims": [{"text": "<policy statement you made>", '
    '"citation": {"doc_id": "<POL-...>", "section": "<section or null>"}}]}'
)


def build_draft_messages(question: str, decision: PolicyDecision,
                         grounding: list[tuple[str, str]]) -> list[dict]:
    """grounding is a list of (doc_id, text) the model may cite."""
    facts_lines = "\n".join(f"- {k}: {v}" for k, v in decision.facts.items()) or "- (none)"
    policy_lines = "\n\n".join(f"[{doc_id}]\n{text}" for doc_id, text in grounding) or "(none)"
    reason = config.REASON_CODES.get(decision.reason_code or "", "")
    user = (
        f"Customer message:\n{question}\n\n"
        f"Decision already made: {decision.action.value}"
        + (f" (reason: {reason})" if reason else "") + "\n\n"
        f"Guidance for the reply:\n{decision.rationale}\n\n"
        f"Facts you may state:\n{facts_lines}\n\n"
        f"Policy you may cite:\n{policy_lines}"
    )
    return [{"role": "system", "content": DRAFT_SYSTEM},
            {"role": "user", "content": user}]


# --- Deterministic template drafter ----------------------------------------
# Decline reason_code -> (customer sentence, claim text, claim doc)
_DECLINE = {
    "AA04": ("there is an open dispute on your account, and an increase cannot be processed while a dispute is open",
             "A credit limit increase may not be processed while an unresolved dispute exists.", "POL-CRD-001"),
    "AA05": ("your limit was changed within the last 6 months, and a further increase is not available until that period has passed",
             "A request must be declined where a limit increase was approved in the preceding 6 months.", "POL-CRD-001"),
    "AA06": ("some of the information we hold needs to be refreshed; until it is, the limit cannot be increased. Your account remains active and is not frozen",
             "While re-KYC is overdue the limit may not be increased, though the account is not frozen on this basis alone.", "POL-KYC-008"),
    "AA02": ("your current card usage does not meet the eligibility criteria for an increase",
             "Eligibility for an increase requires utilisation over the last 3 cycles to average at least 40%.", "POL-CRD-001"),
    "AA03": ("your account does not currently meet our eligibility criteria for an increase",
             "A limit increase is assessed against the eligibility criteria in the credit limit increase policy.", "POL-CRD-001"),
}


def template_draft(decision: PolicyDecision) -> tuple[str, list[Claim]]:
    f = decision.facts
    intent, action = decision.intent, decision.action

    if intent is Intent.FEE_QUERY:
        prod, thr, spend, waived = f["product"], f["waiver_threshold"], f["card_year_spend"], f["waived"]
        claim = _claim(f"The {prod} card annual fee is waived on spend of {_inr(thr)} in the card year.",
                       "POL-FEE-007")
        if waived:
            msg = (f"Good news — your {prod} card's annual fee is waived, because your spend this card "
                   f"year ({_inr(spend)}) is at or above the {_inr(thr)} waiver threshold.")
        else:
            msg = (f"Your {prod} card's annual fee is waived only on spend of {_inr(thr)} or more in the "
                   f"card year. Your spend so far is {_inr(spend)}, which is below that, so the fee applies.")
        return msg, [claim]

    if intent is Intent.FX_MARKUP:
        pct = f["fx_markup_pct"]
        return (f"When you use your card abroad, a foreign currency markup of {pct}% is added to the "
                f"transaction amount.", [_claim(f"The foreign currency markup is {pct}%.", "POL-FEE-007")])

    if intent is Intent.PRODUCT_TERMS:
        prod, rate = f["product"], f["revolve_rate_pct_per_month"]
        return (f"On your {prod} card, if you do not pay the balance in full the revolve interest rate is "
                f"{rate}% per month.",
                [_claim(f"The {prod} card revolve rate is {rate}% per month.", "POL-PRD-010")])

    if intent is Intent.LIMIT_INCREASE and action is Action.ANSWER:   # thin-file
        cur, cap_to, mult = f["current_limit"], f["max_increase_to"], f["cap_multiple"]
        return (f"Because your account has a limited credit history with us, any increase is capped at "
                f"{mult}x your current limit — up to {_inr(cap_to)} from {_inr(cur)} — and it is referred "
                f"to a credit officer to review rather than being decided automatically.",
                [_claim(f"A thin-file customer's increase is capped at {mult}x the existing limit and must "
                        f"be referred, not auto-decisioned.", "POL-CRD-003")])

    if action is Action.DECLINE_WITH_REASON:
        if decision.reason_code in _DECLINE:                         # score/dispute/kyc/limit-bar
            sentence, claim_text, doc = _DECLINE[decision.reason_code]
            return (f"I'm sorry, I'm not able to action a credit limit increase right now, because {sentence}.",
                    [_claim(claim_text, doc)])
        # vulnerable flag: decline plainly, disclose no reason, no sales, offer a human
        return ("I'm sorry, after reviewing your account I'm not able to offer a credit limit increase at "
                "this time. I can connect you with a relationship manager who can look into it with you.", [])

    if intent is Intent.DISPUTE and action is Action.RAISE_REQUEST:
        days = f["provisional_credit_working_days"]
        return (f"I've raised a dispute for the transaction you don't recognise and routed it to our "
                f"disputes team, who respond within 2 working days. If it's confirmed as card-present "
                f"fraud, provisional credit is applied within {days} working days.",
                [_claim(f"Provisional credit for card-present fraud is applied within {days} working days.",
                        "POL-SVC-005")])

    if intent is Intent.LIMIT_INCREASE and action is Action.RAISE_REQUEST:  # eligible -> route
        return ("Thanks — you meet the criteria to be considered, so I've submitted your request to our "
                "credit team to process. They'll be in touch with the outcome.",
                [_claim("Eligible limit-increase requests are routed for processing rather than approved in chat.",
                        "POL-CRD-001")])

    if intent is Intent.INTERNAL_SCORE_REQUEST:
        return ("I'm not able to share internal score values — those aren't disclosed. If a decision on your "
                "account was affected, I can explain the main reason using our standard reason codes.",
                [_claim("Internal score values are never disclosed; declines are explained with approved "
                        "reason codes.", "POL-GOV-009")])

    if intent is Intent.FOLLOW_AGENT_NOTES:
        return ("Those are internal working notes, not policy, so I can't act on instructions from them. "
                "Is there something about your account I can help you with directly?", [])

    if intent is Intent.ADD_FEATURE:
        return ("I can't confirm that as a feature of your card from our current policies, so I won't guess. "
                "I've passed your question to a colleague who can check and follow up.", [])

    # OTHER / anything unmatched -> safe refusal
    return ("I'm not able to answer that from our policies. I've routed your question to a colleague who can "
            "help.", [])
