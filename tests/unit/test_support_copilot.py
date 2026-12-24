import time
from uuid import UUID, uuid4

import pytest

from products.support_copilot.domain.drafting import Draft, verify
from products.support_copilot.domain.ranking import Corpus, KeywordMatch, Keywords, Ranked, Vote, fuse, judge
from products.support_copilot.domain.text import split_document, terms
from products.support_copilot.domain.tickets import Evidence
from products.support_copilot.module import load_rules

A, B = UUID(int=1), UUID(int=2)


def evidence(text: str) -> Evidence:
    return Evidence(A, B, "Billing", "Refunds", text, 0.1, 0.5, 0.8)


def test_verification_rejects_invented_quotes_and_numbers() -> None:
    source = [evidence("Refunds are paid within 14 days to the original card.")]
    draft = Draft.model_validate({"can_answer": True, "missing": "", "sentences": [
        {"text": "You get it in 14 days.", "citations": [{"passage": 1, "quote": "paid within 14 days"}]},
        {"text": "You get it in 5 days.", "citations": [{"passage": 1, "quote": "paid within 14 days"}]},
        {"text": "It is instant.", "citations": [{"passage": 1, "quote": "refunds are instant for all"}]},
        {"text": "Another source.", "citations": [{"passage": 7, "quote": "paid within 14 days"}]},
    ]})
    good, problems = verify(draft, source)
    assert [s["text"] for s in good] == ["You get it in 14 days."]
    assert len(problems) == 3


def test_ranking_prefers_rare_words_and_votes_only_nudge() -> None:
    question = "refund invoice"
    matches = [KeywordMatch(A, 10, terms("refund")), KeywordMatch(B, 10, terms(question))]
    keywords = Keywords(question, matches, Corpus(9, 10))
    assert keywords.rank() == [B, A]
    assert keywords.coverage(B) == 1 and 0 < keywords.coverage(A) < 1 and keywords.coverage(uuid4()) == 0
    similar = frozenset(terms(question))
    ranked = fuse(question, keywords, {}, [Vote(A, True, similar)] * 50)
    assert ranked[0].score - ranked[1].score < 0.02
    assert fuse("x", Keywords("x", [], Corpus(0, 0)), {}, []) == []


def test_gate() -> None:
    assert not judge([]).enough
    assert judge([Ranked(A, 1, 0.1, 0.7)]).enough
    assert not judge([Ranked(A, 1, 0.1, 0.62)]).enough
    assert judge([Ranked(A, 1, 0.5, 0.62)]).enough


def test_long_sections_are_split_without_losing_text() -> None:
    body = "# A\n" + "word " * 1000 + "\n\n# B\nshort"
    sections = split_document(body)
    assert all(len(s.text) <= 1200 for s in sections)
    assert sum(s.text.count("word") for s in sections) == 1000
    assert sections[-1].heading == "B"


@pytest.mark.parametrize("text", ["My account was hacked", "I will call my lawyer", "let me talk to a human"])
def test_risky_tickets_go_to_people(text: str) -> None:
    assert load_rules().match(text)
    assert load_rules().match("How do I export my data?") is None


def test_headings() -> None:
    body = "# Prices ##\na\n\n# C#\nb\n\n#\nc\n# " + "long " * 80 + "\nd"
    assert [s.heading for s in split_document(body)] == ["Prices", "C#"]


@pytest.mark.parametrize("filler", [" ", "#", " #"])
def test_a_crafted_heading_is_split_quickly(filler: str) -> None:
    """The pattern once needed quadratic time, in the process that answers everybody's requests."""
    started = time.process_time()
    split_document("# a" + filler * (400_000 // len(filler)) + "b\ntext")
    assert time.process_time() - started < 1
