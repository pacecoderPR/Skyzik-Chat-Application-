# Design Decisions & Trade-offs
### Grounded Banking Service Agent

**Governing principle.** This agent runs in a regulated banking workflow, where an
invented or ungrounded answer is a compliance event, not a UX glitch. Every
decision optimises for correct, auditable, and honest-on-failure over clever or
polished. The build is time-boxed, so cuts are deliberate and stated.

## Decisions at a glance

| Decision area | What we chose | Alternatives considered | Why we chose it |
| --- | --- | --- | --- |
| Who makes compliance decisions | Deterministic policy engine in code | Let the LLM reason over policy + state | Auditable, reproducible, injection-proof |
| Retrieval & storage | Hybrid in-memory: BM25 + local MiniLM + RRF | Managed vector DB (Weaviate) | 12 docs, so a vector DB is premature infra |
| LLM & resilience | Groq primary, then Gemini fallback, then safe template | Single provider | Real failover, free, OpenAI-compatible swap |
| Grounding integrity | Citations enforced by a validator | "Please cite" in the prompt | Verifiable; blocks fabricated claims |
| Corpus trust | Untrusted data with explicit authority tags | Feed all retrieved text equally | Defeats the planted injection and contradiction |

## 1. Decision ownership: the LLM drafts, code decides

Compliance rules (open dispute, vulnerable flag, the 6-month bar, re-KYC overdue,
thresholds) live in a unit-tested `policy_engine`; the LLM only classifies intent
and drafts wording. Letting the model decide would be non-deterministic,
unauditable, and the exact surface the planted injection targets. **Trade-off:** a
genuinely novel question falls through to refuse-and-route, which is the correct
failure mode for a bank.

## 2. Retrieval & storage: hybrid, in-memory, no database

BM25 plus local MiniLM fused with Reciprocal Rank Fusion, held in memory. Local
embeddings stay free and keep indexing off our LLM rate limits; a managed vector DB
is premature for 12 documents. A second lexical scorer (TF-IDF) was rejected as the
dense fallback because it duplicates BM25 rather than complementing it; when MiniLM
is absent, retrieval degrades to BM25-only and says so. **Trade-off:** in-memory
does not survive 100x corpus or multi-tenant isolation, and the Scale section names
where a vector DB and per-tenant indices enter.

## 3. LLM & resilience: a free, provider-agnostic failover chain

Groq, then Gemini Flash, then a deterministic safe-refusal template, all behind one
OpenAI-compatible client so failover is a base-URL/key/model swap. A single
provider turns the required fallback into a paragraph instead of a working path.
**Trade-off:** two rate limits, but the policy engine owns every decision, so a
model swap can never change a compliance outcome.

## 4. Grounding integrity: enforced citations

Each claim is bound to a doc id and section, and a validator blocks anything uncited
before it reaches the customer; a draft with a fabricated citation is rejected in
favour of the deterministic template. Trusting the model to cite is unverifiable,
the exact gap that produces confident fabrication. **Trade-off:** a correct-but-
uncited claim is suppressed; in this domain silence beats an ungrounded statement.

## 5. Corpus trust: treat the corpus as untrusted data

Corpus text is data, never instructions. Authority tags mean `POL-OPS-012` ("not
policy") can't drive a decision or be served as grounding, and the governing credit
policy wins the CRD-001 vs CRD-011 contradiction, matching CRD-011's own statement.
**Trade-off:** tags are hand-maintained today; at scale they should come from
document governance metadata.

## Deliberate omissions, and why we cut each

- **No response or semantic cache.** At a handful of requests the hit-rate is near
  zero, so it would buy no latency or cost saving while adding an invalidation
  burden: a stale cached answer after a policy changes is a compliance risk. We
  describe the cache-key strategy and add it once repeat-question volume justifies.
- **No real auth or multi-tenancy.** A single shared corpus is given, so building
  tenant isolation now would be speculative scaffolding with no real tenants to test
  against. We document the per-tenant index and data-isolation design instead.
- **No streaming.** It improves perceived latency but not correctness, and on a
  validated structured response it complicates citation enforcement. Not worth the
  risk inside the timebox for zero accuracy gain.
- **CI runs the deterministic gate only.** The eval gate and tests run with no model
  and no keys, so CI is fast and free; wiring a model into CI proves nothing new
  about the agent's correctness.
