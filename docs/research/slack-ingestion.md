# Slack Ingestion & Distillation Pipeline -- Research

Last updated: 2026-08-31

---

## 1. Slack Socket Mode API

### 1.1 What Socket Mode Is

Socket Mode lets a Slack app receive events over a **WebSocket** instead of exposing
a public HTTP endpoint. The app calls `apps.connections.open` with an **app-level
token** (prefix `xapp-`) to obtain a one-time `wss://` URL, then connects.

Key properties:

| Property | Detail |
|---|---|
| Transport | WebSocket (`wss://wss.slack.com/link/?ticket=...`) |
| Auth | App-level token (`xapp-`), not bot token |
| Max concurrent connections | **10** per app |
| Connection lifetime | Rotates every few hours (see `approximate_connection_time` in `hello`) |
| Public endpoint required | No |
| Event validation required | No (connection is pre-authenticated) |

### 1.2 Connection Lifecycle

1. **`apps.connections.open`** -- returns a `wss://` URL (runtime-generated, not
   static). Rate-limited to **~1 request per minute** with some burst tolerance.
2. **WebSocket connect** -- standard upgrade handshake.
3. **`hello` message** -- first frame from Slack. Contains:
   - `num_connections` (how many sockets your app has open)
   - `approximate_connection_time` (seconds until Slack refreshes this connection)
   - `connection_info.app_id`
4. **Steady state** -- Slack pushes event envelopes; app acknowledges each one.
5. **Disconnect** -- Slack sends a `disconnect` frame with a `reason` field:
   - `"warning"` -- ~10 seconds before disconnect (graceful)
   - `"refresh_requested"` -- routine rotation; reconnect immediately
   - `"link_disabled"` -- Socket Mode was toggled off in app config

### 1.3 Reconnection Patterns

- Expect a forced disconnect every few hours. The SDK clients handle this
  transparently.
- On `refresh_requested`, call `apps.connections.open` again to get a new URL,
  connect, then close the old socket.
- If you hit rate limits on `apps.connections.open`, wait for the `Retry-After`
  header window to pass -- you cannot reconnect until then.
- For testing, append `&debug_reconnects=true` to the WSS URL to shorten the
  connection lifetime from ~3600s to **360s**.

**Recommended pattern**: maintain 2 connections. When connection A receives
`"warning"`, open connection B, wait for B's `hello`, then let A close. This
gives zero-downtime rotation.

### 1.4 Event Types Delivered via Socket Mode

All event types that the Events API supports can be received over Socket Mode:

- **Events API events**: `message`, `reaction_added`, `reaction_removed`,
  `member_joined_channel`, `app_mention`, etc.
- **Slash commands**
- **Block Kit interactions** (button clicks, menu selections)
- **View submissions** (modal form data)
- **Options load requests** (dynamic menus)

Each envelope includes `accepts_response_payload: true|false` indicating whether
you can send a response payload in your ack.

### 1.5 Envelope Format and Acknowledgment

Every payload arrives wrapped in an envelope:

```json
{
  "envelope_id": "dbdd0ef3-1543-4f94-bfb5-8f3e5c10c8a5",
  "payload": { ... },
  "type": "events_api",
  "accepts_response_payload": false,
  "retry_attempt": 0,
  "retry_reason": ""
}
```

**Acknowledge within 3 seconds** by sending back:

```json
{ "envelope_id": "dbdd0ef3-1543-4f94-bfb5-8f3e5c10c8a5" }
```

Optionally include a `"payload"` key in the ack if `accepts_response_payload`
is true (used for slash command responses, interactive messages).

### 1.6 Event Deduplication

- If ack is not received within **3 seconds**, Slack retries up to **3 more
  times** at roughly **1-minute intervals**.
- Each retry carries the same `envelope_id` but increments `retry_attempt`.
- **Deduplication key**: use the inner `event_id` (stable across retries), not
  `envelope_id` (unique per delivery attempt).

