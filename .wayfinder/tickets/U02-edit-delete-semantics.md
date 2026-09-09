---
id: "U02"
title: Edit-and-rerun & delete semantics for conversation turns
type: grilling
status: open
assignee: ""
blocked_by: []
---

## Question

Decide what **edit question → re-run** and **delete question** actually mean against the persisted
conversation model (`conversations` + `conversation_messages`, `ConversationsRepository`):

- **Edit & re-run**: does editing a question truncate every later turn, or branch/replace just that
  Q+A pair? What does the backend need — a message-update endpoint, a delete-from-point, or is
  edit-rerun = delete-this-and-later + fresh `POST /api/query`? What happens to the streaming answer
  already in flight?
- **Delete**: delete a single Q+A pair, or the question and everything after it? Hard delete or
  tombstone? What does `ConversationsRepository` already support (fact-find in-session: current
  endpoints are conversation-level GET/PATCH/DELETE only)?
- **Side effects**: conversation title after editing/deleting the first question (fog item — resolve
  or re-fog); `selectedCitations`/UI state reconciliation; audit-log rows.
- **API surface**: exact new/changed endpoints + payload shapes, repository methods (flush-not-
  commit, `DomainError` conventions per AGENTS.md).

Output: a locked interaction spec + API contract that U08 implements. Use `/grilling` +
`/domain-modeling`; read the backend conversation code first — facts are the agent's job.
