# Support copilot

Draft cited replies to support tickets from your help documents.

![A ticket with a drafted reply, the passages it quotes, and one removed sentence](docs/images/main.png)

The company in the picture is invented. Its draft was written by hand and sent through the real checks, because this
version has not been tried with the live model.

## What it does

For support teams that answer the same questions from the same help documents.

- Add help documents as Markdown or text files, or write them on the page. Each heading starts a new passage.
- Paste a ticket. The app finds the passages that may answer it and drafts a reply from them.
- Each sentence of the draft links to the passage it quotes. The quote is marked in the passage.
- Edit the reply and approve it, ask for a new draft, or pass the ticket on.
- Tickets about security, legal matters or a person in distress go to a person first, without search or AI. So do
  tickets that ask for a person, and tickets the documents do not seem to cover.
- Mark passages as helpful or not. This moves them a little up or down for similar questions.
- The Quality page counts results and shows why tickets were escalated.

The app sends nothing to your customers. You copy the approved reply into your helpdesk.

## How it works

```
ticket ─► risk rules ─► search by words and meaning ─► strong enough? ─► AI draft ─► checks ─► person approves
              │                                              │                         │
              └──────────────────────► a person answers ◄────┴─────────────────────────┘
```

1. Fixed word patterns catch risky tickets.
2. Two searches run: by words (BM25) and by meaning (embeddings computed on your own server). Their rankings are merged.
3. If the best three passages are too weak, the ticket is escalated and no draft is made.
4. Otherwise the model drafts from the five best passages, and code checks the draft.

## Where AI is used, and how it is checked

Claude writes the draft. Code then keeps a sentence only if

- it quotes a passage that was found, and the quote is really in that passage, and
- every number in the sentence, written in digits, is also in the passages it cites.

If a sentence fails, the model gets one more try with the reasons. Sentences that still fail are removed and listed.
If none is left, the ticket goes to a person. The checks prove that a quote exists. They do not prove that it supports
the sentence, so a person approves every reply.

Without an API key, or when the AI budget is used up, you still get the passages and write the reply yourself.
Search uses a small embedding model on your server and no outside service.

The product has not been tried with live model output. Its tests use prepared answers.

## How good it is

`uv run pytest -q -s tests/integration/test_support_copilot_retrieval.py` runs the real search on 50 questions about
the eight example documents:

| Measure | Result |
|---|---|
| The right passage comes first | 30 of 36 questions that have an answer |
| Correct decision between drafting and escalating | 44 of 50 |
| Questions without an answer that passed as answerable | 0 of 14 |

The documents and questions are invented and were written together, and 23 of the 50 questions were used to choose the
limits. The numbers guard against getting worse. They do not predict results for your documents, and they say nothing
about the quality of drafts.

## Try it with the API

Create a key on the account page. `bookings.md` is a help document of your own.

```sh
curl http://127.0.0.1:8000/api/v1/support-copilot/documents/files \
  -H "Authorization: Bearer $KEY" -F files=@bookings.md
```
```json
[{"id": "01a2a69a-22e0-706f-8f18-7790949b9212"}]
```

```sh
curl http://127.0.0.1:8000/api/v1/support-copilot/tickets \
  -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"subject": "Late by an hour", "body": "We will bring the bikes back about 90 minutes late. What does that cost?"}'
```
```json
{"id": "01a2a69a-2328-7800-aa51-afa712229ceb", "status": "working", "passages": [], ...}
```

Read the ticket until its status is no longer `working`. This answer comes from a service without an AI key:

```sh
curl http://127.0.0.1:8000/api/v1/support-copilot/tickets/01a2a69a-2328-7800-aa51-afa712229ceb \
  -H "Authorization: Bearer $KEY"
```
```json
{"status": "review",
 "confidence": {"enough": true, "coverage": 0.292, "similarity": 0.732},
 "error": "AI drafting is not switched on for this service yet.",
 "passages": [{"title": "Bookings", "heading": "Late return",
   "text": "Tell the shop if you will be late. The first 30 minutes are free. After that we charge 6 euros for every started hour.", ...}, ...],
 "sentences": [], ...}
```

## Limits