```
Recommended: store event_id in Redis/DB on first processing, skip on re-delivery.
```

- Socket Mode connections are pre-authenticated, so no request-signing
  verification is needed (unlike HTTP Events API which requires checking
  `X-Slack-Signature`).

---

## 2. Slack Web API: `conversations.replies`

### 2.1 Purpose

Fetches all messages in a thread given the parent message's `ts` (timestamp ID)
and the `channel` ID. This is the call used to re-fetch full threads on every
message event.

### 2.2 Parameters

| Parameter | Required | Description |
|---|---|---|
| `token` | Yes | Bot token with history scope |
| `channel` | Yes | Channel ID containing the thread |
| `ts` | Yes | Parent message timestamp |
| `cursor` | No | Pagination cursor from previous response |
| `limit` | No | Max items per page (default 1000; **15 for new non-Marketplace apps**) |
| `oldest` | No | Only messages after this Unix timestamp |
| `latest` | No | Only messages before this Unix timestamp |
| `inclusive` | No | Include boundary timestamps |
| `include_all_metadata` | No | Return all message metadata |

### 2.3 Response Shape

```json
{
  "ok": true,
  "messages": [
    {
      "type": "message",
      "user": "U1234",
      "text": "...",
      "ts": "1234567890.123456",
      "thread_ts": "1234567890.123456",
      "reply_count": 5,
      "reply_users_count": 3
    }
  ],
  "has_more": true,
  "response_metadata": {
    "next_cursor": "bmV4dF90czoxNjI..."
  }
}
```

### 2.4 Rate Limits

| App classification | Tier | Requests/min | Max `limit` param |
|---|---|---|---|
| Marketplace apps | Tier 3 | ~50/min | 1000 |
| Internal (customer-built) apps | Tier 3 | ~50/min | 1000 |
| Non-Marketplace commercial (new, as of 2025-05-29) | Restricted | **1/min** | **15** |
| Non-Marketplace commercial (existing, as of 2026-03-03) | Restricted | **1/min** | **15** |

**Implication**: for a knowledge-base bot built as an internal app, Tier 3
applies -- **50 requests per minute** is workable. If distributing commercially
outside the Marketplace, the 1/min restriction is a hard blocker; publish to the
Marketplace or register as an internal app.

Rate limits are per-method, per-workspace. Exceeding returns HTTP 429 with a
`Retry-After` header (seconds).

### 2.5 Pagination Strategy

For threads with >1000 messages (rare but possible):
1. First call: no cursor, `limit=200` (recommended max).
2. If `has_more` is true, use `response_metadata.next_cursor` as `cursor`.
3. Repeat until `has_more` is false.

---

## 3. Required Bot Token Scopes

### 3.1 Minimum Scopes for Knowledge Base Ingestion

| Scope | Purpose |
|---|---|
| `channels:history` | Read messages in public channels the bot is in |
| `groups:history` | Read messages in private channels the bot is in |
| `im:history` | Read direct messages (if ingesting DMs) |
| `mpim:history` | Read group DMs (if ingesting group DMs) |
| `reactions:read` | Read emoji reactions (needed for reaction-boost scoring) |
| `users:read` | Resolve user IDs to display names |
| `channels:read` | List channels, get channel metadata |
| `groups:read` | List private channels (if needed) |

### 3.2 App-Level Token Scope

| Scope | Purpose |
|---|---|
| `connections:write` | Required for Socket Mode; grants permission to call `apps.connections.open` and generate WSS URIs |

### 3.3 Event Subscriptions

Subscribe to these bot events in the app manifest:

| Event | Trigger |
|---|---|
| `message.channels` | Any message in a public channel the bot is in |
| `message.groups` | Any message in a private channel the bot is in |
| `reaction_added` | Emoji reaction added (for re-scoring) |
| `reaction_removed` | Emoji reaction removed (for re-scoring) |

**Note**: the bot must be explicitly **invited** to each channel it should
monitor. `channels:history` does not grant access to channels the bot has not
joined.

