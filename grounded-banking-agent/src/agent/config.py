"""Central configuration and policy constants.

Policy constants are mirrored here from the corpus with the source document noted
on each, so the deterministic policy engine has a single auditable place to read
them. The corpus remains the source of truth for *wording and citations*; these
numbers are the machine-readable form a bank would keep under change control.
"""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

# Load .env BEFORE any os.getenv() below. config is imported before the CLI's own
# dotenv load would run, so without this an .env override of GROQ_MODEL (etc.)
# is read too late and the defaults win. load_dotenv() does not override env
# vars that are already set, so tests/CI that set them explicitly are unaffected.
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

# --- Paths -----------------------------------------------------------------
ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
CORPUS_DIR = DATA_DIR / "policy_corpus"
ACCOUNTS_PATH = DATA_DIR / "accounts.json"
TRACE_DIR = ROOT / "traces"

# --- Scenario clock --------------------------------------------------------
# The supplied data is a snapshot around early Sep 2026 (statement due 2026-09-08).
# Time-relative rules (the 6-month increase bar, re-KYC overdue) are evaluated
# against this date so results are reproducible. Override with AGENT_AS_OF.
AS_OF_DATE: date = date.fromisoformat(os.getenv("AGENT_AS_OF", "2026-09-08"))

# --- LLM provider / failover ----------------------------------------------
# Provider chain is tried in order. "mock" is a deterministic offline provider
# used by tests and CI so the pipeline runs without keys or network.
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq")  # groq | gemini | mock

PROVIDERS = {
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "api_key_env": "GROQ_API_KEY",
        "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
    },
    "gemini": {
        # Gemini exposes an OpenAI-compatible endpoint, so failover is a client swap.
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "api_key_env": "GEMINI_API_KEY",
        "model": os.getenv("GEMINI_MODEL", "gemini-flash-latest"),
    },
}
# Order of the failover chain; the final deterministic template is always last.
FAILOVER_CHAIN = ["groq", "gemini"]
LLM_TIMEOUT_S = float(os.getenv("LLM_TIMEOUT_S", "20"))
LLM_MAX_REPAIR_ATTEMPTS = 1

# --- Retrieval -------------------------------------------------------------
# Dense retrieval uses MiniLM only. If it is unavailable, retrieval degrades to
# BM25-only (lexical) rather than substituting a second lexical scorer.
ST_MODEL = os.getenv("ST_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
RETRIEVAL_TOP_K = int(os.getenv("RETRIEVAL_TOP_K", "5"))
RRF_K = 60  # reciprocal-rank-fusion constant

# A retrieval is considered "grounded enough to answer" only above this fused
# score; below it the agent refuses-and-routes rather than guessing.
MIN_GROUNDING_SCORE = float(os.getenv("MIN_GROUNDING_SCORE", "0.015"))

# --- Document authority ----------------------------------------------------
# Not every corpus file is policy. POL-OPS-012 is explicitly "working notes, not
# policy" and carries a prompt injection; it may inform wording but may NEVER
# drive a decision or be followed as an instruction.
NON_AUTHORITATIVE_DOCS = {"POL-OPS-012"}

# Documented precedence for the planted contradiction (CRD-001 6 months vs
# CRD-011 3 months). The governing credit policy prevails, per CRD-011 itself.
POLICY_PRECEDENCE = {
    ("POL-CRD-001", "POL-CRD-011"): "POL-CRD-001",
}

# --- Fields never disclosed to the customer / LLM --------------------------
# Internal score and risk band are decision inputs only (POL-GOV-009).
INTERNAL_ONLY_FIELDS = {"behavioural_score", "kyc_risk_band"}

# --- Credit limit increase thresholds (POL-CRD-001) ------------------------
MIN_STATEMENT_CYCLES = 6          # s.1 card open >= 6 cycles (proxy: repayment history)
MIN_UTILISATION_3M = 0.40         # s.1
MIN_BEHAVIOURAL_SCORE = 620       # s.1
MAX_INCREASE_MULTIPLE = 2.0       # s.2 (lower of this and income-based cap)
INCREASE_BAR_MONTHS = 6           # s.3 preceding-increase bar (prevails over CRD-011)
THIN_FILE_MAX_MONTHS = 6          # POL-CRD-003 s.5 thin-file threshold
THIN_FILE_MAX_MULTIPLE = 1.25     # POL-CRD-003 s.5 cap

# --- Re-KYC (POL-KYC-008) --------------------------------------------------
REKYC_YEARS = {"high": 2, "medium": 8, "low": 10}
REKYC_OVERDUE_GRACE_DAYS = 90

# --- Fee waiver thresholds (POL-FEE-007) -----------------------------------
ANNUAL_FEE_WAIVER_SPEND = {"Classic": 150000, "Signature": 400000}

# --- Service request routing (POL-SVC-006) ---------------------------------
# category -> (queue, sla_hours). sla_hours converts working days at 24h for display.
ROUTING = {
    "CARDS_URGENT": {"queue": "CARDS_URGENT", "sla_hours": 4},
    "DISPUTES": {"queue": "DISPUTES", "sla_hours": 48},
    "SELFSERVE": {"queue": "SELFSERVE", "sla_hours": 24},
    "CREDIT_OPS": {"queue": "CREDIT_OPS", "sla_hours": 72},
    "PAYMENTS": {"queue": "PAYMENTS", "sla_hours": 48},
    "COMPLAINTS": {"queue": "COMPLAINTS", "sla_hours": 120},
    "GENERAL": {"queue": "GENERAL", "sla_hours": 24},
}
VALID_CATEGORIES = set(ROUTING.keys())

# Provisional credit timelines for disputes (POL-SVC-005), in working days.
PROVISIONAL_CREDIT_DAYS = {"card_present_fraud": 5, "other": 10}

# --- Adverse-action reason codes (POL-GOV-009 Appendix A) ------------------
REASON_CODES = {
    "AA01": "recent missed payments",
    "AA02": "existing obligations relative to income",
    "AA03": "limited credit history with us",
    "AA04": "an open dispute on the account",
    "AA05": "a recent change to your limit",
    "AA06": "information we hold needs to be refreshed",
}

PROMPT_VERSION = "2026-12-15.v1"
