# Architecture

```
              internet
                 │ HTTPS
              Caddy ── certificates, size limit, retries during updates
                 │
   ┌─────────────┴─────────────┐        ┌──────────────────────────┐
   │ API (N processes)         │        │ Worker (N slots)         │
   │ accounts, product, pages  │        │ slow work, AI, email     │──► Claude, SMTP
   └──────┬─────────────┬──────┘        └────────────┬─────────────┘
          │             │                            │
        Redis        Postgres + pgvector ◄───────────┘
     rate limits     all data, job queue, AI budgets

   Prometheus ─► Alertmanager ─► email        Grafana ─► dashboard
```

## Layers

| Layer | Holds | May import |
|---|---|---|
| `domain` | Rules and calculations | Python, Pydantic |
| `application` | Use cases, and interfaces for what they need | `domain` |
| `infrastructure` | Postgres, Redis, Claude, SMTP | `application`, `domain` |
| `api` | HTTP routes and shapes | `application`, `domain` |

`src/products/support_copilot/module.py` and `src/foundation/services.py` connect the parts.
`tests/unit/test_architecture.py` fails when an import breaks these rules.

## Decisions

**A weak search ends with a person, not with a draft.** A fluent answer from the wrong passage costs more than a ticket
answered by hand. The limits were chosen so that no unanswerable example question passes, at the price of escalating
some that could be answered.

**Risk rules run before everything else.** They are plain word patterns, so anybody can read and change them, and a risky
ticket never reaches the model.

**The search by words is computed from the matching passages only.** They hold every count that BM25 needs, so there is
no separate search index that can disagree with the documents.

**Votes can only nudge.** Their total effect is smaller than the difference between a first place and no place in one
ranking, and they count only for similar questions. A few clicks cannot hide the right passage everywhere.

**Customers are separated twice.** Every query names the organization, and Postgres row-level security
enforces it again. The service connects as `app`, which cannot bypass the policies. A query that forgets
the organization returns no rows. Account tables are outside the policies, because sign-in has
to look a user up before the organization is known.

**The job queue is a Postgres table.** A change and the job that follows from it are saved in one transaction, so
a crash cannot lose one of them. Workers take jobs with `SKIP LOCKED` and hold them for ten minutes. A job can run
twice after a crash, so handlers must be safe to repeat: work carries a run number, and only the current run can
save a result.

**AI money is reserved before it is spent.** Each call reserves its highest possible cost against the
customer's plan and against a limit for the whole service, then settles at the real cost. Parallel calls
cannot pass a limit together. A call that was cut off counts at its reserved cost.

**Vector search is exact, inside one customer.** Plans limit passages per customer, so a scan is fast. An
approximate index shared by all customers could miss a small customer's passages.

**Cookies for people, keys for programs.** Sessions are random tokens in an HttpOnly cookie, stored only
as hashes, and writes must come from our own pages. API keys act as members and cannot manage the account.
