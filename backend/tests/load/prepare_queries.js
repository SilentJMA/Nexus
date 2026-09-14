// Build a `queries.json` in the same directory from `backend/eval/golden_qa.json`.
// Runs under Node — no dependencies. k6 loads the resulting file at test start.
//
// Usage:  node backend/tests/load/prepare_queries.js

const fs = require('fs');
const path = require('path');

const GOLDEN = path.resolve(__dirname, '..', '..', 'eval', 'golden_qa.json');
const OUT = path.resolve(__dirname, 'queries.json');

const raw = JSON.parse(fs.readFileSync(GOLDEN, 'utf8'));
const questions = raw.entries
  .filter((e) => e.source_type !== 'none')
  .map((e) => ({ id: e.id, question: e.question, source_type: e.source_type }));

fs.writeFileSync(OUT, JSON.stringify(questions, null, 2));
console.log(`Wrote ${questions.length} questions to ${OUT}`);
