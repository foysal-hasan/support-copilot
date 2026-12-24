"""Storage the copilot needs. Each unit of work belongs to one organization."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from foundation.application.ports import JobQueue
from products.support_copilot.domain.ranking import Corpus, KeywordMatch, Vote
from products.support_copilot.domain.text import Section
from products.support_copilot.domain.tickets import Status, Ticket


@dataclass(frozen=True)
class DocumentInfo:
    id: UUID
    title: str
    updated_at: datetime
    indexed: bool
    passages: int
    helpful: int
    unhelpful: int


@dataclass(frozen=True)
class Document:
    id: UUID
    title: str
    body: str
    updated_at: datetime
    indexed: bool


@dataclass(frozen=True)
class StoredPassage:
    id: UUID
    document_id: UUID
    title: str
    heading: str
    text: str


@dataclass(frozen=True)
class Stats:
    tickets: int
    by_status: Mapping[str, int]
    escalation_reasons: Sequence[tuple[str, int]]
    approved_edited: int
    helpful_votes: int
    unhelpful_votes: int


class CopilotStore(Protocol):
    async def plan(self) -> str: ...

    # Documents
    async def lock_documents(self) -> None: ...
    async def passage_count(self, except_document: UUID | None = None) -> int: ...
    async def add_document(self, title: str, body: str) -> UUID: ...
    async def replace_document(self, document_id: UUID, title: str, body: str, seen: datetime | None) -> bool:
        """Only if it was last saved at `seen`, when that is given."""

    async def set_passages(self, document_id: UUID, title: str, sections: Sequence[Section]) -> None: ...
    async def documents(self, before: UUID | None, limit: int) -> list[DocumentInfo]: ...
    async def document(self, document_id: UUID) -> Document | None: ...
    async def delete_document(self, document_id: UUID) -> bool: ...
    async def passages_without_embedding(self, document_id: UUID) -> list[StoredPassage]: ...
    async def save_embeddings(self, document_id: UUID, embeddings: Mapping[UUID, list[float]]) -> None: ...

    # Search
    async def corpus(self) -> Corpus: ...
    async def keyword_matches(self, words: Sequence[str]) -> list[KeywordMatch]: ...
    async def nearest(self, embedding: list[float], limit: int) -> dict[UUID, float]: ...
    async def recent_votes(self, limit: int) -> list[Vote]: ...
    async def passages(self, ids: Sequence[UUID]) -> dict[UUID, StoredPassage]: ...

    # Tickets
    async def add_ticket(self, subject: str, body: str) -> UUID: ...
    async def ticket(self, ticket_id: UUID) -> Ticket | None: ...
    async def tickets(self, status: Status | None, before: UUID | None, limit: int) -> list[Ticket]: ...
    async def save_outcome(
        self, ticket: Ticket, status: Status, reason: str | None, result: Mapping[str, Any]
    ) -> bool:
        """Only if this run of the ticket is still the current one."""

    async def start_again(self, ticket_id: UUID) -> int | None:
        """Move a ticket from review to working and return its new run number."""

    async def close(
        self, ticket_id: UUID, before: Status, after: Status, actor: str,
        *, reply: str | None = None, edited: bool | None = None, reason: str | None = None,
    ) -> bool:
        """Change the status only if it is still `before`."""

    async def delete_ticket(self, ticket_id: UUID) -> bool: ...
    async def vote(self, ticket_id: UUID, passage_id: UUID, helpful: bool, words: Sequence[str]) -> bool: ...
    async def stats(self) -> Stats: ...


class CopilotUnit(Protocol):
    @property
    def store(self) -> CopilotStore: ...
    @property
    def jobs(self) -> JobQueue: ...


class CopilotUnits(Protocol):
    def __call__(self, org_id: UUID) -> AbstractAsyncContextManager[CopilotUnit]: ...
