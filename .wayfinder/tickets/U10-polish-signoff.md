---
id: "U10"
title: Craft polish pass & final sign-off
type: task
status: open
assignee: ""
blocked_by: ["U06", "U07", "U08", "U09"]
---

## Question

Close the gap between "all traits implemented" and "best in class":

- resolve the graduated fog: empty-state refresh, mobile degradations (touch vs hover, steps and
  sources on small screens), long-conversation streaming performance (memoization/virtualization if
  measured re-render cost says so), conversation-title-after-edit if U02 re-fogged it;
- motion & streaming feel pass: scroll pinning, cursor, shimmer/skeleton states, transitions —
  CSS-first, respects `prefers-reduced-motion`;
- consistency audit: light + dark, all five locales incl. Arabic RTL, keyboard focus rings,
  `text-2sm`/`text-2xs` scale adherence;
- regression sweep: history sidebar, project scoping, error states + retry, deep links
  (`?q=`, `?c=`), copy button.

Done when: the human signs off the live page as the destination states (light+dark, desktop+mobile)
and `npm run build` + `npm run lint` pass; map status updated — this is the last ticket.
