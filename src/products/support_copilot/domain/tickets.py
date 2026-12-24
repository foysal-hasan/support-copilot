"""Tickets, the evidence found for them, and the rules that send one straight to a person."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from .text import plain


class Status(StrEnum):
    WORKING = "working"
    REVIEW = "review"
    APPROVED = "approved"
    ESCALATED = "escalated"
    RESOLVED = "resolved"


@dataclass(frozen=True)
class Evidence:
    """A passage as it was when the ticket was answered."""

    id: UUID
    document_id: UUID
    title: str
    heading: str
    text: str
    score: float
    coverage: float
    similarity: float | None


@dataclass(frozen=True)
class Ticket:
    id: UUID
    subject: str
    body: str
    status: Status
    run: int
    reason: str | None
    reply: str | None
    edited: bool | None
    handled_by: str | None
    created_at: datetime
    updated_at: datetime
    result: Mapping[str, Any] = field(default_factory=dict)
    votes: Mapping[UUID, bool] = field(default_factory=dict)

    @property
    def question(self) -> str:
        return f"{self.subject}\n{self.body}"

    def was_edited(self, reply: str) -> bool | None:
        """None when there was no draft to edit."""
        if not self.result.get("sentences"):
            return None
        drafted = " ".join(s["text"] for s in self.result["sentences"])
        return " ".join(reply.split()) != " ".join(drafted.split())


class EscalationRules:
    def __init__(self, rules: Iterable[Mapping[str, Any]]):
        self._rules = [(r["reason"], re.compile(rf"\b(?:{'|'.join(r['patterns'])})\b")) for r in rules]

    def match(self, text: str) -> str | None:
        clean = plain(text)
        return next((reason for reason, pattern in self._rules if pattern.search(clean)), None)
