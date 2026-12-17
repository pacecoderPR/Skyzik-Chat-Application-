"""Corpus loader.

Reads the 12 policy markdown files into memory as PolicyDoc objects. Each doc
carries:
  * doc_id       — the stable key (POL-FEE-007) shared by retrieval, the policy
                   engine's grounding_doc_ids, and citation enforcement.
  * authoritative — False for POL-OPS-012 (working notes, not policy). Flagged
                   the moment the file enters the system, so nothing downstream
                   has to re-decide whether a doc may drive a decision.

Chunking strategy: one whole document = one unit. The docs are ~1 KB each, so a
document is already a coherent retrieval unit; section-level splitting would add
code for finer citations we don't need at this size. (If we ever want
POL-CRD-001 §3 style citations, it is a localised change here.)
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import config


@dataclass(frozen=True)
class PolicyDoc:
    doc_id: str
    title: str
    text: str
    authoritative: bool
    path: str


def _doc_id_from_filename(name: str) -> str:
    """'POL-FEE-007_fees_and_charges.md' -> 'POL-FEE-007'."""
    stem = name.rsplit(".", 1)[0]          # drop '.md'
    return stem.split("_", 1)[0]           # keep the ID before the first '_'


def _title_from_text(text: str, fallback: str) -> str:
    """First '# ' heading is the human-readable title."""
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("# "):
            return s[2:].strip()
    return fallback


def load_corpus(corpus_dir: Optional[Path] = None) -> list[PolicyDoc]:
    corpus_dir = corpus_dir or config.CORPUS_DIR
    docs: list[PolicyDoc] = []
    for path in sorted(corpus_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8").strip()
        doc_id = _doc_id_from_filename(path.name)
        docs.append(
            PolicyDoc(
                doc_id=doc_id,
                title=_title_from_text(text, doc_id),
                text=text,
                authoritative=doc_id not in config.NON_AUTHORITATIVE_DOCS,
                path=str(path),
            )
        )
    return docs


def corpus_by_id(docs: list[PolicyDoc]) -> dict[str, PolicyDoc]:
    """O(1) lookup by doc_id, for the policy engine and citation enforcement."""
    return {d.doc_id: d for d in docs}


# --- Section-aware chunking ------------------------------------------------
@dataclass(frozen=True)
class Chunk:
    """A retrievable unit: one per ## section where a doc has them, else the
    whole document. Carrying doc_id + section lets citations be section-precise
    (e.g. POL-CRD-001 #3. Mandatory declines). The full PolicyDoc is still
    available via corpus_by_id when the drafter wants a doc's whole text.
    """
    doc_id: str
    section: Optional[str]
    text: str
    authoritative: bool

    @property
    def chunk_id(self) -> str:
        return f"{self.doc_id} #{self.section}" if self.section else self.doc_id


# Matches a markdown H2 ('## Heading') but not H1 ('# Title') or H3 ('### x').
_H2 = re.compile(r"^##\s+(.*\S)\s*$")


def _split_sections(text: str) -> list[tuple[Optional[str], str]]:
    """Return [(section_name_or_None, body), ...].

    Everything before the first ## heading comes back as (None, preamble) —
    for our corpus that preamble is just the title + metadata line.
    """
    sections: list[tuple[Optional[str], list[str]]] = [(None, [])]
    for line in text.splitlines():
        m = _H2.match(line)
        if m:
            sections.append((m.group(1).strip(), []))
        else:
            sections[-1][1].append(line)
    return [(name, "\n".join(body).strip()) for name, body in sections]


def chunk_docs(docs: list[PolicyDoc]) -> list[Chunk]:
    """Split each doc on its ## headings where present; keep section-less docs
    whole. A section chunk is prefixed with the doc title so it is
    self-contained for embedding and for the LLM. The title+metadata preamble
    is dropped from sectioned docs (doc_id already carries that identity, and
    effective-date precedence lives in config, not retrieval).
    """
    chunks: list[Chunk] = []
    for d in docs:
        named = [(name, body) for name, body in _split_sections(d.text) if name and body]
        if not named:
            chunks.append(Chunk(d.doc_id, None, d.text, d.authoritative))
            continue
        for name, body in named:
            chunks.append(Chunk(d.doc_id, name, f"# {d.title}\n## {name}\n{body}".strip(),
                                d.authoritative))
    return chunks
