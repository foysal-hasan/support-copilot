"""Request and response shapes."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from foundation.api.text import Text
from products.support_copilot.domain.tickets import Status, Ticket


class DocumentIn(BaseModel):
    title: Text = Field(min_length=1, max_length=200)
    body: Text = Field(min_length=1, max_length=500_000, description="Markdown. Each heading starts a new passage.")


class DocumentChange(DocumentIn):
    seen: datetime | None = Field(
        default=None, description="The `updated_at` you read. If somebody saved the document since, the answer is 409."
    )


class Saved(BaseModel):
    id: UUID


class DocumentInfoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    updated_at: datetime
    indexed: bool = Field(description="False while the document is only searchable by words")
    passages: int
    helpful: int
    unhelpful: int


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    body: str
    updated_at: datetime
    indexed: bool


class TicketIn(BaseModel):
    subject: Text = Field(default="", max_length=300)
    body: Text = Field(default="", max_length=20_000)


class TicketInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    subject: str
    status: Status
    reason: str | None
    created_at: datetime
    updated_at: datetime


class PassageOut(BaseModel):
    id: UUID
    document_id: UUID
    title: str
    heading: str
    text: str
    score: float
    coverage: float = Field(description="Share of the question's rare-word weight in this passage")
    similarity: float | None = Field(description="Cosine similarity; null if not indexed yet")


class ConfidenceOut(BaseModel):
    enough: bool
    coverage: float
    similarity: float | None


class Cited(BaseModel):
    passage_id: UUID
    number: int
    quote: str


class CheckedSentence(BaseModel):
    text: str
    citations: list[Cited]


class TicketOut(TicketInfo):
    body: str
    passages: list[PassageOut] = []
    confidence: ConfidenceOut | None = None
    sentences: list[CheckedSentence] = Field(default=[], description="AI sentences whose quotes and numbers were found")
    problems: list[str] = Field(default=[], description="AI sentences that were removed, and why")
    error: str | None = Field(default=None, description="Why there is no AI draft")
    reply: str | None
    edited: bool | None = Field(description="Whether the draft was changed; null without a draft")
    handled_by: str | None
    votes: dict[UUID, bool]

    @classmethod
    def of(cls, ticket: Ticket) -> TicketOut:
        return cls(**{**vars(ticket), **ticket.result})


class Reply(BaseModel):
    reply: Text = Field(min_length=1, max_length=20_000)


class Escalation(BaseModel):
    reason: Text = Field(default="", max_length=500)


class VoteIn(BaseModel):
    helpful: bool


class ReasonCount(BaseModel):
    reason: str
    tickets: int


class StatsOut(BaseModel):
    tickets: int
    by_status: dict[str, int]
    escalation_reasons: list[ReasonCount]
    approved_edited: int
    helpful_votes: int
    unhelpful_votes: int
