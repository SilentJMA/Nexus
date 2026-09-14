// k6 load test for Nexus /api/query at the wayfinder #118 target:
//   - 300 concurrent virtual users, ramp 0 -> 300 over 60s
//   - hold at 300 for 5 minutes
//   - a 50-QPS burst every 60s during the hold, injected as a separate
//     scenario that overlaps the sustained load
//
// The workload is drawn from `backend/eval/golden_qa.json` (via
// prepare_queries.js) — 50 realistic questions across the four source types,
// picked at random per VU iteration.
//
// The Nexus /api/query endpoint returns Server-Sent Events; k6's http.post
// waits until the server closes the stream, so a single request's total
// duration measures ramp+search+synth+related+done end to end. Time-to-first-
// byte is exposed via http_req_waiting (server-side stall until the first
// SSE `status` event lands).
//
// Usage:
//   node backend/tests/load/prepare_queries.js
//   k6 run \
//     -e NEXUS_URL=http://localhost:8000 \
//     -e NEXUS_API_KEY=nx_local_dev_key \
//     -e PROJECT_IDS='["uuid1","uuid2"]' \
//     --summary-export=backend/tests/load/results/latest.json \
//     backend/tests/load/run.js
//
// Result thresholds (from wayfinder #121, tuned after first baseline run):
//   - p95 total < 8000ms
//   - p99 total < 15000ms
//   - error rate < 0.5%

import http from 'k6/http';
import { check } from 'k6';
import { SharedArray } from 'k6/data';
import { Trend, Rate } from 'k6/metrics';

const QUERIES = new SharedArray('queries', () => JSON.parse(open('./queries.json')));

// Env / defaults ----------------------------------------------------------
const BASE_URL = __ENV.NEXUS_URL || 'http://localhost:8000';
const API_KEY = __ENV.NEXUS_API_KEY || '';
const PROJECT_IDS = __ENV.PROJECT_IDS ? JSON.parse(__ENV.PROJECT_IDS) : [];
const HOLD_SECONDS = Number(__ENV.HOLD_SECONDS || 300);   // 5 min hold
const BURST_RATE = Number(__ENV.BURST_RATE || 50);        // QPS during a burst
const BURST_DURATION = Number(__ENV.BURST_DURATION || 20); // seconds each burst lasts
const BURST_INTERVAL = Number(__ENV.BURST_INTERVAL || 60); // seconds between bursts

// Custom metrics ----------------------------------------------------------
const ttft = new Trend('nexus_ttft_ms', true);         // waiting time (server stall)
const fullLatency = new Trend('nexus_full_latency_ms', true);
const streamKB = new Trend('nexus_stream_kb', true);
const queryFailure = new Rate('nexus_query_failure');

