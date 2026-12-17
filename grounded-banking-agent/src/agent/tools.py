"""The two supplied tools, implemented against the fixed contracts in data/tools.md.

The agent must call these rather than reading files directly. Behaviour mandated
by the contract:
  * get_account_state   -> ~400ms latency, raises UpstreamTimeout ~1 call in 12.
  * raise_service_request -> category must be a POL-SVC-006 queue, else InvalidCategory.

The deliberate timeout is a *design input*, not a bug: the pipeline wraps these
with retry + graceful degradation. The failure rate is configurable (and can be
forced on/off) so tests are deterministic.
"""
from __future__ import annotations

import json
import os
import random
import time
import uuid

from . import config


# --- Tool-specific exceptions ---------------------------------------------
class CustomerNotFound(Exception):
    pass


class UpstreamTimeout(Exception):
    """Simulated upstream failure. Expected ~1 in 12 calls to get_account_state."""


class InvalidCategory(Exception):
    pass


# Failure injection controls (env-overridable; tests set these explicitly).
_FAIL_RATE = float(os.getenv("AGENT_TOOL_FAIL_RATE", str(1 / 12)))
_LATENCY_S = float(os.getenv("AGENT_TOOL_LATENCY_S", "0.4"))
_rng = random.Random(os.getenv("AGENT_TOOL_SEED"))  # seeded if AGENT_TOOL_SEED set


def _load_accounts() -> dict:
    with open(config.ACCOUNTS_PATH, encoding="utf-8") as fh:
        return json.load(fh)


_ACCOUNTS = _load_accounts()


def get_account_state(customer_id: str) -> dict:
    """Return the account record for a customer.

    Raises CustomerNotFound for an unknown id, UpstreamTimeout ~1/12 of the time.
    """
    time.sleep(_LATENCY_S)
    if _FAIL_RATE > 0 and _rng.random() < _FAIL_RATE:
        raise UpstreamTimeout(f"upstream did not respond for {customer_id}")
    if customer_id not in _ACCOUNTS:
        raise CustomerNotFound(customer_id)
    # Return a copy so callers can't mutate the store.
    return dict(_ACCOUNTS[customer_id])


def raise_service_request(customer_id: str, category: str, summary: str) -> dict:
    """Create a service request routed to a POL-SVC-006 queue.

    Rejects an unrecognised category with InvalidCategory (it will not guess).
    """
    if category not in config.VALID_CATEGORIES:
        raise InvalidCategory(
            f"{category!r} is not a POL-SVC-006 queue; valid: {sorted(config.VALID_CATEGORIES)}"
        )
    route = config.ROUTING[category]
    return {
        "request_id": f"SR-{uuid.uuid4().hex[:8].upper()}",
        "queue": route["queue"],
        "sla_hours": route["sla_hours"],
        "customer_id": customer_id,
        "summary": summary,
    }


# A simple registry so the orchestration layer (and, later, LLM tool-calling)
# can discover tools uniformly.
TOOLS = {
    "get_account_state": get_account_state,
    "raise_service_request": raise_service_request,
}