---

## 4. Thread Re-fetch Strategy

When a `message` event arrives with a `thread_ts` (indicating it is a reply in a
thread):

1. Extract `channel` and `thread_ts` from the event payload.
2. Call `conversations.replies(channel, ts=thread_ts)` to fetch the **full
   thread**.
3. Upsert the entire thread as a single row, keyed by `(channel, thread_ts)`.
4. This means every reply triggers a full re-fetch and re-distillation of the
   thread. Thread-level writes ensure stored rows always reflect complete
   conversations.

**Debouncing**: in active threads with rapid replies, debounce re-fetch by
~5-10 seconds to avoid redundant API calls and LLM distillations. Use the
`thread_ts` as the debounce key.

**Rate budget**: at Tier 3 (50 req/min), you can re-fetch ~50 threads per
minute. For a workspace with high thread volume, implement a priority queue:
prioritize threads with `reaction_added` events or threads in high-value
channels.

---

## 5. LLM Distillation Pipeline

### 5.1 Thread Distillation (per Cerebras architecture)

Raw Slack transcripts are **not embedded directly**. An LLM normalizes each
thread into structured fields:

| Field | Description |
|---|---|
| `question` | A single-line searchable query an engineer would type. Primary embedding anchor. |
| `summary` | Brief thread synopsis for semantic retrieval. |
| `resolution` | How the issue was solved. Answer-ready evidence. |
| `systems` | Services, products, infrastructure mentioned. Enables metadata boost and filtering. |
| `code_refs` | Repos, files, PR links. Supports cross-source joins (GitHub, etc.). |

The structured output replaces the raw transcript for embedding. This has two
benefits:
- Embeddings capture the **semantic intent** rather than conversational noise.
- The `question` field aligns with how users actually search, closing the
  vocabulary gap between questions and answers.

### 5.2 When to Re-distill

- On every thread upsert (new reply, edited message, deleted message).
- Debounce: wait for thread quiescence (~30s-60s of no new messages) before
  running the LLM, to avoid wasting inference on rapidly-evolving threads.
- Track a `distilled_at` timestamp and `message_count_at_distill` to skip
  re-distillation if nothing changed.

---

## 6. Burst Embeddings

### 6.1 What a Burst Is

A **burst** is a run of consecutive messages from the same author within a
thread. Rationale: long threads bury answers in side-conversations. The thread
summary may miss a tangent where the actual fix was explained. Bursts capture
these high-signal author runs as separate embedding targets.

### 6.2 Burst Construction

```
Thread messages (chronological):
  Alice: "seeing errors on prod"
  Bob:   "checking logs..."          <- burst start (Bob)
  Bob:   "found it -- the env var"   <- burst continues (Bob)
  Bob:   "fix: set X=Y in config"   <- burst continues (Bob)
  Alice: "that worked, thanks"       <- burst ends (Bob), new burst (Alice)
```

Each burst is embedded as a `slack_burst` artifact with the **thread topic
prepended** as contextual framing:

```
Topic: seeing errors on prod
---
checking logs...
found it -- the env var
fix: set X=Y in config
```

No per-burst LLM processing is required -- the topic prepend is derived from
the thread's distilled `question` field or the parent message text.

### 6.3 Burst Quality Gates (Scoring)

A burst must clear **all** gates before being embedded:

| Gate | Threshold | Rationale |
|---|---|---|
| IDF rarity | >= 4.0 | At least one token with IDF >= 4.0 across the corpus. Filters out pure social filler ("thanks!", "sounds good"). |
| Combined length | >= 200 characters | Enough text for a meaningful embedding vector. |
| Reaction boost | >= 1 reaction (optional) | Social validation signal. Not a hard gate but boosts ranking score. |

Bursts failing any hard gate remain **unembedded** to keep the vector index
clean and prevent filler from polluting search results.

---

## 7. IDF Computation

### 7.1 What IDF Measures Here

