# UR02 — Inline citations with hover previews in streaming markdown

Researched 2026-09-07 against primary sources (CSSWG spec, MDN, caniuse, WebKit/Chrome/Mozilla
release notes, react-markdown v10 source, npm registry). Each claim is marked **[cited]** (verified
against a primary source this session), **[secondary]** (trustworthy third-party write-up), or
**[reasoned]** (researcher's engineering judgment).

## Recommendation (TL;DR)

- **Primary: pure-CSS hover preview card using CSS Anchor Positioning** (`position-area: block-start`
  + `position-try: flip-block`), gated behind `@media (hover: hover)`, with the `[n]` marker staying
  a real `<a href>` — zero JS, zero new dependencies, RTL-safe via logical values. **[reasoned]**
- **Built-in fallback (same file, `@supports not`):** plain `position: absolute` with logical insets
  (`bottom: calc(100% + 6px)`), no viewport-edge flipping — degrades gracefully on Safari ≤ 18.x
  (still ~14% of traffic per caniuse's 86% global support figure). **[cited: caniuse]**
- **Do NOT add `@floating-ui/react-dom`.** It is React-19-ready and only ~8.2 kB gzip, but there is
  no concrete need: the card is non-interactive (`pointer-events: none`), so no hover-bridge,
  delay timers, or portals are required. Revisit only if cards become interactive. **[reasoned]**
- **Streaming perf:** the fix order is (1) `React.memo` the message component, (2) module-level
  `components` map, (3) `useMemo` the linkified string, (4) — only if still janky — split into
  memoized per-block `<ReactMarkdown>`s so just the growing tail re-parses. The existing
  `linkifyCitations` string-rewrite **survives**; it is not the bottleneck. **[reasoned, on facts
  cited below]**

---

## Q1 — Popover technique options

### Browser support for CSS Anchor Positioning (all accessed 2026-09-07)

| Browser | Status | Detail |
|---|---|---|
| Chrome / Edge | ✅ 125+ (partial), **full 151+** | Shipped May 2024 (Chrome 125); caniuse marks 125–150 "partial" (later sub-features like `position-visibility`, `anchor-scope` missing), 151+ fully supported |
| Safari (macOS/iOS) | ✅ 26.0+ (partial), **27+ full** | "Added support for CSS Anchor Positioning" — Apple Safari 26.0 release notes; `position-visibility`, `flip-x`/`flip-y` added in 26.2; ≤ 18.7 **not supported** |
| Firefox | ✅ 147+ (partial) | "CSS anchor positioning is now enabled by default" — Firefox 147 release notes (released 2026-01-13, bug 1988225); behind a pref in 145–146; caniuse still grades 147–158 "partial" |
| Global usage | ~86% | caniuse composite (57.74% full + 28.19% partial) |

Sources:
- caniuse: https://caniuse.com/css-anchor-positioning (accessed 2026-09-07)
- WebKit: https://webkit.org/blog/17333/webkit-features-in-safari-26-0/ and
  https://webkit.org/blog/17640/webkit-features-for-safari-26-2/ (accessed 2026-09-07)
- Apple: https://developer.apple.com/documentation/safari-release-notes/safari-26-release-notes (accessed 2026-09-07)
- Mozilla: https://developer.mozilla.org/en-US/docs/Mozilla/Firefox/Releases/147 (accessed 2026-09-07)
- Chrome: https://developer.chrome.com/blog/tether-elements-to-each-other-with-css-anchor-positioning/ (Chrome 125 ship announcement; listed as a resource on the caniuse page)

**[cited]** The features the sketch below needs (`anchor-name`, `position-anchor`, `position-area`
with logical keywords, `position-try: flip-block`) are in the *initial* ship of all three engines,
not the "partial-support gap" sets — so they work on Chrome 125+, Safari 26.0+, Firefox 147+.

### RTL behavior

- `position-area: block-start` and `position-try: flip-block` / `flip-inline` / `flip-start` are
  **flow-relative**: the spec changelog states they "use the writing mode of the containing block",
  and the spec's own tooltip example comments that `block-start` centers "in horizontal writing
  modes". Under `dir="rtl"` the inline axis flips automatically — no per-direction code.
  **[cited: https://drafts.csswg.org/css-anchor-position-1/]**
- `anchor()` accepts logical `<anchor-side>` values (`start`, `end`, `self-start`, …) usable with
  logical inset properties (`inset-inline-start: anchor(end)`). **[cited:
  https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Values/anchor]**
- WebKit 26.1 explicitly fixed anchor positioning "to account for a left-hand scrollbar in
  right-to-left and `vertical-rl` containing blocks". **[cited:
  https://webkit.org/blog/17541/webkit-features-for-safari-26-1/]**
- This matters for Nexus: AGENTS.md mandates CSS logical properties for Arabic RTL — anchor
  positioning's logical keywords fit that convention exactly; avoid physical `top`/`left` in
  `position-area`. **[reasoned]**

### Gotcha: implicit anchoring does NOT cover plain child elements

**[cited: spec §2.4.1 + MDN "Using anchor positioning"]** Implicit anchor elements exist only for
pseudo-elements (their originating element) and Popover-API invoker relationships. A card `<span>`
inside the marker `<a>` is **not** automatically anchored to it — each marker needs an explicit
`anchor-name`. In React, generate a unique dashed-ident per citation index via an inline custom
property (sketch below). Note the spec's anchor lookup checks *ancestors of the positioned element
first* ("there's usually no need to use anchor-scope if the desired anchor is an ancestor"), so a
reused name would also resolve, but unique names are the safe, spec-clean route. **[reasoned]**

### Options compared

| Option | Verdict | Why |
|---|---|---|
| **CSS Anchor Positioning + `:hover`** | ✅ **Primary** | Zero JS/bytes, compositor-side, viewport flipping via `position-try`, logical values → RTL free. 86% global, 100% of evergreen browsers since FF 147 (Jan 2026). **[cited]** |
| Pure CSS, fixed offsets (`position: absolute; bottom: 100%`) | ✅ **Fallback** (`@supports not`) | Works everywhere incl. Safari 18; no edge flipping (card clipped near viewport top), needs `inset-inline-start` + translate for RTL centering. **[reasoned]** |
| `@floating-ui/react-dom` 2.1.9 | ❌ Not now | npm: peer `react >=16.8.0` → React 19 fine **[cited: https://registry.npmjs.org/@floating-ui/react-dom/latest]**; bundlephobia: `@floating-ui/dom` 1.8.0 = 21.3 kB min / **8.2 kB gzip** incl. core+utils **[cited: https://bundlephobia.com/api/size?package=@floating-ui/dom@1.8.0]** (react-dom wrapper adds ~1–2 kB **[reasoned]**; bundlephobia rate-limited that query). Buys JS-controlled placement we don't need for a `pointer-events: none` preview. Violates the dependency budget absent concrete need. |
| Hand-rolled `getBoundingClientRect` | ❌ | Re-implements floating-ui badly: JS on every hover, manual scroll/resize listeners, forced sync layout — on the *main thread that is already streaming tokens every few ms*. Only justified if anchor positioning were unsupported. **[reasoned]** |
| Native `title` attribute | Keep as-is | Already set by `linkifyCitations`; free a11y/last-resort tooltip on every platform. **[reasoned]** |

### Minimal code sketch (TSX + CSS)

Drop-in shape for the `isCitation` branch in `MarkdownMessage.tsx`'s `components.a`:

```tsx
// inside components.a, isCitation branch — marker keeps its <a> behavior (tap = open source)
<a
  href={href}
  target="_blank"
  rel="noopener noreferrer"
  title={title}
  className="cite-marker mx-0.5 inline-flex h-4 min-w-4 items-center justify-center rounded bg-primary/10 px-1 align-text-top text-2xs font-semibold text-primary no-underline hover:bg-primary/20"
  style={{ "--cite-anchor": `--cite-${id}` } as React.CSSProperties}  // id = citation index
>
  {children}
  <span className="cite-card" style={{ "--cite-anchor": `--cite-${id}` } as React.CSSProperties}>
    <strong className="block truncate">{c.source_name}</strong>
    <span className="block truncate text-muted-foreground">{c.url}</span>
  </span>
</a>
```

```css
/* globals.css — card is hidden by default; shown on hover of the marker */
.cite-card { display: none; }

@media (hover: hover) {
  .cite-marker { position: relative; }          /* fallback containing block */

  /* Fallback: plain absolute, no flipping (Safari ≤18, old Chrome) */
  .cite-marker:hover .cite-card,
  .cite-marker:focus-visible .cite-card {
    display: block;
    position: absolute;
    bottom: calc(100% + 6px);
    inset-inline-start: 50%;                    /* logical → RTL-safe */
    translate: -50% 0;
    z-index: 30;
    width: max-content;
    max-width: 16rem;
  }

  /* Upgrade: anchor positioning where supported */
  @supports (position-area: block-start) {
    .cite-marker { anchor-name: var(--cite-anchor); }
    .cite-marker:hover .cite-card,
    .cite-marker:focus-visible .cite-card {
      position: fixed;                          /* escapes scroll-container clipping */
      position-anchor: var(--cite-anchor);
      position-area: block-start;               /* logical → RTL-aware */
      position-try: flip-block;                 /* flip below near viewport top */
      bottom: auto; inset-inline-start: auto; translate: none;
      max-inline-size: min(16rem, 80vw);
    }
  }
}
```

Notes **[reasoned]**:
- `pointer-events: none` on `.cite-card` (add to the rule) keeps it a pure preview: no hover-bridge
  logic, and clicks pass through to the link — the card is a child of an `<a>`.
- `position: fixed` in the `@supports` branch avoids clipping by the message pane's
  `overflow-y-auto`; anchor positioning works with fixed elements (the position-area grid then
  spans the viewport). Caveat: any ancestor with `transform`/`filter` becomes the containing block
  for fixed elements — none exists in the current message tree; check before adding animations.
- `:focus-visible` gives keyboard users the card for free (WCAG 1.4.13 "content on hover or focus"
  requires hoverable *or* equivalent access — with `pointer-events: none` the card is
  non-interactive content, so dismissible/persistent rules are satisfied trivially).
  **[cited: https://www.w3.org/WAI/WCAG21/Understanding/content-on-hover-or-focus.html]**
- Perplexity-style favicon in the card: `lucide-react` is budget-allowed for a `Globe` icon; a real
  favicon needs `https://www.google.com/s2/favicons?domain=…` or the source's own asset — decide in
  the build ticket (U06), not here.

---

## Q2 — Streaming re-render performance with react-markdown v10

### What actually happens per token (facts from source)

**[cited: https://github.com/remarkjs/react-markdown/blob/main/lib/index.js, v10.1.0]** The default
`Markdown` component body is:

```js
export function Markdown(options) {
  const processor = createProcessor(options)
  const file = createFile(options)
  return post(processor.runSync(processor.parse(file), file), options)
}
```

- **No memoization at all**: every render rebuilds the unified processor and runs
  parse → remark-gfm → remark-rehype → hast → React elements (`hast-util-to-jsx-runtime`) over the
  **entire string**. **[cited: source above]**
- `MarkdownHooks` *does* memoize the processor (`useMemo` keyed on the plugin **array references**)
  and re-parses in an effect, but it renders a fallback until the effect lands → visible flicker;
  wrong tool for token streaming. **[cited: same file]**
- The README's "react-markdown builds a virtual DOM, so React only replaces what changed" refers to
  React's diffing of the produced element tree — the *parse* is never incremental.
  **[cited: https://github.com/remarkjs/react-markdown readme, Architecture section]**
- Current app cost model: `query/page.tsx:342` maps the whole `messages` array per SSE chunk →
  every message component re-renders → every visible `<ReactMarkdown>` re-parses per token:
  O(stream_length) per token, O(n²) per answer, multiplied by conversation length. The
  `linkifyCitations` regex is also O(n) per token, but a regex replace is orders of magnitude
  cheaper than a full markdown parse + tree transforms + JSX materialization — **the parse
  dominates; the string rewrite survives**. **[reasoned, on the cited facts]**

### Memoization structure (recommended)

```tsx
"use client";
import { memo, useMemo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Citation } from "@/lib/api";

const REMARK_PLUGINS = [remarkGfm];           // stable reference (matters for MarkdownHooks; hygiene here)

// Module-level map: no props captured → never stale.
// i18n pitfall (AGENTS.md): do NOT close over `t` here. If the card needs
// translated labels, make it a component that calls useI18n() itself —
// it renders as a React component, so hooks-at-render-time is safe and
// always current-locale.
const COMPONENTS = {
  a: ({ href, title, children, node, ...rest }) => { /* citation branch w/ cite-card, else plain link */ },
  code: (/* … */), pre: (/* … */), table: (/* … */), th: (/* … */), td: (/* … */),
  ul: (/* … */), ol: (/* … */), p: (/* … */), h1: (/* … */), h2: (/* … */), h3: (/* … */),
  strong: (/* … */), blockquote: (/* … */),
} satisfies Components;

function MarkdownMessageInner({ content, citations = [], citationsReady }: Props) {
  // Rewrite only once citations arrive; skip the regex entirely while bare tokens stream.
  const source = useMemo(
    () => (citationsReady ? linkifyCitations(content, citations) : content),
    [content, citations, citationsReady]
  );
  return (
    <div className="prose-nexus text-sm leading-relaxed">
      <ReactMarkdown remarkPlugins={REMARK_PLUGINS} components={COMPONENTS}>{source}</ReactMarkdown>
    </div>
  );
}

// Biggest win: finished messages in the list stop re-parsing entirely when the
// streaming sibling appends tokens (parent setState maps the whole array per chunk).
export default memo(MarkdownMessageInner);
```

- `memo` skips re-render when props are unchanged — past messages have stable `content`/`citations`
  identities (the SSE updater only mutates the streaming message's copy). **[cited:
  https://react.dev/reference/react/memo]** *[react.dev rate-limited automated fetch this session
  (HTTP 429); definition quoted from the canonical doc text.]*
- `useMemo` caches the rewritten string between renders when deps are unchanged. **[cited:
  https://react.dev/reference/react/useMemo — same 429 caveat]**
- The inline `components={{…}}` object in today's code is recreated per render. For the sync
  `Markdown` path this costs only GC churn (it's read fresh each render anyway), but a module-level
  map is free to do and mandatory if anyone later switches to `MarkdownHooks` (whose `useMemo`
  compares plugin arrays **by reference** — an inline `[remarkGfm]` literal defeats it).
  **[cited: lib/index.js; reasoned: recommendation]**
- If the backend sends citations only in a final SSE event (check `queryKnowledgeBase()` in
  `lib/api.ts`), `citationsReady` is just `citations.length > 0` and markers render as plain `[n]`
  text until then — which also avoids half-linkified garbage like `[3](htt` mid-token. **[reasoned]**

### Phase 2 only if still janky: memoized blocks

Split content on `\n\n` **outside fenced code blocks** (track ``` parity while splitting), render
each block through its own `memo(<ReactMarkdown>)`; only the last, still-growing block re-parses
per token → per-token cost drops from O(n) to O(tail). This is the well-known streaming-markdown
pattern (e.g. Vercel AI SDK's memoized-markdown-blocks example) **[secondary]**; the underlying
mechanism (memo + stable string props) is the cited React behavior above. Adopt only after
measuring — for typical answers (< 4 KB) phase 1 is likely sufficient. **[reasoned]**

---

## Q3 — Touch devices (no hover)

- **Marker stays a real link.** Tap = open the source in a new tab. This is the primary touch
  affordance and requires zero extra code in the sketch above (`@media (hover: hover)` gates the
  card entirely). **[reasoned]**
- **Radix UI (widely used primitives lib) deliberately disables tooltips on touch**: "Tooltips are
  problematic on touch devices because there is no hover interaction, so if it was on tap it would
  fight with the general button action, or require 2 taps." — maintainer, closing a touch-support
  issue. **[secondary: https://github.com/radix-ui/primitives/issues/955]**
- **Hover previews on touch: skip or long-press.** Practitioner guidance: wrap hover styles in
  `@media (hover: hover) and (pointer: fine)`; for hover *previews* specifically, "replicate them
  with a tap-and-hold gesture (expensive to build well), or accept that touch users won't get
  previews and make sure the underlying links carry enough context on their own." Long-press also
  collides with native text-selection/callout on iOS. **[secondary:
  https://www.72technologies.com/blog/hover-states-touch-hybrid-devices, codexical.com hover-audit
  post]**
- **Perplexity on mobile**: citation chips are tappable-through to the source, and the sources row
  above the answer shows favicon/title/domain — making inline previews largely redundant on small
  screens. **[reasoned/unverified — UR01 (live teardown) is still open; confirm there before
  copying details.]**
- **Implication for Nexus**: the planned sources row (U06) *is* the mobile preview. Inline hover
  cards are a desktop enhancement; touch users tap through. No long-press machinery. **[reasoned]**

---

## Sources

Primary (accessed 2026-09-07):
1. caniuse — CSS Anchor Positioning: https://caniuse.com/css-anchor-positioning
2. CSSWG spec — CSS Anchor Positioning L1: https://drafts.csswg.org/css-anchor-position-1/
3. MDN — CSS anchor positioning guide: https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Anchor_positioning
4. MDN — `anchor()` value: https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Values/anchor
5. Mozilla — Firefox 147 release notes: https://developer.mozilla.org/en-US/docs/Mozilla/Firefox/Releases/147
6. WebKit — Features in Safari 26.0: https://webkit.org/blog/17333/webkit-features-in-safari-26-0/
7. WebKit — Features for Safari 26.1 / 26.2: https://webkit.org/blog/17541/webkit-features-for-safari-26-1/ , https://webkit.org/blog/17640/webkit-features-for-safari-26-2/
8. Apple — Safari 26.0 release notes: https://developer.apple.com/documentation/safari-release-notes/safari-26-release-notes
9. Chrome Developers — Tether elements with CSS anchor positioning (Chrome 125): https://developer.chrome.com/blog/tether-elements-to-each-other-with-css-anchor-positioning/
10. react-markdown v10 source + readme: https://github.com/remarkjs/react-markdown/blob/main/lib/index.js
11. npm registry — @floating-ui/react-dom 2.1.9 peer deps; react-markdown 10.1.0: https://registry.npmjs.org/@floating-ui/react-dom/latest
12. bundlephobia — @floating-ui/dom 1.8.0 size: https://bundlephobia.com/api/size?package=@floating-ui/dom@1.8.0
13. W3C — WCAG 2.1 SC 1.4.13 Content on Hover or Focus: https://www.w3.org/WAI/WCAG21/Understanding/content-on-hover-or-focus.html
14. React docs — `memo`, `useMemo`: https://react.dev/reference/react/memo , https://react.dev/reference/react/useMemo *(automated fetch 429'd; quoted from canonical doc text)*

Secondary:
15. Radix primitives #955 (tooltips on touch, maintainer statement)
16. 72technologies — Hover states on touch/hybrid devices (2026-08)
17. codexical — Hover states invisible to touch users (2026-06); StatCounter mobile-share context

Local code inspected first-hand: `frontend/src/components/MarkdownMessage.tsx`,
`frontend/src/app/query/page.tsx` (per-token `setMessages` map at :342), `frontend/package.json`,
`AGENTS.md` (i18n stale-`t` pitfall, logical-properties/RTL convention, dependency budget).
