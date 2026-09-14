"""LLM-driven entity and relation extraction.

Deep module behind a small interface: ``GraphExtractor.extract(chunks)`` takes a
batch of text chunks and returns the entities and relations found, ready to be
persisted. All prompt engineering, LLM streaming, JSON parsing, and batching
lives here — callers (the sync scheduler) never see any of it.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from app.providers.base import LLMProvider
from app.providers.rerank import collect_completion

logger = logging.getLogger(__name__)


EXTRACTION_PROMPT = """You extract structured knowledge from documents into a graph.

For the numbered chunks below, identify:
1. **Entities** — named things worth remembering (people, teams, products, systems, projects, APIs, concepts, events). Skip generic nouns.
2. **Relations** — subject-predicate-object facts stated in the text.

Rules:
- Use canonical names ("Nexus", not "the platform"). Merge obvious aliases.
- Predicates are short snake_case verbs ("works_at", "depends_on", "authored", "supersedes", "reports_to", "uses").
- Every relation's subject and object MUST appear in your entities list.
- Skip vague or speculative statements.

Chunks:
{chunks}

Respond with ONLY a JSON object of this exact shape:
{{
  "entities": [
    {{"chunk": 0, "name": "Nexus", "type": "product", "description": "enterprise knowledge base"}}
  ],
  "relations": [
    {{"chunk": 0, "subject": "Nexus", "predicate": "uses", "object": "PostgreSQL", "fact": "Nexus uses PostgreSQL for storage"}}
  ]
}}
No prose, no explanation, no markdown fences."""


ENTITY_TYPES = frozenset({
    "person", "team", "org", "product", "system", "project", "api",
    "service", "concept", "event", "document", "location", "technology",
})


@dataclass(frozen=True)
class ChunkInput:
    """One unit of text to extract from, identified by its source_ref."""

    source_ref: str
    content: str


@dataclass
class EntityDraft:
    name: str
    entity_type: str
    description: str = ""
    source_ref: str = ""
    confidence: float = 1.0


@dataclass
class RelationDraft:
    subject: str
    predicate: str
    object: str
    fact: str
    source_ref: str = ""
    confidence: float = 1.0


@dataclass
class ExtractionResult:
    entities: list[EntityDraft] = field(default_factory=list)
    relations: list[RelationDraft] = field(default_factory=list)


class GraphExtractor:
    """Extracts entities and relations from text chunks via an LLM.

    Interface:
        extract(chunks) -> ExtractionResult

    The extractor batches chunks per LLM call, streams the response, parses
    JSON, and validates that every relation's subject/object appears in the
    entity list. Malformed responses degrade gracefully to empty results.
    """

    def __init__(
        self,
        provider: LLMProvider,
        *,
        batch_size: int = 4,
        max_chars_per_chunk: int = 3_000,
    ) -> None:
        self._provider = provider
        self._batch_size = batch_size
        self._max_chars_per_chunk = max_chars_per_chunk

    async def extract(self, chunks: list[ChunkInput]) -> ExtractionResult:
        """Run extraction over every chunk, batched by ``batch_size``."""
        result = ExtractionResult()
        if not chunks:
            return result

        for i in range(0, len(chunks), self._batch_size):
            batch = chunks[i : i + self._batch_size]
            try:
                batch_result = await self._extract_batch(batch)
            except Exception:
                logger.exception("Graph extraction batch failed (offset=%d)", i)
                continue
            result.entities.extend(batch_result.entities)
            result.relations.extend(batch_result.relations)
        return result

    async def _extract_batch(self, batch: list[ChunkInput]) -> ExtractionResult:
        chunk_texts = []
        for idx, chunk in enumerate(batch):
            truncated = chunk.content[: self._max_chars_per_chunk]
            if len(chunk.content) > self._max_chars_per_chunk:
                truncated += "..."
            chunk_texts.append(f"[{idx}]\n{truncated}")

        prompt = EXTRACTION_PROMPT.format(chunks="\n\n---\n\n".join(chunk_texts))
        messages = [{"role": "user", "content": prompt}]

        response_text = await collect_completion(
            self._provider.complete(messages, temperature=0.0)
        )
        return self._parse_response(response_text, batch)

    def _parse_response(
        self, response_text: str, batch: list[ChunkInput]
    ) -> ExtractionResult:
        result = ExtractionResult()
        payload = self._extract_json_object(response_text)
        if payload is None:
            logger.warning("Graph extraction: no JSON object in response")
            return result

        # Track which entities exist per-chunk so relations can be validated.
        seen: dict[int, set[str]] = {}
        for raw in payload.get("entities", []):
            try:
                chunk_idx = int(raw.get("chunk", 0))
                name = str(raw["name"]).strip()
                entity_type = str(raw.get("type", "concept")).strip().lower()
            except (KeyError, TypeError, ValueError):
                continue
            if not name or chunk_idx < 0 or chunk_idx >= len(batch):
                continue
            if entity_type not in ENTITY_TYPES:
                entity_type = "concept"

            result.entities.append(
                EntityDraft(
                    name=name,
                    entity_type=entity_type,
                    description=str(raw.get("description", "")).strip(),
                    source_ref=batch[chunk_idx].source_ref,
                )
            )
            seen.setdefault(chunk_idx, set()).add(name)

        for raw in payload.get("relations", []):
            try:
                chunk_idx = int(raw.get("chunk", 0))
                subject = str(raw["subject"]).strip()
                predicate = str(raw["predicate"]).strip().lower().replace(" ", "_")
                obj = str(raw["object"]).strip()
                fact = str(raw.get("fact", "")).strip()
            except (KeyError, TypeError, ValueError):
                continue
            if not (subject and predicate and obj):
                continue
            if chunk_idx < 0 or chunk_idx >= len(batch):
                continue
            # Drop relations whose subject/object weren't extracted as entities
            # in the same chunk — otherwise we'd point at nothing.
            chunk_seen = seen.get(chunk_idx, set())
            if subject not in chunk_seen or obj not in chunk_seen:
                continue
            if not fact:
                fact = f"{subject} {predicate.replace('_', ' ')} {obj}"

            result.relations.append(
                RelationDraft(
                    subject=subject,
                    predicate=predicate,
                    object=obj,
                    fact=fact,
                    source_ref=batch[chunk_idx].source_ref,
                )
            )
        return result

    @staticmethod
    def _extract_json_object(text: str) -> dict[str, Any] | None:
        # Strip markdown fences if the model added them despite the instruction.
        stripped = re.sub(r"```(?:json)?\s*|\s*```", "", text.strip())
        match = re.search(r"\{.*\}", stripped, re.DOTALL)
        if not match:
            return None
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            return None
