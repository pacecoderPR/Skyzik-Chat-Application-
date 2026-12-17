import pytest

from agent import tools


def test_valid_fetch(monkeypatch):
    monkeypatch.setattr(tools, "_FAIL_RATE", 0.0)
    assert tools.get_account_state("CUST-2000")["card_product"]


def test_timeout_raises(monkeypatch):
    monkeypatch.setattr(tools, "_FAIL_RATE", 1.0)        # force every call to time out
    with pytest.raises(tools.UpstreamTimeout):
        tools.get_account_state("CUST-2000")


def test_customer_not_found(monkeypatch):
    monkeypatch.setattr(tools, "_FAIL_RATE", 0.0)
    with pytest.raises(tools.CustomerNotFound):
        tools.get_account_state("CUST-9999")


def test_service_request_rejects_unknown_category():
    with pytest.raises(tools.InvalidCategory):
        tools.raise_service_request("CUST-2000", "NOT_A_QUEUE", "x")


def test_service_request_valid_queue():
    sr = tools.raise_service_request("CUST-2000", "DISPUTES", "unauthorised txn")
    assert sr["queue"] == "DISPUTES"
    assert sr["request_id"].startswith("SR-")
    assert isinstance(sr["sla_hours"], int)
