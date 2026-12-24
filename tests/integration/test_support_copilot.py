import asyncio
from typing import Any

import httpx
import pytest

from foundation.domain.errors import Unavailable
from foundation.infrastructure.jobs import MAX_ATTEMPTS
from tests.conftest import World

pytestmark = [pytest.mark.anyio, pytest.mark.integration]
BASE = "/api/v1/support-copilot"
REFUNDS = {"title": "Refunds", "body": "# Refund time\nRefunds are paid within 14 days to the original card."}
QUESTION = {"subject": "Refund time", "body": "When are refunds paid to my original card?"}
GOOD = {"can_answer": True, "missing": "", "sentences": [
    {"text": "Your refund arrives within 14 days.", "citations": [{"passage": 1, "quote": "paid within 14 days"}]}]}
BAD = {"can_answer": True, "missing": "", "sentences": [
    {"text": "Your refund arrives in 2 days.", "citations": [{"passage": 1, "quote": "paid within 14 days"}]}]}


async def ready(world: World, email: str = "sam@example.com") -> httpx.AsyncClient:
    client = await world.sign_up(email, email)
    assert (await client.post(f"{BASE}/documents", json=REFUNDS)).status_code == 201
    await world.work()
    return client


async def ask(world: World, client: httpx.AsyncClient, body: dict[str, str] = QUESTION) -> dict[str, Any]:
    response = await client.post(f"{BASE}/tickets", json=body)
    assert response.status_code == 202 and response.json()["status"] == "working"
    await world.work()
    return (await client.get(f"{BASE}/tickets/{response.json()['id']}")).json()


async def test_from_question_to_approved_reply(world: World) -> None:
    client = await ready(world)
    assert (await client.get(f"{BASE}/documents")).json()[0]["indexed"] is True
    world.model.answers = [GOOD]
    ticket = await ask(world, client)
    assert ticket["status"] == "review" and ticket["confidence"]["enough"]
    assert ticket["sentences"][0]["citations"][0]["passage_id"] == ticket["passages"][0]["id"]
    url = f"{BASE}/tickets/{ticket['id']}"
    voted = await client.put(f"{url}/votes/{ticket['passages'][0]['id']}", json={"helpful": True})
    assert voted.json()["votes"] == {ticket["passages"][0]["id"]: True}
    done = (await client.post(f"{url}/approve", json={"reply": "Hi! Your refund arrives within 14 days."})).json()
    assert (done["status"], done["edited"], done["handled_by"]) == ("approved", True, "sam@example.com")
    stats = (await client.get(f"{BASE}/stats")).json()
    assert stats["by_status"] == {"approved": 1} and stats["helpful_votes"] == 1


async def test_a_wrong_draft_is_retried_with_reasons_and_never_shown(world: World) -> None:
    client = await ready(world)
    world.model.answers = [BAD, GOOD]
    ticket = await ask(world, client)
    assert "numbers that are not in its source" in world.model.prompts[1]
    assert [s["text"] for s in ticket["sentences"]] == ["Your refund arrives within 14 days."]
    world.model.answers = [BAD, BAD]
    ticket = await ask(world, client)
    assert ticket["status"] == "escalated" and ticket["sentences"] == [] and ticket["problems"]


async def test_without_ai_a_person_still_gets_the_passages(world: World) -> None:
    client = await ready(world)
    ticket = await ask(world, client)
    assert ticket["status"] == "review" and ticket["passages"] and "not switched on" in ticket["error"]
    world.model.answers = [Unavailable("The AI service is busy.")]
    url = f"{BASE}/tickets/{ticket['id']}"
    assert (await client.post(f"{url}/draft-again")).status_code == 202
    assert (await client.post(f"{url}/draft-again")).status_code == 409
    await world.work()
    assert (await client.get(url)).json()["error"] == "The AI service is busy."


