---
id: "U08"
title: Build — edit-and-rerun & delete a question
type: task
status: open
assignee: ""
blocked_by: ["U02", "U05"]
---

## Question

Implement the turn affordances per U02's locked spec + API contract:

- backend: the decided endpoints/repository methods on `ConversationsRepository`
  (flush-not-commit, `DomainError` for invariant violations, ownership scoping — a conversation
  owned by someone else must read as absent);
- frontend: edit affordance on a question turn → inline editor → re-run streams a fresh answer per
  the decided truncation/replace semantics; delete affordance with confirm (destructive); both
  keyboard-accessible and hover/tap discoverable per U01's placement;
- UI state reconciliation after mutation (messages list, conversation list titles, in-flight
  stream handling per spec);
- i18n for all new strings (all five locales).

Done when: human approves live (HITL) exercising edit-rerun and delete on a real conversation,
build + lint pass, backend behaviour checked against the ownership guard, Brave screenshots
attached.
