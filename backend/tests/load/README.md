# Nexus load test

The wayfinder [#118](https://github.com/SilentJMA/DieKG/issues/118) target: 300
concurrent users, ~10–15 sustained QPS on `/api/query`, 50-QPS bursts, cloud
LLM as reference. This harness produces the numbers that ticket
[#121 (load-test thresholds)](https://github.com/SilentJMA/DieKG/issues/121)
turns into pass/fail gates.

## Prerequisites

- **k6** — install with `brew install k6` (macOS) or grab a binary from
  <https://k6.io/docs/get-started/installation/>.
- **Node** — only used by `prepare_queries.js` to materialise `queries.json`
  from the golden QA dataset. Any Node 18+ works.
- A running Nexus instance the load generator can reach. For local runs
  this is the box `./dev.sh` is running on. For a real load run, point at
  a fresh VPS with production settings (`config.yaml`, `.env`, TLS in
  front — see [`setup.sh --prod`](https://github.com/SilentJMA/DieKG/issues/128)
  when it lands).
- **An API key** — created via **Profile → API Keys** in the UI, or by
  hitting `POST /api/keys` (see `07_api.md`). Nexus expects it as
  `DK-API-Key: <key>` on every request.
- **Project UUIDs** to scope the queries. Empty scope (`[]`) searches
  everything.

## Running

```bash
# One-time (or whenever golden_qa.json changes):
node backend/tests/load/prepare_queries.js

# Full 300-VU run with the default 5-minute hold + burst scenario:
k6 run \
  -e NEXUS_URL=https://kb.example.com \
  -e NEXUS_API_KEY=nx_prod_xxxx \
  -e PROJECT_IDS='["11111111-1111-1111-1111-111111111111"]' \
  backend/tests/load/run.js

# Shorter smoke test (~90 seconds) to catch config issues before the real run:
k6 run \
  -e NEXUS_URL=http://localhost:8000 \
  -e NEXUS_API_KEY=... \
  -e HOLD_SECONDS=30 -e BURST_INTERVAL=15 \
  backend/tests/load/run.js
```

Results land in `backend/tests/load/results/latest.{json,md}`. `latest.md`
is a short human-readable summary; `latest.json` is the raw k6 export for
downstream analysis / charting.

## What it measures

Per iteration:

| Metric | Meaning |
| --- | --- |
| `nexus_ttft_ms` | Time-to-first-byte (server-side stall — headers to first SSE event). Proxy for time-to-first-token. |
| `nexus_full_latency_ms` | Total time from request open to the SSE `done` event firing. |
| `nexus_query_failure` | Rate of iterations where the response was not 200 or the SSE stream carried an `event: error`. |
| `nexus_stream_kb` | Bytes streamed per query — sanity check that answers actually flow. |

Plus every stock k6 HTTP metric (`http_reqs`, `http_req_duration`,
`http_req_failed`, …).

## Scenarios

Two concurrent scenarios during a run:

1. **`sustained`** — `ramping-vus`. 0 → 300 VUs over 60s, hold at 300 for
   `HOLD_SECONDS` (default 300 = 5 min), ramp back to 0 over 30s. Each VU
   picks a random question and hits `/api/query`.
2. **`burst`** — `constant-arrival-rate` at `BURST_RATE` QPS
   (default 50), started 60s in so the sustained ramp finishes first.
   Inside the burst scenario, `burstIteration` only actually fires during
   a `BURST_DURATION`-second window every `BURST_INTERVAL` seconds (default
   20s of burst every 60s), so bursts overlap the sustained load without
   drowning it.

Env knobs `HOLD_SECONDS`, `BURST_RATE`, `BURST_DURATION`, `BURST_INTERVAL`
let you dial the shape without editing the script.

## Interpreting audit priors

The [audit](https://github.com/SilentJMA/DieKG/issues/119) predicted three
failure points in order:

1. **LLM 429 storms at ~50 concurrent** — closed by
   [#126](https://github.com/SilentJMA/DieKG/issues/126) (retry/backoff);
   this test should no longer trip that first.
2. **DB pool exhaustion at ~150 concurrent during a sync burst** — tracked
   in [#125 (sync durability + queueing)](https://github.com/SilentJMA/DieKG/issues/125).
   Kick off a manual sync from the UI during the run and watch p95 climb.
3. **`embeddings_unified` UNION ALL at ~200 concurrent** — tracked in
   [#129 (P3 activate-or-drop)](https://github.com/SilentJMA/DieKG/issues/129).
   Look for `search timings:` retriever latencies climbing linearly in the
   server logs.

## Thresholds

Baked into `run.js` as k6 thresholds (test fails if any is breached):

- `nexus_full_latency_ms` — p95 < 8000 ms, p99 < 15000 ms
- `nexus_ttft_ms` — p95 < 1500 ms
- `nexus_query_failure` — rate < 0.5 %
- `http_req_failed` — rate < 1 %

These are placeholders until [#121](https://github.com/SilentJMA/DieKG/issues/121)
grills the operator's real acceptance criteria after a first baseline run.