async def test_risky_and_uncovered_questions_never_reach_the_model(world: World) -> None:
    client = await ready(world)
    risky = await ask(world, client, {"subject": "", "body": "My account was hacked, refund me"})
    uncovered = await ask(world, client, {"subject": "", "body": "Do you sell bicycles?"})
    assert risky["status"] == uncovered["status"] == "escalated"
    assert "takeover" in risky["reason"] and "do not seem to cover" in uncovered["reason"]
    assert world.model.prompts == []
    url = f"{BASE}/tickets/{risky['id']}/resolve"
    assert (await client.post(url, json={"reply": "Done"})).json()["status"] == "resolved"


async def test_only_one_agent_can_approve(world: World) -> None:
    client = await ready(world)
    ticket = await ask(world, client)
    url = f"{BASE}/tickets/{ticket['id']}/approve"
    answers = await asyncio.gather(*(client.post(url, json={"reply": f"Reply {i}"}) for i in range(5)))
    assert sorted(r.status_code for r in answers) == [200, 409, 409, 409, 409]


async def test_customers_cannot_reach_each_other(world: World) -> None:
    ann, bob = await ready(world, "ann@example.com"), await ready(world, "bob@example.com")
    ticket = await ask(world, ann)
    document = (await ann.get(f"{BASE}/documents")).json()[0]["id"]
    url = f"{BASE}/tickets/{ticket['id']}"
    attempts = [
        bob.get(url), bob.delete(url), bob.post(f"{url}/approve", json={"reply": "x"}), bob.post(f"{url}/draft-again"),
        bob.post(f"{url}/escalate", json={}), bob.get(f"{BASE}/documents/{document}"),
        bob.put(f"{BASE}/documents/{document}", json=REFUNDS), bob.delete(f"{BASE}/documents/{document}"),
    ]
    assert [r.status_code for r in await asyncio.gather(*attempts)] == [404] * len(attempts)
    assert (await bob.get(f"{BASE}/tickets")).json() == []
    bobs = await ask(world, bob)
    assert {p["document_id"] for p in bobs["passages"]}.isdisjoint({document})


async def test_the_database_itself_separates_customers(world: World) -> None:
    """Even a query that forgets the organization returns nothing from others."""
    await ready(world)
    async with world.services.database.transaction() as db:
        row = await (await db.execute("SELECT id FROM organizations")).fetchone()
        for table in ("support_documents", "support_passages", "support_tickets", "support_votes"):
            assert (await (await db.execute(f"SELECT count(*) AS n FROM {table}")).fetchone())["n"] == 0
    async with world.services.database.transaction(row["id"]) as db:
        assert (await (await db.execute("SELECT count(*) AS n FROM support_documents")).fetchone())["n"] == 1
    async with world.services.database.transaction() as db:  # The setting does not stay on the connection.
        assert (await (await db.execute("SELECT count(*) AS n FROM support_documents")).fetchone())["n"] == 0


async def test_editing_a_document_replaces_its_passages(world: World) -> None:
    client = await ready(world)
    key = (await client.get(f"{BASE}/documents")).json()[0]["id"]
    body = {"title": "Refunds", "body": "Refunds are paid within 30 days to the original card."}
    assert (await client.put(f"{BASE}/documents/{key}", json=body)).status_code == 200
    await world.work()
    ticket = await ask(world, client)
    assert "30 days" in ticket["passages"][0]["text"] and "14 days" not in str(ticket)


async def test_plan_limits_help_passages(world: World) -> None:
    client = await ready(world)
    body = {"title": "Big", "body": "\n".join(f"# H{i}\ntext {i}" for i in range(500))}
    assert (await client.post(f"{BASE}/documents", json=body)).status_code == 402


