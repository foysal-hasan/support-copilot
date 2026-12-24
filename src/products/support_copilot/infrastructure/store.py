"""Copilot storage in Postgres. Row-level security limits every query to one organization; queries
also name `org_id`, so they use the right index and stay correct on their own."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from pgvector import Vector
from psycopg.types.json import Jsonb

from foundation.infrastructure.database import Database, Row
from foundation.infrastructure.jobs import PostgresJobs
from foundation.infrastructure.organization_store import OrganizationStore
from products.support_copilot.application.ports import Document, DocumentInfo, Stats, StoredPassage
from products.support_copilot.domain.ranking import Corpus, KeywordMatch, Vote, index_terms
from products.support_copilot.domain.text import Section
from products.support_copilot.domain.tickets import Status, Ticket

TICKET = "id, subject, body, status, run, reason, reply, edited, handled_by, created_at, updated_at"


class PostgresCopilot(OrganizationStore):
    # Documents

    async def lock_documents(self) -> None:
        await self._one("SELECT pg_advisory_xact_lock(hashtextextended('support:' || %(org)s::text, 0))")

    async def passage_count(self, except_document: UUID | None = None) -> int:
        row = await self._one(
            """SELECT count(*) AS n FROM support_passages
               WHERE org_id = %(org)s AND document_id IS DISTINCT FROM %(document)s::uuid""",
            document=except_document,
        )
        return row["n"] if row else 0

    async def add_document(self, title: str, body: str) -> UUID:
        row = await self._one(
            "INSERT INTO support_documents (org_id, title, body) VALUES (%(org)s, %(title)s, %(body)s) RETURNING id",
            title=title, body=body,
        )
        assert row is not None  # noqa: S101
        return row["id"]

    async def replace_document(self, document_id: UUID, title: str, body: str, seen: datetime | None) -> bool:
        return await self._changed(
            """UPDATE support_documents SET title = %(title)s, body = %(body)s, updated_at = now(), indexed_at = NULL
               WHERE org_id = %(org)s AND id = %(id)s
               AND (%(seen)s::timestamptz IS NULL OR updated_at = %(seen)s)""",
            id=document_id, title=title, body=body, seen=seen,
        )

    async def set_passages(self, document_id: UUID, title: str, sections: Sequence[Section]) -> None:
        await self._changed(
            "DELETE FROM support_passages WHERE org_id = %(org)s AND document_id = %(id)s", id=document_id
        )
        async with self._db.cursor() as cursor:
            await cursor.executemany(
                """INSERT INTO support_passages (org_id, document_id, title, heading, content, terms)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                [
                    (self._org, document_id, title, s.heading, s.text, index_terms(title, s.heading, s.text))
                    for s in sections
                ],
            )

    async def documents(self, before: UUID | None, limit: int) -> list[DocumentInfo]:
        rows = await self._all(
            """SELECT d.id, d.title, d.updated_at, d.indexed_at IS NOT NULL AS indexed,
                      count(DISTINCT p.id) AS passages,
                      count(*) FILTER (WHERE v.helpful) AS helpful, count(*) FILTER (WHERE NOT v.helpful) AS unhelpful
               FROM (SELECT * FROM support_documents WHERE org_id = %(org)s
                       AND (%(before)s::uuid IS NULL OR id < %(before)s) ORDER BY id DESC LIMIT %(limit)s) d
               LEFT JOIN support_passages p ON p.document_id = d.id
               LEFT JOIN support_votes v ON v.passage_id = p.id
               GROUP BY d.id, d.title, d.updated_at, d.indexed_at ORDER BY d.id DESC""",
            before=before, limit=limit,
        )
        return [DocumentInfo(**r) for r in rows]

    async def document(self, document_id: UUID) -> Document | None:
        row = await self._one(
            """SELECT id, title, body, updated_at, indexed_at IS NOT NULL AS indexed FROM support_documents
               WHERE org_id = %(org)s AND id = %(id)s""",
            id=document_id,
        )
        return Document(**row) if row else None

    async def delete_document(self, document_id: UUID) -> bool:
        return await self._changed(
            "DELETE FROM support_documents WHERE org_id = %(org)s AND id = %(id)s", id=document_id
        )

    async def passages_without_embedding(self, document_id: UUID) -> list[StoredPassage]:
        rows = await self._all(
            """SELECT id, document_id, title, heading, content AS text FROM support_passages
               WHERE org_id = %(org)s AND document_id = %(id)s AND embedding IS NULL ORDER BY id""",
            id=document_id,
        )
        return [StoredPassage(**r) for r in rows]

    async def save_embeddings(self, document_id: UUID, embeddings: Mapping[UUID, list[float]]) -> None:
        async with self._db.cursor() as cursor:
            await cursor.executemany(
                "UPDATE support_passages SET embedding = %s WHERE org_id = %s AND id = %s",
                [(Vector(v), self._org, key) for key, v in embeddings.items()],
            )
        await self._changed(
            """UPDATE support_documents d SET indexed_at = now() WHERE org_id = %(org)s AND id = %(id)s
               AND NOT EXISTS (SELECT 1 FROM support_passages p WHERE p.document_id = d.id AND p.embedding IS NULL)""",
            id=document_id,
        )

    # Search. Plans limit passages per organization, so an exact scan of one organization is fast
    # and, unlike an approximate index shared by all customers, never misses its best passages.

    async def corpus(self) -> Corpus:
        row = await self._one(
            """SELECT count(*) AS n, coalesce(avg(cardinality(terms)), 0)::float AS average
               FROM support_passages WHERE org_id = %(org)s"""
        )
        return Corpus(row["n"], row["average"]) if row else Corpus(0, 0)

    async def keyword_matches(self, words: Sequence[str]) -> list[KeywordMatch]:
        rows = await self._all(
            """SELECT id, cardinality(terms) AS length,
                      ARRAY(SELECT t FROM unnest(terms) t WHERE t = ANY(%(words)s::text[])) AS found
               FROM support_passages WHERE org_id = %(org)s AND terms && %(words)s::text[]""",
            words=list(words),
        )
        return [KeywordMatch(r["id"], r["length"], r["found"]) for r in rows]

    async def nearest(self, embedding: list[float], limit: int) -> dict[UUID, float]:
        rows = await self._all(
            """SELECT id, 1 - (embedding <=> %(vector)s) AS similarity FROM support_passages
               WHERE org_id = %(org)s AND embedding IS NOT NULL ORDER BY embedding <=> %(vector)s LIMIT %(limit)s""",
            vector=Vector(embedding), limit=limit,
        )
        return {r["id"]: r["similarity"] for r in rows}

    async def recent_votes(self, limit: int) -> list[Vote]:
        rows = await self._all(
            """SELECT passage_id, helpful, question_terms FROM support_votes WHERE org_id = %(org)s
               ORDER BY voted_at DESC LIMIT %(limit)s""",
            limit=limit,
        )
        return [Vote(r["passage_id"], r["helpful"], frozenset(r["question_terms"])) for r in rows]

    async def passages(self, ids: Sequence[UUID]) -> dict[UUID, StoredPassage]:
        rows = await self._all(
            """SELECT id, document_id, title, heading, content AS text FROM support_passages
               WHERE org_id = %(org)s AND id = ANY(%(ids)s)""",
            ids=list(ids),
        )
        return {r["id"]: StoredPassage(**r) for r in rows}

    # Tickets

    async def add_ticket(self, subject: str, body: str) -> UUID:
        row = await self._one(
            "INSERT INTO support_tickets (org_id, subject, body) VALUES (%(org)s, %(subject)s, %(body)s) RETURNING id",
            subject=subject, body=body,
        )
        assert row is not None  # noqa: S101
        return row["id"]

    async def ticket(self, ticket_id: UUID) -> Ticket | None:
        row = await self._one(
            f"SELECT {TICKET}, result FROM support_tickets WHERE org_id = %(org)s AND id = %(id)s",  # noqa: S608
            id=ticket_id,
        )
        if row is None:
            return None
        votes = await self._all(
            "SELECT passage_id, helpful FROM support_votes WHERE org_id = %(org)s AND ticket_id = %(id)s", id=ticket_id
        )
        return _ticket(row | {"votes": {v["passage_id"]: v["helpful"] for v in votes}})

    async def tickets(self, status: Status | None, before: UUID | None, limit: int) -> list[Ticket]:
        filters = (" AND status = %(status)s" if status else "") + (" AND id < %(before)s" if before else "")
        rows = await self._all(
            f"""SELECT {TICKET} FROM support_tickets WHERE org_id = %(org)s{filters}
                ORDER BY id DESC LIMIT %(limit)s""",  # noqa: S608
            status=status.value if status else None, before=before, limit=limit,
        )
        return [_ticket(r) for r in rows]

    async def save_outcome(
        self, ticket: Ticket, status: Status, reason: str | None, result: Mapping[str, Any]
    ) -> bool:
        return await self._changed(
            """UPDATE support_tickets SET status = %(status)s, reason = %(reason)s, result = %(result)s,
               updated_at = now() WHERE org_id = %(org)s AND id = %(id)s AND run = %(run)s AND status = 'working'""",
            id=ticket.id, run=ticket.run, status=status.value, reason=reason, result=Jsonb(dict(result)),
        )

    async def start_again(self, ticket_id: UUID) -> int | None:
        row = await self._one(
            """UPDATE support_tickets SET status = 'working', run = run + 1, updated_at = now()
               WHERE org_id = %(org)s AND id = %(id)s AND status = 'review' RETURNING run""",
            id=ticket_id,
        )
        return row["run"] if row else None

    async def close(
        self, ticket_id: UUID, before: Status, after: Status, actor: str,
        *, reply: str | None = None, edited: bool | None = None, reason: str | None = None,
    ) -> bool:
        return await self._changed(
            """UPDATE support_tickets SET status = %(after)s, handled_by = %(actor)s, updated_at = now(),
               reply = coalesce(%(reply)s, reply), edited = coalesce(%(edited)s, edited),
               reason = coalesce(%(reason)s, reason)
               WHERE org_id = %(org)s AND id = %(id)s AND status = %(before)s""",
            id=ticket_id, before=before.value, after=after.value, actor=actor, reply=reply, edited=edited,
            reason=reason,
        )

    async def delete_ticket(self, ticket_id: UUID) -> bool:
        return await self._changed("DELETE FROM support_tickets WHERE org_id = %(org)s AND id = %(id)s", id=ticket_id)

    async def vote(self, ticket_id: UUID, passage_id: UUID, helpful: bool, words: Sequence[str]) -> bool:
        return await self._changed(
            """INSERT INTO support_votes (org_id, ticket_id, passage_id, helpful, question_terms)
               SELECT %(org)s, %(ticket)s, id, %(helpful)s, %(words)s FROM support_passages
               WHERE org_id = %(org)s AND id = %(passage)s
               ON CONFLICT (ticket_id, passage_id) DO UPDATE SET helpful = EXCLUDED.helpful, voted_at = now()""",
            ticket=ticket_id, passage=passage_id, helpful=helpful, words=list(words),
        )

    async def stats(self) -> Stats:
        statuses = await self._all(
            """SELECT status, count(*) AS n, count(*) FILTER (WHERE edited) AS edited
               FROM support_tickets WHERE org_id = %(org)s GROUP BY status"""
        )
        reasons = await self._all(
            """SELECT split_part(reason, '. Missing:', 1) AS reason, count(*) AS n FROM support_tickets
               WHERE org_id = %(org)s AND status IN ('escalated', 'resolved') AND reason IS NOT NULL
               GROUP BY 1 ORDER BY n DESC LIMIT 20"""
        )
        votes = await self._one(
            """SELECT count(*) FILTER (WHERE helpful) AS yes, count(*) FILTER (WHERE NOT helpful) AS no
               FROM support_votes WHERE org_id = %(org)s"""
        ) or {"yes": 0, "no": 0}
        return Stats(
            tickets=sum(r["n"] for r in statuses),
            by_status={r["status"]: r["n"] for r in statuses},
            escalation_reasons=[(r["reason"], r["n"]) for r in reasons],
            approved_edited=sum(r["edited"] for r in statuses if r["status"] == "approved"),
            helpful_votes=votes["yes"],
            unhelpful_votes=votes["no"],
        )


def _ticket(row: Row) -> Ticket:
    values: Row = row | {"status": Status(row["status"])}
    return Ticket(**values)


@dataclass(frozen=True)
class CopilotSession:
    store: PostgresCopilot
    jobs: PostgresJobs


class PostgresCopilotUnits:
    def __init__(self, database: Database):
        self._database = database

    @asynccontextmanager
    async def __call__(self, org_id: UUID) -> AsyncIterator[CopilotSession]:
        async with self._database.transaction(org_id) as connection:
            yield CopilotSession(PostgresCopilot(connection, org_id), PostgresJobs(connection))