- English only. Tickets in other languages usually end with a person, because no passage matches.
- Documents: UTF-8 Markdown or text, at most 500,000 characters and 1,000 sections each, 20 files and 5 MB per upload.
  No PDF, Word or web pages. Plans limit the passages: 500, 5,000 or 20,000.
- A `#` comment inside a code block counts as a heading. A heading without text below it is not searched.
- Tickets: 20,000 characters. Search by meaning reads the start of a ticket, up to 4,000 characters, and the model reads 8,000.
- The risk rules are short word lists in `src/products/support_copilot/data/escalation.json`. They miss other wordings and sometimes react to
  harmless ones: a stolen bicycle counts as a possible account takeover. Edit them for your company.
- Numbers written as words are not checked.
- An escalated ticket cannot be drafted again. Add the missing document and open the ticket once more.
- Changing a document removes the votes on its old passages.
- The number of tickets is not limited, and there is no connection to a helpdesk.

## Data and privacy

- Stored: documents, tickets, the passages and draft shown for each ticket, replies, votes, and who handled a ticket.
  Everybody in your organization sees all of it. Other customers see none.
- Sent to Anthropic for a draft: the ticket's subject, the first 8,000 characters of its text, and the five passages.
  Tickets that were escalated before drafting are not sent. Customers' names and addresses are not removed first.
- Data stays until you delete it. Deleting a ticket removes its draft, reply and votes. Deleting a document removes its
  passages, but tickets that showed them keep a copy. Backups keep deleted data for up to 14 days.


## Run it on your computer

Needs [uv](https://docs.astral.sh/uv/) and Docker or Podman.

```sh
uv sync
deploy/dev.sh up                                                        # database, Redis, migrations
uv run uvicorn --factory entrypoints.api:create --port 8000 --reload    # http://127.0.0.1:8000
uv run platform-worker                                                  # in a second terminal
```

Sign up on the page. Without a mail server, the link to confirm your address is printed in the worker's log.
Everything except the AI features works without a key. To switch them on, set `ANTHROPIC_API_KEY` for the worker.

## Put it online

```sh
deploy/setup.sh                 # asks for domain, email and AI settings; creates passwords
deploy/deploy.sh --monitoring   # builds, backs up, migrates and starts everything with HTTPS
```

One server with 2 CPUs and 4 GB memory is enough to start. [docs/OPERATIONS.md](docs/OPERATIONS.md) covers the first
deployment, updates and undoing them, backups and restore, and what to do when something is wrong.

## What it comes with

| Part | What it does |
|---|---|
| Accounts | Sign-up, email confirmation, password reset, teams with roles, API keys, history |
| Separate customers | Every query names the customer, and Postgres row-level security enforces it again |
| AI spending limits | Per customer and for the whole service, reserved before each call |
| Background jobs | A queue in Postgres, saved together with the change that needs it |
| Monitoring | Grafana dashboard, Prometheus, and warnings by email: errors, speed, jobs, AI cost, database, disk, backups |
| Backups | Every day, checked when they are made, with a tested restore script |
| Build | GitHub checks lint, types and all tests against real Postgres and Redis, then publishes the image |

## Code

```
src/
  products/support_copilot/
    domain/             rules and calculations, without any framework
    application/        use cases, and the interfaces they need
    infrastructure/     Postgres and other outside systems
    api/  web/          HTTP routes, pages
  foundation/           accounts, limits, jobs, AI access, in the same layers
  entrypoints/          API server, worker, operator's commands
migrations/  deploy/  tests/  docs/
```

- [API](docs/API.md): every route. A running service describes each field at `/docs`.
- [Architecture](docs/ARCHITECTURE.md): how the parts work together, and why.

```sh
uv run ruff check . && uv run mypy && uv run pytest -q -n 4    # needs deploy/dev.sh up
```

## Not included

- Payments. Plans exist and are enforced; an operator sets them with `platform-admin set-plan`.
- Terms of service and a privacy policy. You need both before you take customers. Customers' texts are sent to
  Anthropic for the AI features, so name it as a processor of their data.
- Two-factor sign-in, single sign-on, and running on more than one server without changes to `compose.yaml`.

This repository is generated from a larger one that shares the foundation between products.
