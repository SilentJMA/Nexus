"""Unit tests for GraphExtractor — parser, dedup, subject/object validation."""

from __future__ import annotations

from typing import Any, AsyncIterator

import pytest

from app.graph.extractor import ChunkInput, GraphExtractor


class _StubProvider:
    """LLMProvider stub that yields a fixed response for complete()."""

    def __init__(self, response: str) -> None:
        self._response = response

    async def embed(self, texts: list[str], **_: Any) -> list[list[float]]:
        return [[0.0] * 4 for _ in texts]

    async def complete(self, messages: list[dict[str, Any]], **_: Any) -> AsyncIterator[str]:
        yield self._response

    async def rerank(self, query: str, documents: list[str], **_: Any) -> list[dict[str, Any]]:
        return []


@pytest.mark.asyncio
async def test_extractor_parses_valid_json_response() -> None:
    response = """{
      "entities": [
        {"chunk": 0, "name": "Nexus", "type": "product", "description": "KB platform"},
        {"chunk": 0, "name": "PostgreSQL", "type": "technology"}
      ],
      "relations": [
        {"chunk": 0, "subject": "Nexus", "predicate": "uses", "object": "PostgreSQL", "fact": "Nexus uses PostgreSQL"}
      ]
    }"""
    extractor = GraphExtractor(_StubProvider(response), batch_size=4)
    result = await extractor.extract([ChunkInput(source_ref="doc#1", content="x" * 500)])

    assert len(result.entities) == 2
    names = {e.name for e in result.entities}
    assert names == {"Nexus", "PostgreSQL"}
    assert result.entities[0].source_ref == "doc#1"

    assert len(result.relations) == 1
    rel = result.relations[0]
    assert (rel.subject, rel.predicate, rel.object) == ("Nexus", "uses", "PostgreSQL")


@pytest.mark.asyncio
async def test_extractor_strips_markdown_fences() -> None:
    response = "```json\n" + '{"entities": [{"chunk": 0, "name": "X", "type": "concept"}], "relations": []}' + "\n```"
    extractor = GraphExtractor(_StubProvider(response))
    result = await extractor.extract([ChunkInput(source_ref="r", content="x" * 300)])
    assert [e.name for e in result.entities] == ["X"]


@pytest.mark.asyncio
async def test_extractor_drops_relations_with_unknown_endpoints() -> None:
    response = """{
      "entities": [{"chunk": 0, "name": "A", "type": "concept"}],
      "relations": [
        {"chunk": 0, "subject": "A", "predicate": "links", "object": "B", "fact": "A links B"},
        {"chunk": 0, "subject": "A", "predicate": "links", "object": "A", "fact": "A links A"}
      ]
    }"""
    extractor = GraphExtractor(_StubProvider(response))
    result = await extractor.extract([ChunkInput(source_ref="r", content="x" * 300)])
    # Only the self-relation survives; the one pointing at unknown "B" is dropped.
    assert len(result.relations) == 1
    assert result.relations[0].object == "A"


@pytest.mark.asyncio
async def test_extractor_handles_garbage_response() -> None:
    extractor = GraphExtractor(_StubProvider("sorry, I can't do that"))
    result = await extractor.extract([ChunkInput(source_ref="r", content="x" * 300)])
    assert result.entities == []
    assert result.relations == []


@pytest.mark.asyncio
async def test_extractor_normalises_predicate() -> None:
    response = """{
      "entities": [
        {"chunk": 0, "name": "A", "type": "concept"},
        {"chunk": 0, "name": "B", "type": "concept"}
      ],
      "relations": [
        {"chunk": 0, "subject": "A", "predicate": "Reports To", "object": "B", "fact": "A reports to B"}
      ]
    }"""
    extractor = GraphExtractor(_StubProvider(response))
    result = await extractor.extract([ChunkInput(source_ref="r", content="x" * 300)])
    assert result.relations[0].predicate == "reports_to"


@pytest.mark.asyncio
async def test_extractor_coerces_unknown_entity_type_to_concept() -> None:
    response = """{
      "entities": [{"chunk": 0, "name": "Weird", "type": "banana"}],
      "relations": []
    }"""
    extractor = GraphExtractor(_StubProvider(response))
    result = await extractor.extract([ChunkInput(source_ref="r", content="x" * 300)])
    assert result.entities[0].entity_type == "concept"


@pytest.mark.asyncio
async def test_extractor_empty_input() -> None:
    extractor = GraphExtractor(_StubProvider("{}"))
    result = await extractor.extract([])
    assert result.entities == []
    assert result.relations == []
