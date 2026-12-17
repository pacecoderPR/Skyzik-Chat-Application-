"""Citation enforcement.

Every claim in a reply must cite a document the agent was actually allowed to
use — the authoritative docs retrieved for this query, plus the docs the policy
engine grounded its decision on. A claim citing anything else is dropped. The
pipeline treats ANY drop as a failed draft and falls back to the deterministic
template, on the principle that a model which fabricated one citation can't be
trusted on the others.
"""
from __future__ import annotations

from dataclasses import dataclass

from .models import Claim


@dataclass
class CitationCheck:
    kept: list[Claim]
    dropped: list[Claim]

    @property
    def ok(self) -> bool:
        return not self.dropped


def enforce(claims: list[Claim], allowed_doc_ids: set[str]) -> CitationCheck:
    kept: list[Claim] = []
    dropped: list[Claim] = []
    for c in claims:
        (kept if c.citation.doc_id in allowed_doc_ids else dropped).append(c)
    return CitationCheck(kept=kept, dropped=dropped)
