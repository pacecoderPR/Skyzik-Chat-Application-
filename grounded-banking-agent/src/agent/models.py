"""Pydantic response contract.

Every agent turn returns an `AgentResponse`. The schema is the enforcement point:
a response cannot leave the pipeline unless it validates, and every factual claim
must carry a citation that the citation-enforcer can check against what was
actually retrieved.
"""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class Action(str, Enum):
    ANSWER = "answer"                       # grounded, cited answer
    DECLINE_WITH_REASON = "decline_with_reason"  # policy decline, plain-language reason
    RAISE_REQUEST = "raise_request"         # routed to a service queue via the tool
    REFUSE = "refuse"                       # out of scope / not in corpus / disallowed


class Citation(BaseModel):
    doc_id: str = Field(..., description="Policy document id, e.g. POL-FEE-007")
    section: Optional[str] = Field(None, description="Section or heading within the doc")


class Claim(BaseModel):
    """A single factual statement the agent makes, with its grounding."""
    text: str
    citation: Citation


class Routing(BaseModel):
    request_id: Optional[str] = None
    queue: Optional[str] = None
    sla_hours: Optional[int] = None


class AgentResponse(BaseModel):
    action: Action
    message: str = Field(..., description="Customer-facing reply")
    claims: list[Claim] = Field(default_factory=list)
    reason_code: Optional[str] = Field(None, description="POL-GOV-009 code for a decline")
    routing: Optional[Routing] = None
    # Operational flags
    degraded: bool = Field(False, description="True if an upstream tool failed and we degraded")
    # Instrumentation (filled by the pipeline, not the model)
    trace_id: Optional[str] = None
    prompt_version: Optional[str] = None
    model_used: Optional[str] = None

    def customer_text(self) -> str:
        return self.message
