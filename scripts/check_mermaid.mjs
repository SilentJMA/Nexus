#!/usr/bin/env node
// Parses every ```mermaid block in README.md and docs/wiki/*.md and fails on
// the first one Mermaid cannot parse. Run from the repository root:
//   npm install --no-save mermaid jsdom && node scripts/check_mermaid.mjs
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

const { JSDOM } = await import("jsdom");
const dom = new JSDOM("<!doctype html><html><body></body></html>");
globalThis.window = dom.window;
globalThis.document = dom.window.document;
// Mermaid's sanitizer needs a DOM at import time.
const mermaid = (await import("mermaid")).default;
mermaid.initialize({ startOnLoad: false });

const files = [
  "README.md",
  ...readdirSync("docs/wiki").filter((f) => f.endsWith(".md")).map((f) => join("docs/wiki", f)),
];

let blocks = 0;
const failures = [];
for (const file of files) {
  const lines = readFileSync(file, "utf8").split("\n");
  let start = -1;
  for (let i = 0; i < lines.length; i++) {
    if (start < 0 && lines[i].trim() === "```mermaid") {
      start = i;
    } else if (start >= 0 && lines[i].trim() === "```") {
      blocks++;
      const source = lines.slice(start + 1, i).join("\n");
      try {
        await mermaid.parse(source);
      } catch (err) {
        failures.push(`${file}:${start + 1}: ${String(err.message || err).split("\n")[0]}`);
      }
      start = -1;
    }
  }
  if (start >= 0) failures.push(`${file}:${start + 1}: unterminated mermaid block`);
}

if (failures.length) {
  console.error(failures.join("\n"));
  console.error(`\n${failures.length} of ${blocks} Mermaid diagrams failed to parse.`);
  process.exit(1);
}
console.log(`${blocks} Mermaid diagrams in ${files.length} files parse.`);
