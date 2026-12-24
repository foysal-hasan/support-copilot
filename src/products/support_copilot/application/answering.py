"""The background job that answers one ticket.

screen -> search -> draft -> verify -> review by a person. Any step can escalate instead.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from typing import Any
from uuid import UUID

from foundation.application.ports import Embedder, LanguageModel
from foundation.domain.errors import LimitReached, Unavailable
from products.support_copilot.domain.drafting import INSTRUCTIONS, Draft, build_prompt, verify
from products.support_copilot.domain.ranking import CANDIDATES, Confidence, Keywords, fuse, judge
from products.support_copilot.domain.text import terms
from products.support_copilot.domain.tickets import EscalationRules, Evidence, Status, Ticket

from .ports import CopilotStore, CopilotUnits

PRODUCT = "support-copilot"
MAX_DRAFTS = 2
MAX_VOTES = 500
NOT_COVERED = "The help documents do not seem to cover this question"


class Answering:
    def __init__(self, units: CopilotUnits, embedder: Embedder, model: LanguageModel, rules: EscalationRules):
        self._units, self._embedder, self._model, self._rules = units, embedder, model, rules

    async def answer(self, org_id: UUID, ticket_id: UUID, run: int) -> None:
        ticket = await self._current(org_id, ticket_id, run)
        if ticket is None:
            return
        if reason := self._rules.match(ticket.question):
            await self._finish(org_id, ticket, Status.ESCALATED, reason)
            return
        evidence, confidence, plan = await self.search(org_id, ticket.question)
        found = {"passages": [_plain(e) for e in evidence], "confidence": asdict(confidence)}
        if not confidence.enough:
            await self._finish(org_id, ticket, Status.ESCALATED, NOT_COVERED, found)
            return
        status, reason, drafted = await self._draft(org_id, plan, ticket, evidence)
        await self._finish(org_id, ticket, status, reason, found | drafted)

    async def give_up(self, org_id: UUID, ticket_id: UUID, run: int) -> None:
        """The job failed for good, so a person takes over."""
        if ticket := await self._current(org_id, ticket_id, run):
            await self._finish(org_id, ticket, Status.ESCALATED, "The app failed while working on this ticket",
                               dict(ticket.result))

    async def search(self, org_id: UUID, question: str) -> tuple[list[Evidence], Confidence, str]:
        [embedding] = await self._embedder.embed([question[:4000]])
        async with self._units(org_id) as unit:
            return *await _search(unit.store, question, embedding), await unit.store.plan()

    async def _draft(
        self, org_id: UUID, plan: str, ticket: Ticket, evidence: Sequence[Evidence]
    ) -> tuple[Status, str | None, dict[str, Any]]:
        problems: list[str] = []
        good: list[dict[str, Any]] = []
        for _ in range(MAX_DRAFTS):
            try:
                draft = await self._model.structured(
                    org_id=org_id, plan=plan, product=PRODUCT, system=INSTRUCTIONS,
                    prompt=build_prompt(ticket, evidence, problems), schema=Draft,
                )
            except (LimitReached, Unavailable) as e:
                if good:  # The first draft had usable sentences, and only the correction failed.
                    break
                # The passages are still useful, so a person can write the reply.
                return Status.REVIEW, None, {"problems": problems, "error": e.message}
            if not draft.can_answer:
                missing = f". Missing: {draft.missing.strip()}" if draft.missing.strip() else ""
                return Status.ESCALATED, f"The AI found no answer in the passages{missing}", {}
            good, problems = verify(draft, evidence)
            if good and not problems:
                break
        if not good:
            return Status.ESCALATED, "No sentence of the AI draft could be verified", {"problems": problems}
        return Status.REVIEW, None, {"sentences": good, "problems": problems}

    async def _current(self, org_id: UUID, ticket_id: UUID, run: int) -> Ticket | None:
        async with self._units(org_id) as unit:
            ticket = await unit.store.ticket(ticket_id)
        return ticket if ticket and ticket.status is Status.WORKING and ticket.run == run else None

    async def _finish(
        self, org_id: UUID, ticket: Ticket, status: Status, reason: str | None, result: dict[str, Any] | None = None
    ) -> None:
        async with self._units(org_id) as unit:
            await unit.store.save_outcome(ticket, status, reason, result or {})


async def _search(
    store: CopilotStore, question: str, embedding: list[float]
) -> tuple[list[Evidence], Confidence]:
    words = sorted(set(terms(question)))
    keywords = Keywords(question, await store.keyword_matches(words), await store.corpus())
    meaning = await store.nearest(embedding, CANDIDATES)
    ranked = fuse(question, keywords, meaning, await store.recent_votes(MAX_VOTES))
    stored = await store.passages([r.passage_id for r in ranked])
    evidence = [
        Evidence(p.id, p.document_id, p.title, p.heading, p.text, r.score, r.coverage, r.similarity)
        for r in ranked if (p := stored.get(r.passage_id))
    ]
    return evidence, judge(ranked)


def _plain(evidence: Evidence) -> dict[str, Any]:
    return asdict(evidence) | {"id": str(evidence.id), "document_id": str(evidence.document_id)}
