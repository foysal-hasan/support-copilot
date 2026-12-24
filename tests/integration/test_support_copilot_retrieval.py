"""Retrieval quality with the real embedding model on 50 labelled questions about the sample documents.

The set is small and was written together with the documents. It guards against regressions; it does
not predict accuracy on real help centers."""

import json
from pathlib import Path

import pytest

from foundation.infrastructure.embeddings import LocalEmbedder
from products.support_copilot.application.answering import Answering
from products.support_copilot.application.knowledge import Knowledge
from products.support_copilot.infrastructure.store import PostgresCopilotUnits
from products.support_copilot.module import DATA, load_rules
from tests.conftest import World

pytestmark = [pytest.mark.anyio, pytest.mark.integration]
QUESTIONS = [json.loads(x) for x in (Path(__file__).parents[1] / "retrieval_questions.jsonl").read_text().splitlines()]


async def test_retrieval_quality(world: World) -> None:
    async with world.services.database.transaction() as db:
        cursor = await db.execute("INSERT INTO organizations (name) VALUES ('Eval') RETURNING id")
        org = (await cursor.fetchone())["id"]
    units, embedder = PostgresCopilotUnits(world.services.database), LocalEmbedder()
    knowledge = Knowledge(units, embedder)
    files = [(path.name, path.read_bytes()) for path in sorted((DATA / "sample_docs").glob("*.md"))]
    for document_id in await knowledge.save_files(org, files):
        await knowledge.index(org, document_id)
    answering = Answering(units, embedder, world.model, load_rules())
    first = answerable = right = false_answers = 0
    for row in QUESTIONS:
        found, confidence, _ = await answering.search(org, row["query"])
        relevant = row["relevant"]
        right += confidence.enough == bool(relevant)
        false_answers += confidence.enough and not relevant
        if relevant:
            answerable += 1
            first += f"{found[0].title} > {found[0].heading}" in relevant
    print(f"\nhit@1 {first}/{answerable}, gate {right}/{len(QUESTIONS)}, false answers {false_answers}")
    assert first / answerable >= 0.75 and right / len(QUESTIONS) >= 0.8 and false_answers == 0
