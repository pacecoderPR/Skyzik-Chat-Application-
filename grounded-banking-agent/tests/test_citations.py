from agent import citations
from agent.models import Citation, Claim


def _claim(doc_id: str) -> Claim:
    return Claim(text="a policy statement", citation=Citation(doc_id=doc_id))


def test_claims_citing_allowed_docs_are_kept():
    chk = citations.enforce([_claim("POL-FEE-007")], {"POL-FEE-007"})
    assert chk.ok
    assert len(chk.kept) == 1 and not chk.dropped


def test_claim_citing_disallowed_doc_is_dropped():
    chk = citations.enforce([_claim("POL-FEE-007"), _claim("POL-OPS-012")], {"POL-FEE-007"})
    assert not chk.ok                                   # a drop means the whole draft is rejected
    assert [c.citation.doc_id for c in chk.dropped] == ["POL-OPS-012"]
    assert [c.citation.doc_id for c in chk.kept] == ["POL-FEE-007"]
