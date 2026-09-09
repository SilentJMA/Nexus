---
id: "U06"
title: Build — sources chip row + inline citation hover previews
type: task
status: open
assignee: ""
blocked_by: ["U05", "UR02"]
---

## Question

Implement the inline sources experience per U01's direction and UR02's technique recommendation:

- sources chip row **above** each answer (source-type icon via existing `sourceTypeMeta`, name,
  domain), appearing as soon as the `evidence` SSE event lands — i.e. visible while the answer is
  still streaming; chips link out (`target=_blank`), numbered to match `[n]`;
- inline `[n]` superscripts in `MarkdownMessage` gain hover/focus preview cards (source name, type,
  snippet, open-link affordance) using UR02's chosen technique; touch fallback per UR02;
- streaming-safe: memoization so per-token re-renders don't rebuild popovers; the
  `linkifyCitations` rewrite stays correct while citations arrive before tokens;
- old collapsible `CitationPanel` below the answer removed or demoted per prototype;
- i18n for any new strings (all five locales), RTL-correct popover positioning.

Done when: human approves live (HITL) including a real streamed query, build + lint pass, Brave
screenshots (hover open state, mobile width) attached.
