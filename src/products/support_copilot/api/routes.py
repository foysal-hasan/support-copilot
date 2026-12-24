"""HTTP routes. They translate between JSON and the use cases, and nothing else."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Query, UploadFile

from foundation.api.dependencies import PrincipalDep
from foundation.domain.errors import InvalidInput
from products.support_copilot.application.knowledge import Knowledge
from products.support_copilot.application.tickets import Tickets
from products.support_copilot.domain.tickets import Status

from .schemas import (
    DocumentChange,
    DocumentIn,
    DocumentInfoOut,
    DocumentOut,
    Escalation,
    ReasonCount,
    Reply,
    Saved,
    StatsOut,
    TicketIn,
    TicketInfo,
    TicketOut,
    VoteIn,
)

Limit = Annotated[int, Query(ge=1, le=100)]
Before = Annotated[UUID | None, Query(description="Return items older than this id")]
MAX_FILES = 20


def build_router(knowledge: Knowledge, tickets: Tickets, sample: list[tuple[str, bytes]]) -> APIRouter:
    router = APIRouter(tags=["Support copilot"])

    @router.get("/documents")
    async def list_documents(who: PrincipalDep, before: Before = None, limit: Limit = 50) -> list[DocumentInfoOut]:
        """Documents, newest first, with the votes on their passages."""
        return [DocumentInfoOut.model_validate(d) for d in await knowledge.list(who.org_id, before, limit)]

    @router.post("/documents", status_code=201)
    async def add_document(body: DocumentIn, who: PrincipalDep) -> Saved:
        """Add a document. Each heading starts a new passage. Search by meaning follows in the background."""
        return Saved(id=await knowledge.save(who.org_id, body.title, body.body))

    @router.post("/documents/files", status_code=201)
    async def add_files(files: Annotated[list[UploadFile], File()], who: PrincipalDep) -> list[Saved]:
        """Up to 20 UTF-8 Markdown or text files, 5 MB together. All are added, or none."""
        if len(files) > MAX_FILES:
            raise InvalidInput(f"Add at most {MAX_FILES} files at a time.")
        data = [(f.filename or "document", await f.read()) for f in files]
        return [Saved(id=i) for i in await knowledge.save_files(who.org_id, data)]

    @router.post("/documents/sample", status_code=201)
    async def add_sample(who: PrincipalDep) -> list[Saved]:
        """Documents of an invented company, to try the product with."""
        return [Saved(id=i) for i in await knowledge.save_files(who.org_id, sample)]

    @router.get("/documents/{document_id}")
    async def get_document(document_id: UUID, who: PrincipalDep) -> DocumentOut:
        """The full text of a document."""
        return DocumentOut.model_validate(await knowledge.get(who.org_id, document_id))

    @router.put("/documents/{document_id}")
    async def replace_document(document_id: UUID, body: DocumentChange, who: PrincipalDep) -> Saved:
        """Replace a document. Votes on its old passages are removed."""
        return Saved(id=await knowledge.save(who.org_id, body.title, body.body, document_id, body.seen))

    @router.delete("/documents/{document_id}", status_code=204)
    async def delete_document(document_id: UUID, who: PrincipalDep) -> None:
        """Delete a document. Tickets that already showed its passages keep their copy."""
        await knowledge.delete(who.org_id, document_id)

    @router.post("/tickets", status_code=202)
    async def open_ticket(body: TicketIn, who: PrincipalDep) -> TicketOut:
        """Add a ticket. Answering runs in the background. Read the ticket until its status is no longer `working`."""
        return TicketOut.of(await tickets.open(who.org_id, body.subject, body.body))

    @router.get("/tickets")
    async def list_tickets(
        who: PrincipalDep, status: Status | None = None, before: Before = None, limit: Limit = 50
    ) -> list[TicketInfo]:
        """Tickets, newest first, optionally with one status only."""
        return [TicketInfo.model_validate(t) for t in await tickets.list(who.org_id, status, before, limit)]

    @router.get("/tickets/{ticket_id}")
    async def get_ticket(ticket_id: UUID, who: PrincipalDep) -> TicketOut:
        """The ticket with its passages, draft, reply and votes."""
        return TicketOut.of(await tickets.get(who.org_id, ticket_id))

    @router.post("/tickets/{ticket_id}/approve")
    async def approve(ticket_id: UUID, body: Reply, who: PrincipalDep) -> TicketOut:
        """Save the final reply of a ticket in `review`. Nothing is sent to the customer."""
        return TicketOut.of(await tickets.approve(who.org_id, ticket_id, who.actor, body.reply))

    @router.post("/tickets/{ticket_id}/draft-again", status_code=202)
    async def draft_again(ticket_id: UUID, who: PrincipalDep) -> TicketOut:
        """Search and draft again for a ticket in `review`, for example after changing a document."""
        return TicketOut.of(await tickets.draft_again(who.org_id, ticket_id))

    @router.post("/tickets/{ticket_id}/escalate")
    async def escalate(ticket_id: UUID, body: Escalation, who: PrincipalDep) -> TicketOut:
        """Pass a ticket in `review` to somebody else, with a reason."""
        return TicketOut.of(await tickets.escalate(who.org_id, ticket_id, who.actor, body.reason))

    @router.post("/tickets/{ticket_id}/resolve")
    async def resolve(ticket_id: UUID, body: Reply, who: PrincipalDep) -> TicketOut:
        """Close an `escalated` ticket with the reply that was given."""
        return TicketOut.of(await tickets.resolve(who.org_id, ticket_id, who.actor, body.reply))

    @router.put("/tickets/{ticket_id}/votes/{passage_id}")
    async def vote(ticket_id: UUID, passage_id: UUID, body: VoteIn, who: PrincipalDep) -> TicketOut:
        """Say whether a passage helped. Votes move it a little up or down for similar questions."""
        return TicketOut.of(await tickets.vote(who.org_id, ticket_id, passage_id, body.helpful))

    @router.delete("/tickets/{ticket_id}", status_code=204)
    async def delete_ticket(ticket_id: UUID, who: PrincipalDep) -> None:
        """Delete the ticket, its draft, its reply and its votes."""
        await tickets.delete(who.org_id, ticket_id)

    @router.get("/stats")
    async def stats(who: PrincipalDep) -> StatsOut:
        """Tickets by status, the 20 most common reasons for escalation, and votes."""
        s = await tickets.stats(who.org_id)
        reasons = [ReasonCount(reason=reason, tickets=n) for reason, n in s.escalation_reasons]
        return StatsOut(**{**vars(s), "escalation_reasons": reasons})

    return router
