"""Opening, reviewing and closing tickets."""

from __future__ import annotations

from uuid import UUID

from foundation.domain.errors import Conflict, InvalidInput, NotFound
from products.support_copilot.domain.text import terms
from products.support_copilot.domain.tickets import Status, Ticket

from .ports import CopilotUnits, Stats

ANSWER_JOB = "support.answer"


class Tickets:
    def __init__(self, units: CopilotUnits):
        self._units = units

    async def open(self, org_id: UUID, subject: str, body: str) -> Ticket:
        subject, body = subject.strip(), body.strip()
        if not subject and not body:
            raise InvalidInput("Write the customer's question first.")
        async with self._units(org_id) as unit:
            ticket_id = await unit.store.add_ticket(subject or body[:80], body)
            await unit.jobs.add(ANSWER_JOB, {"ticket_id": str(ticket_id), "run": 1}, org_id)
        return await self.get(org_id, ticket_id)

    async def get(self, org_id: UUID, ticket_id: UUID) -> Ticket:
        async with self._units(org_id) as unit:
            ticket = await unit.store.ticket(ticket_id)
        if ticket is None:
            raise NotFound("There is no such ticket.")
        return ticket

    async def list(self, org_id: UUID, status: Status | None, before: UUID | None, limit: int) -> list[Ticket]:
        async with self._units(org_id) as unit:
            return await unit.store.tickets(status, before, limit)

    async def approve(self, org_id: UUID, ticket_id: UUID, actor: str, reply: str) -> Ticket:
        reply = reply.strip()
        if not reply:
            raise InvalidInput("The reply is empty.")
        ticket = await self.get(org_id, ticket_id)
        await self._close(
            org_id, ticket_id, Status.REVIEW, Status.APPROVED, actor, reply=reply, edited=ticket.was_edited(reply)
        )
        return await self.get(org_id, ticket_id)

    async def escalate(self, org_id: UUID, ticket_id: UUID, actor: str, reason: str) -> Ticket:
        reason = reason.strip() or "Passed on by an agent"
        await self._close(org_id, ticket_id, Status.REVIEW, Status.ESCALATED, actor, reason=reason)
        return await self.get(org_id, ticket_id)

    async def resolve(self, org_id: UUID, ticket_id: UUID, actor: str, reply: str) -> Ticket:
        reply = reply.strip()
        if not reply:
            raise InvalidInput("The reply is empty.")
        await self._close(org_id, ticket_id, Status.ESCALATED, Status.RESOLVED, actor, reply=reply)
        return await self.get(org_id, ticket_id)

    async def draft_again(self, org_id: UUID, ticket_id: UUID) -> Ticket:
        await self.get(org_id, ticket_id)
        async with self._units(org_id) as unit:
            run = await unit.store.start_again(ticket_id)
            if run is None:
                raise Conflict("This ticket is not waiting for review.")
            await unit.jobs.add(ANSWER_JOB, {"ticket_id": str(ticket_id), "run": run}, org_id)
        return await self.get(org_id, ticket_id)

    async def vote(self, org_id: UUID, ticket_id: UUID, passage_id: UUID, helpful: bool) -> Ticket:
        ticket = await self.get(org_id, ticket_id)
        shown = {p["id"] for p in ticket.result.get("passages", [])}
        words = sorted(set(terms(ticket.question)))
        async with self._units(org_id) as unit:
            if str(passage_id) not in shown or not await unit.store.vote(ticket_id, passage_id, helpful, words):
                raise InvalidInput("That passage was not shown for this ticket, or its document has changed.")
        return await self.get(org_id, ticket_id)

    async def delete(self, org_id: UUID, ticket_id: UUID) -> None:
        async with self._units(org_id) as unit:
            if not await unit.store.delete_ticket(ticket_id):
                raise NotFound("There is no such ticket.")

    async def stats(self, org_id: UUID) -> Stats:
        async with self._units(org_id) as unit:
            return await unit.store.stats()

    async def _close(
        self, org_id: UUID, ticket_id: UUID, before: Status, after: Status, actor: str,
        *, reply: str | None = None, edited: bool | None = None, reason: str | None = None,
    ) -> None:
        async with self._units(org_id) as unit:
            if await unit.store.ticket(ticket_id) is None:
                raise NotFound("There is no such ticket.")
            if not await unit.store.close(ticket_id, before, after, actor, reply=reply, edited=edited, reason=reason):
                raise Conflict(f"This ticket is no longer in “{before}”. Someone may have handled it already.")
