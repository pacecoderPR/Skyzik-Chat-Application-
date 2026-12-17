"""LLM transport with provider failover and token accounting.

This file only knows how to *talk to models*. It tries each provider in the
failover chain (Groq -> Gemini) and returns the first success. If every provider
fails it raises LLMUnavailable; the *third* tier — a deterministic safe template
— lives in the drafter, because "what to say when there is no model" is a
drafting decision, not a transport one.

Both providers are OpenAI-compatible, so one client type serves both and
failover is a base_url/key/model swap. Temperature defaults to 0 for
reproducible, auditable output.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

from . import config


class LLMUnavailable(RuntimeError):
    """Every provider in the chain failed (no keys, no network, or errors)."""


class _ProviderUnavailable(RuntimeError):
    """One provider can't even be attempted (missing key or SDK)."""


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_s: float


class LLMClient:
    def __init__(self, chain: list[str] | None = None, providers: dict | None = None):
        self.chain = chain or config.FAILOVER_CHAIN
        self.providers = providers or config.PROVIDERS
        self._clients: dict[str, object] = {}       # built lazily, cached

    # -- client construction (skipped silently if a provider can't be used) --
    def _get_client(self, name: str):
        if name in self._clients:
            return self._clients[name]
        cfg = self.providers[name]
        key = os.getenv(cfg["api_key_env"])
        if not key:
            raise _ProviderUnavailable(f"{name}: {cfg['api_key_env']} not set")
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise _ProviderUnavailable(f"{name}: openai SDK not installed ({exc})")
        client = OpenAI(base_url=cfg["base_url"], api_key=key, timeout=config.LLM_TIMEOUT_S)
        self._clients[name] = client
        return client

    # -- single provider call (factored out so failover is testable) --------
    def _call_provider(self, name: str, messages: list[dict], json_mode: bool,
                       temperature: float) -> LLMResult:
        client = self._get_client(name)             # may raise _ProviderUnavailable
        model = self.providers[name]["model"]
        kwargs = {"model": model, "messages": messages, "temperature": temperature}
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        t0 = time.perf_counter()
        resp = client.chat.completions.create(**kwargs)
        latency = time.perf_counter() - t0
        usage = getattr(resp, "usage", None)
        return LLMResult(
            text=resp.choices[0].message.content or "",
            provider=name,
            model=model,
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
            latency_s=latency,
        )

    # -- public: try the chain, first success wins --------------------------
    def complete(self, messages: list[dict], json_mode: bool = False,
                 temperature: float = 0.0) -> LLMResult:
        errors: list[str] = []
        for name in self.chain:
            try:
                return self._call_provider(name, messages, json_mode, temperature)
            except Exception as exc:                 # provider down, rate-limited, no key
                errors.append(f"{name}: {exc}")
        raise LLMUnavailable("all providers failed -> " + " | ".join(errors))
