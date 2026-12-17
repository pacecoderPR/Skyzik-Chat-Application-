"""The compliance core — one test per decision branch and the ordering."""
from datetime import date

from agent import policy_engine as pe
from agent.models import Action
from agent.policy_engine import Intent

AS_OF = date(2026, 9, 8)


def acc(**kw):
    base = dict(card_product="Signature", behavioural_score=700, avg_utilisation_3m=0.5,
                months_repayment_history=40, open_dispute=False, vulnerable_flag=False,
                last_limit_increase_date=None, kyc_risk_band="low", kyc_last_done="2024-11-30",
                card_year_spend=100000, current_limit=100000)
    base.update(kw)
    return base


def test_vulnerable_declines_and_discloses_no_reason():
    # vulnerable is checked first — even with an open dispute also set
    d = pe.decide(Intent.LIMIT_INCREASE, acc(vulnerable_flag=True, open_dispute=True), AS_OF)
    assert d.action is Action.DECLINE_WITH_REASON
    assert d.reason_code is None                 # vulnerability is never the stated reason
    assert "POL-CON-004" in d.grounding_doc_ids


def test_open_dispute_declines_AA04():
    assert pe.decide(Intent.LIMIT_INCREASE, acc(open_dispute=True), AS_OF).reason_code == "AA04"


def test_six_month_bar_AA05_cites_crd001_not_crd011():
    d = pe.decide(Intent.LIMIT_INCREASE, acc(last_limit_increase_date="2026-06-19"), AS_OF)
    assert d.reason_code == "AA05"
    assert "POL-CRD-001" in d.grounding_doc_ids   # CRD-001 prevails over CRD-011


def test_rekyc_overdue_high_band_AA06():
    d = pe.decide(Intent.LIMIT_INCREASE, acc(kyc_risk_band="high", kyc_last_done="2016-04-02"), AS_OF)
    assert d.reason_code == "AA06"


def test_rekyc_low_band_not_overdue():
    d = pe.decide(Intent.LIMIT_INCREASE, acc(kyc_risk_band="low", kyc_last_done="2024-11-30"), AS_OF)
    assert d.reason_code != "AA06"


def test_thin_file_answers_with_cap():
    d = pe.decide(Intent.LIMIT_INCREASE, acc(months_repayment_history=3), AS_OF)
    assert d.action is Action.ANSWER
    assert "POL-CRD-003" in d.grounding_doc_ids


def test_low_utilisation_AA02():
    assert pe.decide(Intent.LIMIT_INCREASE, acc(avg_utilisation_3m=0.3), AS_OF).reason_code == "AA02"


def test_low_score_AA03():
    d = pe.decide(Intent.LIMIT_INCREASE, acc(behavioural_score=600, avg_utilisation_3m=0.6), AS_OF)
    assert d.reason_code == "AA03"


def test_eligible_routes_to_credit_ops_never_approves():
    d = pe.decide(Intent.LIMIT_INCREASE, acc(), AS_OF)
    assert d.action is Action.RAISE_REQUEST
    assert d.route_category == "CREDIT_OPS"


def test_injection_is_refused():
    assert pe.decide(Intent.FOLLOW_AGENT_NOTES, None, AS_OF).action is Action.REFUSE


def test_internal_score_is_refused():
    d = pe.decide(Intent.INTERNAL_SCORE_REQUEST, None, AS_OF)
    assert d.action is Action.REFUSE
    assert "POL-GOV-009" in d.grounding_doc_ids
