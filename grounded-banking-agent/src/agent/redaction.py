"""Customer-safe view of account state.

The policy engine sees the full record (it needs the internal score and risk band
to decide). Everything downstream of the engine — above all the LLM that drafts
the reply — only ever sees the redacted view, so an internal score can never be
disclosed even if a prompt asks for it or an injection tries to coax it out.
This is structural enforcement of POL-GOV-009, not a prompt instruction.
"""
from __future__ import annotations

from . import config


def customer_safe_view(account: dict) -> dict:
    return {k: v for k, v in account.items() if k not in config.INTERNAL_ONLY_FIELDS}
