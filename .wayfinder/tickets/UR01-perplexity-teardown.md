---
id: "UR01"
title: Perplexity answer-page teardown
type: research
status: open
assignee: ""
blocked_by: []
---

## Question

Produce a concrete reference teardown of Perplexity's search/answer page so U01 prototypes against
facts, not memory. Cover:

- **Layout anatomy**: question placement, answer typography, spacing, max-width, what chrome is
  hidden while an answer streams.
- **Sources**: the chip/card row above the answer — what each chip shows (favicon, title, domain),
  when it appears relative to streaming, how it collapses.
- **Inline citations**: superscript style, hover/focus preview card contents and positioning,
  behaviour while text is still streaming.
- **Search steps**: the "Searching → Reading → Writing" progression — what's shown per step,
  expandability, timing feel.
- **Related follow-ups**: placement, count, phrasing style, refresh behaviour.
- **Edit & re-run / delete a turn**: exact affordances, where they live, what happens to the
  conversation when a question is edited (subsequent turns?) or deleted.
- **Streaming feel**: skeleton/shimmer states, cursor, scroll pinning behaviour.

Method: live `perplexity.ai` via headless Brave
(`executablePath: '/Applications/Brave Browser.app/Contents/MacOS/Brave Browser'`, `playwright`
resolvable from `frontend/`) if it works unauthenticated; otherwise high-trust secondary sources
(documented UI breakdowns, official help-center pages, video/article screenshots). Note which
observations are first-hand vs reported.

Findings → `.wayfinder/research/UR01-perplexity-teardown.md`, linked from here on resolution.
