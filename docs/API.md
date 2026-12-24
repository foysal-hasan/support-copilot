# API of Support copilot

Create a key on the account page and send it as `Authorization: Bearer <key>`. Errors have a `code` and a `message` that can be shown to people. A running service describes every field at `/docs`.

| Status | Meaning |
|---|---|
| 202 | Accepted; the result follows in the background |
| 401, 403 | Not signed in, or not allowed |
| 402 | A limit of the plan is reached |
| 404 | Not found, also for things of other customers |
| 409 | Somebody else changed it first |
| 422 | The input cannot be used; the message says why |
| 429 | Too many requests; `Retry-After` says how long to wait |

## Support copilot

| Route | What it does |
|---|---|
| `GET /api/v1/support-copilot/documents` | Documents, newest first, with the votes on their passages. |
| `POST /api/v1/support-copilot/documents` | Add a document. Each heading starts a new passage. Search by meaning follows in the background. |
| `POST /api/v1/support-copilot/documents/files` | Up to 20 UTF-8 Markdown or text files, 5 MB together. All are added, or none. |
| `POST /api/v1/support-copilot/documents/sample` | Documents of an invented company, to try the product with. |
| `GET /api/v1/support-copilot/documents/{document_id}` | The full text of a document. |
| `PUT /api/v1/support-copilot/documents/{document_id}` | Replace a document. Votes on its old passages are removed. |
| `DELETE /api/v1/support-copilot/documents/{document_id}` | Delete a document. Tickets that already showed its passages keep their copy. |
| `POST /api/v1/support-copilot/tickets` | Add a ticket. Answering runs in the background. Read the ticket until its status is no longer `working`. |
| `GET /api/v1/support-copilot/tickets` | Tickets, newest first, optionally with one status only. |
| `GET /api/v1/support-copilot/tickets/{ticket_id}` | The ticket with its passages, draft, reply and votes. |
| `DELETE /api/v1/support-copilot/tickets/{ticket_id}` | Delete the ticket, its draft, its reply and its votes. |
| `POST /api/v1/support-copilot/tickets/{ticket_id}/approve` | Save the final reply of a ticket in `review`. Nothing is sent to the customer. |
| `POST /api/v1/support-copilot/tickets/{ticket_id}/draft-again` | Search and draft again for a ticket in `review`, for example after changing a document. |
| `POST /api/v1/support-copilot/tickets/{ticket_id}/escalate` | Pass a ticket in `review` to somebody else, with a reason. |
| `POST /api/v1/support-copilot/tickets/{ticket_id}/resolve` | Close an `escalated` ticket with the reply that was given. |
| `PUT /api/v1/support-copilot/tickets/{ticket_id}/votes/{passage_id}` | Say whether a passage helped. Votes move it a little up or down for similar questions. |
| `GET /api/v1/support-copilot/stats` | Tickets by status, the 20 most common reasons for escalation, and votes. |

## Sign in

| Route | What it does |
|---|---|
| `POST /api/v1/auth/register` | Create an account and an organization. Always answers the same, also when the address is known. |
| `POST /api/v1/auth/verify` | Confirm an email address with the token from the message. |
| `POST /api/v1/auth/login` | Sign in and get the session cookie. |
| `POST /api/v1/auth/logout` | End this session. |
| `POST /api/v1/auth/request-reset` | Send a link for a new password, if the account exists. |
| `POST /api/v1/auth/reset` | Choose a new password with the token from the message. Ends every session. |
| `POST /api/v1/auth/accept-invitation` | Join an organization with the token from the invitation. |

## Account

| Route | What it does |
|---|---|
| `GET /api/v1/account/me` | Who is signed in, and for which organization. |
| `GET /api/v1/account/members` | The people in your organization. |
| `POST /api/v1/account/invitations` | Invite somebody by email. Needs the admin role. |
| `DELETE /api/v1/account/members/{user_id}` | Remove somebody from your organization. Needs the admin role. |
| `GET /api/v1/account/api-keys` | Your organization's API keys, without the keys themselves. |
| `POST /api/v1/account/api-keys` | Create a key for your own programs. It is shown only once. |
| `DELETE /api/v1/account/api-keys/{key_id}` | Make a key useless at once. |
| `GET /api/v1/account/ai-usage` | AI cost of your organization this month, and its limit. |
| `GET /api/v1/account/history` | The latest 100 changes to members, keys and plan. |
| `GET /api/v1/products` | The products of this service. |