IDF (Inverse Document Frequency) is used to distinguish **rare technical
tokens** (error codes, flag names, service names) from **common filler**
("the", "thanks", "yeah"). A token's IDF score:

```
IDF(t) = log(N / df(t))
```

Where `N` = total documents in corpus, `df(t)` = number of documents containing
term `t`. Higher IDF = rarer term.

An IDF of 4.0 means the term appears in roughly `e^(-4) ~ 1.8%` of documents.

### 7.2 Corpus Scope

Two viable approaches:

| Approach | Pros | Cons |
|---|---|---|
| **Global corpus** (all sources) | Single IDF table; cross-source rarity signals | Slack-specific jargon gets artificially high IDF if other sources don't have it |
| **Per-source IDF** | Tuned to each source's vocabulary | Requires maintaining separate IDF tables; harder to compare across sources |

**Recommendation**: use a **global corpus IDF** for the quality gate (since the
purpose is to filter filler, and filler words are universal), but consider
per-source IDF for ranking within search results.

### 7.3 Incremental IDF Updates

Recomputing IDF over the full corpus on every new document is expensive. Strategies:

1. **Batch recompute** -- recalculate IDF for all terms nightly. Simple but
   introduces up to 24h staleness.
2. **Incremental update** -- on each new document, update only affected terms:
   - Increment `N` (total doc count).
   - For each unique term in the new document, increment `df(t)`.
   - Recompute `IDF(t) = log(N / df(t))` only for those terms.
   - Store `N` and `df(t)` in a counter table (Redis hash or DB column).
3. **Hybrid** -- incremental updates during the day, full recompute nightly to
   correct drift.

The incremental approach is preferred for a real-time system. Maintain a
`term_stats` table:

```sql
CREATE TABLE term_stats (
  term        TEXT PRIMARY KEY,
  doc_freq    INTEGER NOT NULL DEFAULT 0
);
-- Plus a global counter for total_docs
```

On document insert: `UPDATE term_stats SET doc_freq = doc_freq + 1 WHERE term = $1`
for each unique term. On document delete: decrement. IDF computed on-the-fly or
cached with a TTL.

---

## 8. Hybrid Search Architecture (Cerebras Reference)

Cerebras fuses **four independent retrieval signals** before final ranking:

| Signal | Method | Why Needed |
|---|---|---|
| Full-text search | GIN index / BM25 | Exact match for error strings, flag names, hostnames. Embeddings blur rare tokens. |
| Embedding search | 3072-dim vectors | Paraphrase matching across vocabulary gaps (question phrased differently than answer). |
| IDF scoring | Per-term rarity | Suppresses filler independently of embedding similarity. |
| Age decay | Time-weighted | Prioritizes fresh answers; infrastructure knowledge goes stale. |

### 8.1 Reciprocal Rank Fusion (RRF)

Scores from each retriever are fused using RRF:

```
score(d) = SUM_over_retrievers( weight_i / (k + rank_i(d)) )
```

