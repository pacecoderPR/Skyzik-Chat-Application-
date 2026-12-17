"""Per-request trace -> one JSON line in traces/traces.jsonl.

Lightweight on purpose: full visibility (intent, action, retrieval, tokens,
latency, model, errors, degradation) with zero infrastructure. The at-scale
answer (OpenTelemetry + a collector) is documented in the README, not built.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import config


@dataclass
class Trace:
    trace_id: str = field(default_factory=lambda: "T-" + uuid.uuid4().hex[:10])
    question: str = ""
    customer_id: str | None = None
    intent: str | None = None
    intent_method: str | None = None        # 'rules' or 'llm'
    action: str | None = None
    retrieved: list[str] = field(default_factory=list)   # chunk ids
    grounding: list[str] = field(default_factory=list)    # doc ids allowed as citations
    draft_source: str | None = None          # 'llm' or 'template'
    model_used: str | None = None
    prompt_version: str = config.PROMPT_VERSION
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_s: float = 0.0
    degraded: bool = False
    errors: list[str] = field(default_factory=list)

    def write(self, path: Path | None = None) -> None:
        path = path or (config.TRACE_DIR / "traces.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(self)) + "\n")
