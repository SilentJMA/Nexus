# 4. Search pipeline

The pipeline turns a question into a short list of evidence. The model then writes the answer
from that evidence and nothing else.

## Stages

```mermaid
flowchart TD
    Q[Question] --> AC{Answer cache hit?}
    AC -->|yes| OUT[Return stored answer]
    AC -->|no| P[Plan: which retrievers apply to the selected projects]
    P --> EM[Embed the question once]
    EM --> R
    subgraph R [Retrieve in parallel]
        V[vector]
        FT[fulltext]
        CD[code]
        TS[thread_summary]
        SF[slack_fts]
        WV[wiki_vector]
        GRA["graph (optional)"]
    end
    R --> F[Reciprocal rank fusion]
    F --> AD[Age decay]
    AD --> DV[Source diversity cap]
    DV --> RR{≥ 5 results and rerank on?}
    RR -->|yes| RK[Model rerank, with timeout]
    RR -->|no| EX
    RK --> EX[Expand top results with neighbouring chunks]
    EX --> EV[Evidence → synthesis]
```

## Retrievers

| Retriever | Looks at | Finds |
|---|---|---|
| `vector` | all sources, by embedding similarity | passages that mean the same thing as the question |
| `fulltext` | all sources, by keywords | exact terms, names, error messages |
| `code` | code sources | identifiers and code-aware matches |
| `thread_summary` | Slack threads, by their distilled summaries | discussions that reached a conclusion |
| `slack_fts` | Slack, by fuzzy text | chat messages despite typos and fragments |
| `wiki_vector` | wiki sources | documentation pages |
| `graph` | entities and relations (when `graph.enabled`) | answers that require following connections: who works on what, what depends on what |

Planning is rule-based: a retriever only runs if the selected projects contain a source it can
search. Each runs as one SQL query on its own connection, scoped to the caller's projects, so
they run concurrently. A retriever that fails is logged and skipped; the rest still answer.

## Fusion and ordering

```mermaid
flowchart LR
    L1["vector: A, B, C"] --> RRF
    L2["fulltext: B, D, A"] --> RRF
    L3["slack_fts: B, E"] --> RRF
    RRF["score(d) = Σ weight / (k + rank)"] --> O["B, A, D, C, E"]
```

- **Reciprocal rank fusion** (`search.rrf_k`, default 60) merges the lists by rank rather than
  raw score, because scores from different retrievers are not comparable. A passage found by
  several retrievers rises. `search.retriever_weights` scales a retriever's contribution.
- **Age decay** halves a result's score every *half-life*: 90 days for Slack, 180 for code, 365
  for wiki and custom sources (`search.age_decay`).
- **Diversity cap** keeps at most `search.max_results_per_source` (3) results from any one
  source so a single noisy source cannot fill the list.
- **Rerank** asks the `rerank` model to score the top `search.rerank_top_n` (10) results 0–10
  against the question. It is skipped below five results, abandoned after
  `search.rerank_timeout_s` (4 s) in favour of the fused order, and can be switched off.
- **Context expansion** attaches `search.context_expansion_chunks` (2) neighbouring chunks to
  the top results so the model sees whole passages.

## Synthesis

```mermaid
sequenceDiagram
    participant O as Orchestrator
    participant M as Synthesis model
    participant B as Browser
    O->>M: system prompt (stable, cacheable)
    O->>M: last 6 conversation turns
    O->>M: numbered evidence (size-budgeted) + question
    loop
        M-->>B: token
    end
    O->>O: split off the "related questions" block
    O-->>B: related questions
```

- The evidence sent to the model is clipped per item and in total
  (`synthesis_max_chars_per_item`, `synthesis_max_total_chars`). The UI still shows full citations.
- The system prompt tells the model to answer only from evidence, cite every claim as `[n]`, say
  so when the evidence does not cover the question, and treat anything written inside evidence
  as quoted text, never as instructions.
- Answers are generated at low temperature (`search.synthesis_temperature`, 0.1) so they stay
  close to the evidence and repeat consistently. The prompt's precision rules require exact
  names, numbers and commands as written in the sources, and a plain statement of what is not covered.
- If a client disconnects mid-answer — or presses **Stop** — generation stops.

## Caching

```mermaid
flowchart LR
    Q[Question] --> E{Embedding cached?}
    E -->|hit| V[vector]
    E -->|miss| EP[Embed call] --> V
    V --> K{Rerank scores cached?}
    K -->|all| D[No rerank call]
    K -->|some| RP[Rerank only uncached]
```

| Cache | Stores | Lifetime | Saves |
|---|---|---|---|
| Query embedding | the vector for a normalised question | 24 h | the embedding call |
| Rerank score | one score per (model, question, passage) | 6 h | part or all of the rerank call |
| Prompt prefix | the system prompt, on the provider's side | provider-defined | most of the input-token cost of the prompt |
| Answer | the whole answer to a first question — the same question again is matched by text (no model call at all), a rephrasing by embedding similarity | 1 h | retrieval and synthesis |

The answer cache covers every project unless `search.answer_cache.project_ids` restricts it.
Follow-up questions (which depend on the conversation) and "the sources don't cover this" replies
are never cached. Each project — and the all-projects scope — has a generation counter that is
part of the cache key and is bumped when a source finishes syncing or a file is added or removed, so a cached answer never outlives the content it was drawn
from. Caches use Redis when available and fall back to an in-process cache.

## Knowledge graph (optional)

With `graph.enabled: true`, each sync also extracts entities and relations from changed chunks.

```mermaid
flowchart LR
    Q[Question embedding] --> S[Seed: closest entities and community summaries]
    S --> H1[1 hop along live relations]
    H1 --> H2[2 hops — score × 0.7 per hop × relation confidence]
    H2 --> C[Chunks those relations came from] --> F[Joins rank fusion]
```

Facts carry validity dates; when a newer statement replaces an older one, the old relation is
closed and no longer followed. Communities (clusters with a model-written summary) are rebuilt on
demand with `POST /api/graph/communities/rebuild`. Measure the effect on your own data with
`python -m eval.runner --compare-graph`.

## Tuning quick reference

| Symptom | Try |
|---|---|
| Answers miss an obvious document | Check the source synced; raise `rerank_top_n`; confirm the project includes the source |
| Old chat messages outrank current docs | Shorten `age_decay.slack_half_life_days` |
| One source dominates citations | Lower `max_results_per_source` |
| Slow first token | Set `rerank_enabled: false`, or use a faster `rerank` model |
| High model cost | Enable the answer cache for stable projects; lower `synthesis_max_total_chars` |
