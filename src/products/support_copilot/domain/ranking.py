"""Hybrid ranking: keywords (BM25) and meaning, merged by rank, nudged by votes, with a confidence gate."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from .text import terms

CANDIDATES = 30
RRF = 60
KEYWORD_WEIGHT = 0.4  # Meaning ranks better on the dev questions; keywords still help exact names and codes.
K1, B = 1.3, 0.6
FEEDBACK_LIMIT = 0.012  # Less than one first-place ranking (1/61), so votes cannot take over.
SIMILAR_QUESTION = 0.3
# Gate thresholds were chosen on the "dev" half of tests/retrieval_questions.jsonl.
STRONG_SIMILARITY = 0.68
FAIR_SIMILARITY = 0.60
FAIR_COVERAGE = 0.45
KEYWORD_COVERAGE = 0.60


@dataclass(frozen=True)
class KeywordMatch:
    """A passage that contains at least one word of the question."""

    passage_id: UUID
    length: int
    found: Sequence[str]  # question words in the passage, repeated as often as they occur


@dataclass(frozen=True)
class Corpus:
    passages: int
    average_length: float


@dataclass(frozen=True)
class Vote:
    passage_id: UUID
    helpful: bool
    question_terms: frozenset[str]


@dataclass(frozen=True)
class Ranked:
    passage_id: UUID
    score: float
    coverage: float
    similarity: float | None


@dataclass(frozen=True)
class Confidence:
    enough: bool
    coverage: float
    similarity: float | None


def index_terms(title: str, heading: str, text: str) -> list[str]:
    """Heading words count twice, because they say what a passage is about."""
    return terms(f"{title} {heading} {heading} {text}")


class Keywords:
    """BM25 from the matching passages alone: they hold every count the formula needs."""

    def __init__(self, question: str, matches: Iterable[KeywordMatch], corpus: Corpus):
        self._words = set(terms(question))
        self._matches = {m.passage_id: (m.length, Counter(m.found)) for m in matches}
        self._corpus = corpus
        self._frequency = Counter(word for _, counts in self._matches.values() for word in counts)

    def _rarity(self, word: str) -> float:
        n = self._frequency[word]
        return math.log(1 + (self._corpus.passages - n + 0.5) / (n + 0.5))

    def rank(self) -> list[UUID]:
        scores = {}
        for passage_id, (length, counts) in self._matches.items():
            norm = K1 * (1 - B + B * length / (self._corpus.average_length or 1))
            scores[passage_id] = sum(self._rarity(w) * n * (K1 + 1) / (n + norm) for w, n in counts.items())
        return sorted(scores, key=lambda key: (-scores[key], key))

    def coverage(self, passage_id: UUID) -> float:
        """Share of the question's rare-word weight that a passage contains."""
        total = sum(self._rarity(w) for w in self._words)
        if passage_id not in self._matches or not total:
            return 0.0
        return sum(self._rarity(w) for w in self._matches[passage_id][1]) / total


def fuse(
    question: str, keywords: Keywords, meaning: Mapping[UUID, float], votes: Iterable[Vote], limit: int = 5
) -> list[Ranked]:
    """`meaning` maps passages to cosine similarity, best first."""
    points: defaultdict[UUID, float] = defaultdict(float)
    for ranking, weight in ((keywords.rank()[:CANDIDATES], KEYWORD_WEIGHT if meaning else 1), (list(meaning), 1)):
        for rank, key in enumerate(ranking, 1):
            points[key] += weight / (RRF + rank)
    for key, nudge in _nudges(question, votes).items():
        if key in points:
            points[key] += nudge
    top = sorted(points, key=lambda key: (-points[key], key))[:limit]
    return [
        Ranked(k, round(points[k], 5), round(keywords.coverage(k), 3), round(meaning[k], 3) if k in meaning else None)
        for k in top
    ]


def _nudges(question: str, votes: Iterable[Vote]) -> dict[UUID, float]:
    """Votes count in proportion to how alike the two questions are."""
    asked = set(terms(question))
    nudges: defaultdict[UUID, float] = defaultdict(float)
    for vote in votes:
        union = asked | vote.question_terms
        alike = len(asked & vote.question_terms) / len(union) if union else 0
        if alike >= SIMILAR_QUESTION:
            nudges[vote.passage_id] += alike * (FEEDBACK_LIMIT / 2) * (1 if vote.helpful else -1)
    return {key: max(-FEEDBACK_LIMIT, min(FEEDBACK_LIMIT, value)) for key, value in nudges.items()}


def judge(ranked: Sequence[Ranked]) -> Confidence:
    """Decide whether the evidence is good enough to draft from. Uses the three best passages."""
    top = ranked[:3]
    coverage = max((r.coverage for r in top), default=0.0)
    similarity = max((r.similarity for r in top if r.similarity is not None), default=None)
    if similarity is None:
        enough = coverage >= KEYWORD_COVERAGE
    else:
        enough = similarity >= STRONG_SIMILARITY or (similarity >= FAIR_SIMILARITY and coverage >= FAIR_COVERAGE)
    return Confidence(enough, coverage, similarity)
