---
label: wayfinder:map
title: Perplexity-class query chat UI — redesign /query in place
---

# Perplexity-class query chat UI — redesign /query in place

## Destination

The `/query` page **redesigned and implemented in place** to a Perplexity-class experience:
answer-first layout (no bubbles), sources chip row above each answer, inline `[n]` citations with
hover preview cards, visible search steps, related follow-up chips, and **edit-and-rerun / delete a
question**. Judged done when the human signs off on the live page at `localhost:3000/query`
(light + dark, desktop + mobile), `next build` + lint pass, and every new string lives in all five
locales. **This map carries execution** (Notes override): build tickets are part of the route, not a
handoff.

## Notes

- **Domain**: `frontend/src/app/query/page.tsx` (509 lines, chat orchestration + SSE parsing) and its
  components (`SearchBar`, `CitationPanel`, `MarkdownMessage`, `ConversationList`,
  `MultiProjectSelector`); backend `app/api/routes.py` (SSE `conversation`/`token`/`evidence`/
  `status`/`error` events) and `app/search/pipeline.py` where a trait needs it.
- **Execution override**: build tickets (`wayfinder:task`) implement in place; every visual ticket is
  HITL — the human reviews `localhost:3000/query` before it closes.
- **Agent-side visual check**: no Chrome on this machine, but **Brave** works headless —
  `chromium.launch({ executablePath: '/Applications/Brave Browser.app/Contents/MacOS/Brave Browser' })`
  via the `playwright` package in `frontend/` (screenshot recipe proven during charting).
- **Skills**: `/prototype` for U01; `/grilling` + `/domain-modeling` for decision tickets;
  `/research` for research tickets.
- **Standing preferences** (settled while charting):
  - Keep the history sidebar; **remove the right-side citation panel** — sources live inline.
  - One prototype (U01) for layout/visual direction, then straight to production.
  - Related follow-ups: prefer **appending to the existing synthesis call** (one round-trip,
    cache-eligible prefix from the caching effort untouched) over a second LLM call.
  - New dependency budget: `lucide-react` allowed; animations CSS-first, a motion lib only if a
    specific effect demands it.
  - Backend changes allowed where a trait requires them (search steps, follow-ups, message
    edit/delete).
  - i18n per AGENTS.md: every string through `t()`, keys added to all five `locales/*.ts`, CSS
    logical properties only (Arabic RTL).
  - Verification per build ticket: `npm run build` + `npm run lint` in `frontend/`, plus a Brave
    screenshot self-check before handing to the human.

## Decisions so far

<!-- one line per closed ticket -->

## Not yet specified

- **Empty state / suggestion prompts refresh** — what the landing looks like once the answer layout
  is decided; hangs off U01's outcome.
- **Mobile layout details** — how sources, steps, and hover previews degrade on small screens
  (hover doesn't exist on touch); hangs off U01/U05.
- **Long-conversation performance** — whether streaming re-renders + hover previews over many
  messages need memoization/virtualization; only specifiable after U06 lands and real conversations
  are exercised.
- **Conversation title after edit** — whether editing the first question re-titles the conversation;
  surfaces from U02 but may need its own decision.

## Out of scope

- **Perplexity traits not adopted**: focus modes, Pro-search style multi-round clarification,
  share links, per-answer "rewrite", export, voice input — ruled out at charting (destination is the
  five adopted traits + edit/delete + craft polish).
- **Global chrome** — Header, Sidebar, and all pages other than `/query` stay as they are.
- **New analytics/telemetry for UI interactions** — not part of the UX destination.
- **Keyboard-first ⌘K palette** — raised at charting, explicitly declined.
