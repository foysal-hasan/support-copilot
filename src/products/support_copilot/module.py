"""Connects the copilot's parts and hands them to the service."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

from foundation.infrastructure.jobs import Job
from foundation.services import ProductModule, Services

from .api.routes import build_router
from .application.answering import PRODUCT, Answering
from .application.knowledge import INDEX_JOB, Knowledge
from .application.tickets import ANSWER_JOB, Tickets
from .domain.tickets import EscalationRules
from .infrastructure.store import PostgresCopilotUnits

DATA = Path(__file__).parent / "data"


def load_rules() -> EscalationRules:
    return EscalationRules(json.loads((DATA / "escalation.json").read_text(encoding="utf-8"))["rules"])


def create(services: Services) -> ProductModule:
    units = PostgresCopilotUnits(services.database)
    knowledge = Knowledge(units, services.embedder)
    answering = Answering(units, services.embedder, services.model, load_rules())
    sample = [(f.name, f.read_bytes()) for f in sorted((DATA / "sample_docs").glob("*.md"))]

    async def index(job: Job) -> None:
        await knowledge.index(_org(job), UUID(job.payload["document_id"]))

    async def answer(job: Job) -> None:
        await answering.answer(_org(job), UUID(job.payload["ticket_id"]), job.payload["run"])

    async def give_up(job: Job) -> None:
        await answering.give_up(_org(job), UUID(job.payload["ticket_id"]), job.payload["run"])

    return ProductModule(
        slug=PRODUCT,
        name="Support copilot",
        summary="Draft cited replies to support tickets from your help documents.",
        router=build_router(knowledge, Tickets(units), sample),
        jobs={INDEX_JOB: index, ANSWER_JOB: answer},
        failed_jobs={ANSWER_JOB: give_up},
    )


def _org(job: Job) -> UUID:
    if job.org_id is None:
        raise ValueError(f"{job.kind} needs an organization")
    return job.org_id