// Scenarios ---------------------------------------------------------------
export const options = {
  scenarios: {
    sustained: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '60s', target: 300 },
        { duration: `${HOLD_SECONDS}s`, target: 300 },
        { duration: '30s', target: 0 },
      ],
      gracefulRampDown: '30s',
    },
    burst: {
      executor: 'constant-arrival-rate',
      rate: BURST_RATE,
      timeUnit: '1s',
      duration: `${HOLD_SECONDS}s`,
      preAllocatedVUs: 60,
      maxVUs: 120,
      startTime: '60s', // let the sustained ramp finish first
      // constant-arrival-rate fires uniformly; we synthesize bursts by only
      // hitting the endpoint every BURST_INTERVAL seconds of the run
      exec: 'burstIteration',
    },
  },
  thresholds: {
    'nexus_full_latency_ms': ['p(95)<8000', 'p(99)<15000'],
    'nexus_ttft_ms': ['p(95)<1500'],
    'nexus_query_failure': ['rate<0.005'],
    'http_req_failed': ['rate<0.01'],
  },
  summaryTrendStats: ['avg', 'min', 'med', 'p(50)', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

// Helpers -----------------------------------------------------------------
function pickQuery() {
  return QUERIES[Math.floor(Math.random() * QUERIES.length)];
}

function headers() {
  const h = { 'Content-Type': 'application/json', Accept: 'text/event-stream' };
  if (API_KEY) h['DK-API-Key'] = API_KEY;
  return h;
}

function runQuery(tags) {
  const q = pickQuery();
  const payload = JSON.stringify({
    query: q.question,
    project_ids: PROJECT_IDS,
  });
  const res = http.post(`${BASE_URL}/api/query`, payload, {
    headers: headers(),
    timeout: '60s',
    tags: { ...tags, source_type: q.source_type },
  });

  const ok = check(res, {
    'status is 200': (r) => r.status === 200,
    'has SSE done event': (r) => r.body && r.body.indexOf('event: done') !== -1,
    'no server error event': (r) => !r.body || r.body.indexOf('event: error') === -1,
  });

  ttft.add(res.timings.waiting);
  fullLatency.add(res.timings.duration);
  streamKB.add((res.body || '').length / 1024);
  queryFailure.add(!ok);
}

// Sustained scenario iteration.
export default function () {
  runQuery({ scenario: 'sustained' });
}

// Burst scenario — only fire during the burst windows; sleep otherwise.
// (constant-arrival-rate can't be paused, so we no-op between bursts.)
export function burstIteration() {
  const elapsed = (Date.now() - __ITER_START__) / 1000;
  const phase = elapsed % BURST_INTERVAL;
  if (phase >= BURST_DURATION) return;
  runQuery({ scenario: 'burst' });
}

// eslint-disable-next-line no-underscore-dangle
const __ITER_START__ = Date.now();

// Summary writer — human-readable markdown next to the JSON export.
export function handleSummary(data) {
  const p = (name, stat) => (data.metrics[name] && data.metrics[name].values[stat]) || 0;
  const rate = (name, stat = 'rate') => (data.metrics[name] && data.metrics[name].values[stat]) || 0;
  const md = [
    '# Nexus load-test run',
    '',
    `- Target URL: ${BASE_URL}`,
    `- Total iterations: ${p('iterations', 'count')}`,
    `- Failed queries: ${(rate('nexus_query_failure') * 100).toFixed(2)}%`,
    `- HTTP request failures: ${(rate('http_req_failed') * 100).toFixed(2)}%`,
    '',
    '## Full-answer latency (ms)',
    '',
    `- p50: ${p('nexus_full_latency_ms', 'p(50)').toFixed(0)}`,
    `- p90: ${p('nexus_full_latency_ms', 'p(90)').toFixed(0)}`,
    `- p95: ${p('nexus_full_latency_ms', 'p(95)').toFixed(0)}`,
    `- p99: ${p('nexus_full_latency_ms', 'p(99)').toFixed(0)}`,
    `- max: ${p('nexus_full_latency_ms', 'max').toFixed(0)}`,
    '',
    '## Time-to-first-byte (ms, server-side stall)',
    '',
    `- p50: ${p('nexus_ttft_ms', 'p(50)').toFixed(0)}`,
    `- p95: ${p('nexus_ttft_ms', 'p(95)').toFixed(0)}`,
    `- p99: ${p('nexus_ttft_ms', 'p(99)').toFixed(0)}`,
    '',
    '## Throughput',
    '',
    `- Requests/sec: ${p('http_reqs', 'rate').toFixed(2)}`,
    `- Data received: ${(p('data_received', 'count') / 1024 / 1024).toFixed(1)} MiB`,
    '',
  ].join('\n');

  return {
    'stdout': textSummary(data),
    'backend/tests/load/results/latest.md': md,
    'backend/tests/load/results/latest.json': JSON.stringify(data, null, 2),
  };
}

// Minimal stdout summary (avoids depending on the k6 jslib).
function textSummary(data) {
  const p = (name, stat) => (data.metrics[name] && data.metrics[name].values[stat]) || 0;
  return [
    '',
    '=== Nexus load-test summary ===',
    `iterations         ${p('iterations', 'count')}`,
    `full_latency_p95   ${p('nexus_full_latency_ms', 'p(95)').toFixed(0)} ms`,
    `full_latency_p99   ${p('nexus_full_latency_ms', 'p(99)').toFixed(0)} ms`,
    `ttft_p95           ${p('nexus_ttft_ms', 'p(95)').toFixed(0)} ms`,
    `query_failure_rate ${(((data.metrics.nexus_query_failure && data.metrics.nexus_query_failure.values.rate) || 0) * 100).toFixed(2)}%`,
    `http_reqs_per_sec  ${p('http_reqs', 'rate').toFixed(2)}`,
    '',
  ].join('\n');
}