async def test_files_and_paging(world: World) -> None:
    client = await ready(world)
    files = [("files", ("a.md", b"# Title\nText", "text/markdown")), ("files", ("b.txt", b"Plain", "text/plain"))]
    assert (await client.post(f"{BASE}/documents/files", files=files)).status_code == 201
    bad = [("files", ("c.txt", b"\xff\xfe\x00", "text/plain"))]
    assert (await client.post(f"{BASE}/documents/files", files=bad)).status_code == 422
    first = (await client.get(f"{BASE}/documents?limit=2")).json()
    rest = (await client.get(f"{BASE}/documents?limit=2&before={first[-1]['id']}")).json()
    assert [d["title"] for d in first + rest] == ["b", "Title", "Refunds"]
    assert (await client.post(f"{BASE}/tickets", json={"body": "a\x00b"})).status_code == 422


async def test_a_job_that_keeps_failing_hands_the_ticket_to_a_person(world: World) -> None:
    client = await ready(world)
    world.model.answers = [RuntimeError("bug")] * MAX_ATTEMPTS
    ticket = await client.post(f"{BASE}/tickets", json=QUESTION)
    for _ in range(MAX_ATTEMPTS):
        assert await world.worker.run_one()
        async with world.services.database.transaction() as db:
            await db.execute("UPDATE jobs SET run_at = now() WHERE failed_at IS NULL")
    assert not await world.worker.run_one()
    after = (await client.get(f"{BASE}/tickets/{ticket.json()['id']}")).json()
    assert after["status"] == "escalated" and "app failed" in after["reason"]
    assert (await world.services.jobs.waiting())[2] == 1


async def test_when_the_correction_fails_the_verified_sentences_stay(world: World) -> None:
    client = await ready(world)
    half = GOOD | {"sentences": GOOD["sentences"] + BAD["sentences"]}
    world.model.answers = [half, Unavailable("The AI service is busy.")]
    ticket = await ask(world, client)
    assert len(ticket["sentences"]) == len(ticket["problems"]) == 1 and ticket["error"] is None


async def test_a_reply_without_a_draft_is_not_an_edited_draft(world: World) -> None:
    client = await ready(world)
    ticket = await ask(world, client)
    done = await client.post(f"{BASE}/tickets/{ticket['id']}/approve", json={"reply": "Within 14 days."})
    assert done.json()["status"] == "approved" and done.json()["edited"] is None
    assert (await client.get(f"{BASE}/stats")).json()["approved_edited"] == 0


async def test_one_bad_file_stops_the_whole_upload(world: World) -> None:
    client = await ready(world)
    files = [("files", ("good.md", b"# Good\nText")), ("files", ("empty.md", b"# Only a title"))]
    refused = await client.post(f"{BASE}/documents/files", files=files)
    assert refused.status_code == 422 and "empty.md" in refused.json()["message"]
    assert [d["title"] for d in (await client.get(f"{BASE}/documents")).json()] == ["Refunds"]


async def test_two_people_cannot_overwrite_each_others_document(world: World) -> None:
    client = await ready(world)
    url = f"{BASE}/documents/{(await client.get(f'{BASE}/documents')).json()[0]['id']}"
    seen = (await client.get(url)).json()["updated_at"]
    assert (await client.put(url, json=REFUNDS | {"body": "First", "seen": seen})).status_code == 200
    second = await client.put(url, json=REFUNDS | {"body": "Second", "seen": seen})
    assert second.status_code == 409 and "Somebody else" in second.json()["message"]
    assert (await client.get(url)).json()["body"] == "First"


async def test_a_failed_new_draft_keeps_the_passages(world: World) -> None:
    client = await ready(world)
    ticket = await ask(world, client)
    url = f"{BASE}/tickets/{ticket['id']}"
    world.model.answers = [RuntimeError("bug")] * MAX_ATTEMPTS
    await client.post(f"{url}/draft-again")
    for _ in range(MAX_ATTEMPTS):
        await world.work()
        async with world.services.database.transaction() as db:
            await db.execute("UPDATE jobs SET run_at = now() WHERE failed_at IS NULL")
    after = (await client.get(url)).json()
    assert after["status"] == "escalated" and after["passages"] == ticket["passages"]
