---
id: "006"
title: Time-to-first-token & context shaping
type: grilling
status: closed
assignee: kilwanitro
blocked_by: ["001", "004"]
---

## Resolution

Three structural changes, all provider-agnostic (they help local models as much as paid ones):

- **Context budget** (`SearchConfig.synthesis_max_chars_per_item = 2000`,
  `synthesis_max_total_chars = 14000`, ≈ 500 / 3,500 tokens): the evidence block sent to the
  synthesizer is now rendered by `_shape_evidence` in `routes.py` — each item clipped at a whitespace
  boundary with a trailing `…`, items that no longer fit listed as header-only `(omitted for length)`.
  Numbering is unchanged so citations stay valid; the **UI and stored citations keep the full text** —
  only the LLM input is shaped. Previously an expanded chunk could be several thousand chars and the
  block was uncapped, so this bounds the dominant, uncacheable input cost.
- **Expansion only where it matters** (`context_expansion_top_n = 10`): `_expand_context` used to run
  **one DB round-trip per fused row for every row** (often 30–60 queries) although only the top
  `max_results` are ever shown. It now expands the top-N only and fetches all neighbours in **one**
  batched query. Verified: 2 rows → 1 query; row beyond top-N untouched; boundary chunk (index −1)
  correctly not requested.
- **Overlap**: the source-type lookup (drives retriever planning) and the query embedding are now run
  concurrently in `SearchPipeline.search`; embedding is skipped entirely when the caller pins a
  non-vector tool list. Overlapping *synthesis* with rerank was rejected: the synthesizer needs the
  final ordered evidence, and streaming already starts on the first token.

**Measurement** (feeds 001): a `synthesis timings: ttft=… stream=… total=… evidence_items=…
evidence_chars=… answer_chars=…` line is logged per query; TTFT is measured from the start of the SSE
stream to the first token.

**Quality trade**: the defaults are deliberately conservative (2k chars per item keeps whole
paragraphs; 14k total fits 7 full items or 10 typical ones). Both are config knobs; tighten them
only against the baseline (001) with an answer-quality check.

## Question

Cut **perceived** latency on the streamed answer (synthesis already streams via SSE in `routes.py`).

Decide:
- **Context budget** — the token budget / top-N of reranked context actually sent to synthesis (fewer,
  higher-quality chunks = faster first token and fewer input tokens).
- **Overlap** — start streaming before full rerank completes, or overlap rerank with retrieval, vs the
  current sequential embed → retrieve → rerank → synthesize.
- **Quality trade** — how far context trimming can go before answer quality drops.

Judge TTFT + input tokens against baseline (001). Depends on the rerank posture (004), which fixes how
much reranked context exists to trim.
