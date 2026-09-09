---
id: "UR02"
title: Inline citations with hover previews in streaming markdown
type: research
status: closed
assignee: kilwanitro
blocked_by: []
---

## Resolution

Findings: [research/UR02-citation-hover-streaming.md](../research/UR02-citation-hover-streaming.md).

- **Popover**: pure-CSS hover card via **CSS Anchor Positioning** (`position-area: block-start` +
  `position-try: flip-block`), gated by `@media (hover: hover)`; `@supports not` fallback to plain
  absolute positioning with logical insets. No JS, no new dependency — floating-ui rejected
  (React-19-ready, ~8.2 kB gzip, but no concrete need for a `pointer-events: none` preview).
- **Support (verified 2026-09-07)**: Chrome/Edge 125+ (full 151+), Safari 26.0+ (full 27; ≤18.7
  none), Firefox 147+ (default since 2026-01-13); ~86% global per caniuse. Logical keywords
  (`block-start`, `flip-inline`) are writing-mode-relative → Arabic RTL works free, per spec + MDN.
- **Gotcha**: implicit anchoring covers only pseudo-elements/popover invokers — each `[n]` marker
  needs an explicit `anchor-name`, injected as a per-index CSS custom property (sketch in findings).
- **Streaming perf**: react-markdown v10's sync component has **zero memoization** — full
  parse→rehype→JSX of the whole string every render (cited from `lib/index.js`). Fix order:
  `React.memo` the message component (past messages currently re-parse on every SSE token because
  `query/page.tsx:342` maps the whole array), module-level `components` map, `useMemo` the linkified
  string. `linkifyCitations` survives — regex is cheap next to the parse; skip it until citations
  arrive to avoid half-linkified `[3](htt` tokens.
- **i18n**: keep the components map static (no captured `t`); a card needing translations calls
  `useI18n()` inside its own component at render time — avoids the AGENTS.md stale-closure pitfall.
- **Phase 2 (only if measured janky)**: fence-aware `\n\n` block split, each block through its own
  memoized `<ReactMarkdown>` so only the growing tail re-parses (O(n²)→O(n) per stream).
- **Touch**: no hover — marker stays a real `<a>` (tap opens source); the sources row (U06) is the
  mobile preview. Radix disables touch tooltips by design (tap fights the primary action / 2-tap);
  long-press rejected (iOS text-selection collision, build cost). Perplexity-mobile details marked
  unverified pending UR01.

## Question

How should `[n]` citation markers render hover/tap preview cards inside **streaming** react-markdown
output without wrecking re-render performance? Establish:

- Technique options for the popover itself: pure CSS (`:hover` + `anchor` positioning /
  `position-anchor`), CSS-only with fixed offsets, vs `@floating-ui/react-dom` vs hand-rolled
  absolute positioning. Note browser support for CSS anchor positioning (must work in current
  Chrome/Safari/Firefox — and degrade for RTL).
- How to keep `ReactMarkdown` re-renders cheap while tokens append every few ms: memoization
  boundaries, `components` object stability, whether the existing `linkifyCitations` string-rewrite
  approach survives (it re-runs over the whole string per token).
- Touch devices: hover doesn't exist — what's the standard pattern (tap opens source, long-press
  previews, or a sources row that makes previews redundant on mobile)?
- Dependency recommendation consistent with the map's budget (`lucide-react` allowed; new libs only
  with a concrete need).

Deliverable: a recommendation with a minimal code sketch for the chosen popover technique, plus the
memoization structure for the streaming message component.

Findings → `.wayfinder/research/UR02-citation-hover-streaming.md`, linked from here on resolution.