With smoothing constant **k = 60** (favors consensus across retrievers over a
single retriever's top result).

### 8.2 Full Query Pipeline

1. **Planner** (lightweight LLM) -- reads query + project scope, selects tools.
2. **Executor** -- parallel fan-out across retrieval tools.
3. **RRF fusion** -- merge ranked lists with k=60.
4. **Dedup + cap** -- merge duplicate chunks; per-file caps enforce diversity
   (~20 candidates).
5. **Reranker** -- cross-encoder scores 0-10 for top-10 precision.
6. **Context expansion** -- pulls neighboring wiki sections and thread context.
7. **Synthesis** -- final LLM generates cited answers with caveats.

---

## 9. Slack Engineering's Own AI Pipeline

From Slack/Salesforce Engineering's blog on processing billions of messages:

### 9.1 Batch vs. Real-Time

- **AI Recaps**: processed in **overnight batches** to spread workload and avoid
  expensive compute spikes during peak hours.
- **Interactive features** (search answers, thread summaries): served via a
  **concurrency slot system** that prioritizes high-value queries by available
  processing capacity.

### 9.2 Summarization Weighting

Thread summarization does not treat all messages equally:
- **Higher weight**: decision points, action items, high-reaction messages.
- **Lower weight**: off-topic tangents, redundant content ("me too" messages).

### 9.3 Cost Optimization

- Reduced redundant AI calls through query deduplication.
- Fine-tuned query efficiency to cut inference costs.
- Used token-aware truncation to limit context window usage.

---

## 10. Implementation Checklist

### Phase 1: Slack Connection

- [ ] Create Slack app with Socket Mode enabled.
- [ ] Generate app-level token (`xapp-`) with `connections:write`.
- [ ] Add bot token scopes: `channels:history`, `groups:history`,
      `reactions:read`, `users:read`, `channels:read`.
- [ ] Subscribe to events: `message.channels`, `message.groups`,
      `reaction_added`, `reaction_removed`.
- [ ] Implement Socket Mode client with dual-connection rotation.
- [ ] Implement `event_id`-based deduplication (Redis set with TTL).
- [ ] Acknowledge all envelopes within 3 seconds.

### Phase 2: Thread Ingestion

- [ ] On message event with `thread_ts`, enqueue thread re-fetch.
- [ ] Debounce re-fetches by `(channel, thread_ts)` with 5-10s window.
- [ ] Call `conversations.replies` with pagination.
- [ ] Upsert full thread as single row keyed by `(channel, thread_ts)`.
- [ ] Track `message_count` and `last_message_ts` for change detection.

### Phase 3: Distillation

- [ ] On thread upsert, enqueue for LLM distillation (with quiescence delay).
- [ ] LLM extracts: `question`, `summary`, `resolution`, `systems`, `code_refs`.
- [ ] Embed the distilled fields (primarily `question` and `summary`).
- [ ] Store distilled output alongside raw thread.

### Phase 4: Burst Embeddings

- [ ] Parse thread into bursts (consecutive messages, same author).
- [ ] Prepend thread topic to each burst.
- [ ] Score each burst: check IDF >= 4.0, length >= 200 chars, reaction count.
- [ ] Embed qualifying bursts as `slack_burst` artifacts.
- [ ] Maintain incremental IDF table (`term -> doc_freq`, global `total_docs`).

### Phase 5: Search Integration

- [ ] Index distilled threads in full-text search (BM25/GIN).
- [ ] Index distilled threads and bursts in vector store.
- [ ] Implement RRF fusion across retrieval signals.
- [ ] Add age decay to ranking.
- [ ] Add reranker for top-N precision.

---

## Sources

- [Slack Socket Mode docs](https://docs.slack.dev/apis/events-api/using-socket-mode/)
- [Slack Rate Limits](https://docs.slack.dev/apis/web-api/rate-limits/)
- [conversations.replies reference](https://docs.slack.dev/reference/methods/conversations.replies)
- [Slack scopes reference](https://docs.slack.dev/reference/scopes)
- [2025 rate limit changes for non-Marketplace apps](https://api.slack.com/changelog/2025-05-terms-rate-limit-update-and-faq)
- [Rate limit clarification (June 2025)](https://docs.slack.dev/changelog/2025/06/03/rate-limits-clarity/)
- [Cerebras knowledge base blog (summary)](https://mer.vin/2026/07/how-cerebras-built-a-15k-query-day-internal-knowledge-base/)
- [Cerebras original post on X](https://x.com/cerebras/article/2077822555159945507)
- [Slack AI billions of messages (Salesforce Engineering)](https://engineering.salesforce.com/how-slack-ai-processes-billions-of-messages-to-reduce-information-overload-with-ai-powered-search-and-summarization/)
- [Slack Events API acknowledgment guide](https://www.questionbase.com/resources/blog/slack-events-api-acknowledgement-requirements-what-every-developer-needs-to-know)
- [Incremental IDF approaches (Nature)](https://www.nature.com/articles/s41598-024-78785-6)
