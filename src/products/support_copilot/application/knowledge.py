"""Adding, replacing and indexing help documents."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from foundation.application.ports import Embedder
from foundation.domain.errors import Conflict, InvalidInput, LimitReached, NotFound
from foundation.domain.files import decode_text
from foundation.domain.plans import PLANS
from products.support_copilot.domain.text import HEADING, Section, heading_text, split_document

from .ports import CopilotUnit, CopilotUnits, Document, DocumentInfo

INDEX_JOB = "support.index"
MAX_SECTIONS = 1000


@dataclass(frozen=True)
class Draft:
    """A document that can be saved."""

    title: str
    body: str
    sections: Sequence[Section]


def _checked(title: str, body: str, name: str = "This document") -> Draft:
    title, sections = title.strip(), split_document(body)
    if not title or not sections:
        raise InvalidInput(f"{name} needs a title and some text below its headings.")
    if len(sections) > MAX_SECTIONS:
        raise InvalidInput(f"{name} has more than {MAX_SECTIONS:,} sections. Split it into smaller ones.")
    return Draft(title, body, sections)


def _from_file(name: str, data: bytes) -> Draft:
    """Markdown or text. A first-level heading at the top becomes the title."""
    body = decode_text(data, name).strip()
    if "\x00" in body:
        raise InvalidInput(f"{name} is not a text file.")
    title = name.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    first = HEADING.match(body)
    if first and body.startswith("# "):
        title, body = heading_text(first), body[first.end() :].strip()
    return _checked(title[:200], body, name)


class Knowledge:
    def __init__(self, units: CopilotUnits, embedder: Embedder):
        self._units, self._embedder = units, embedder

    async def save(self, org_id: UUID, title: str, body: str, document_id: UUID | None = None,
                   seen: datetime | None = None) -> UUID:
        """Searchable by words at once; by meaning as soon as the index job has run. With `seen`, a document
        is replaced only if nobody else saved it since that time."""
        draft = _checked(title, body)
        async with self._units(org_id) as unit:
            await self._check_plan(unit, len(draft.sections), document_id)
            if document_id is None:
                return await self._add(unit, org_id, draft)
            if not await unit.store.replace_document(document_id, draft.title, body, seen):
                if await unit.store.document(document_id) is None:
                    raise NotFound("There is no such document.")
                raise Conflict("Somebody else saved this document meanwhile. Copy your text, then open it again.")
            await self._index_later(unit, org_id, document_id, draft)
        return document_id

    async def save_files(self, org_id: UUID, files: Sequence[tuple[str, bytes]]) -> list[UUID]:
        """All files or none, so that a corrected upload does not add the good ones twice."""
        drafts = [_from_file(name, data) for name, data in files]
        async with self._units(org_id) as unit:
            await self._check_plan(unit, sum(len(d.sections) for d in drafts), None)
            return [await self._add(unit, org_id, draft) for draft in drafts]

    async def _check_plan(self, unit: CopilotUnit, new: int, replaced: UUID | None) -> None:
        await unit.store.lock_documents()
        limit = PLANS[await unit.store.plan()].storage_items
        if await unit.store.passage_count(except_document=replaced) + new > limit:
            raise LimitReached(f"Your plan includes {limit:,} help passages. Remove a document or upgrade.")

    async def _add(self, unit: CopilotUnit, org_id: UUID, draft: Draft) -> UUID:
        document_id = await unit.store.add_document(draft.title, draft.body)
        await self._index_later(unit, org_id, document_id, draft)
        return document_id

    async def _index_later(self, unit: CopilotUnit, org_id: UUID, document_id: UUID, draft: Draft) -> None:
        await unit.store.set_passages(document_id, draft.title, draft.sections)
        await unit.jobs.add(INDEX_JOB, {"document_id": str(document_id)}, org_id)

    async def list(self, org_id: UUID, before: UUID | None, limit: int) -> list[DocumentInfo]:
        async with self._units(org_id) as unit:
            return await unit.store.documents(before, limit)

    async def get(self, org_id: UUID, document_id: UUID) -> Document:
        async with self._units(org_id) as unit:
            document = await unit.store.document(document_id)
        if document is None:
            raise NotFound("There is no such document.")
        return document

    async def delete(self, org_id: UUID, document_id: UUID) -> None:
        async with self._units(org_id) as unit:
            if not await unit.store.delete_document(document_id):
                raise NotFound("There is no such document.")

    async def index(self, org_id: UUID, document_id: UUID) -> None:
        """Safe to repeat: passages that changed meanwhile are gone and are skipped."""
        async with self._units(org_id) as unit:
            waiting = await unit.store.passages_without_embedding(document_id)
        vectors = await self._embedder.embed([f"{p.title}: {p.heading}\n{p.text}" for p in waiting]) if waiting else []
        async with self._units(org_id) as unit:
            embeddings = {p.id: v for p, v in zip(waiting, vectors, strict=True)}
            await unit.store.save_embeddings(document_id, embeddings)
