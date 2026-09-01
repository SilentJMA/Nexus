"""Shared LLM-based reranking logic used by all providers."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, AsyncIterator

logger = logging.getLogger(__name__)

RERANK_PROMPT = """You are a relevance scoring system. Score each document's relevance to the query on a scale of 0-10, where 0 is completely irrelevant and 10 is a perfect match.

Query: {query}

Documents:
{documents}

Respond with ONLY a JSON array of objects, each with "index" (int) and "score" (int 0-10). Example:
[{{"index": 0, "score": 8}}, {{"index": 1, "score": 3}}]"""

MAX_DOCS_PER_BATCH = 20
MAX_CONTENT_PER_DOC = 500


def build_rerank_messages(query: str, documents: list[str]) -> list[dict[str, Any]]:
    """Build the messages payload for an LLM reranking call."""
    doc_parts = []
    for i, doc in enumerate(documents[:MAX_DOCS_PER_BATCH]):
        truncated = doc[:MAX_CONTENT_PER_DOC]
        if len(doc) > MAX_CONTENT_PER_DOC:
            truncated += "..."
        doc_parts.append(f"[{i}] {truncated}")

    prompt = RERANK_PROMPT.format(
        query=query,
        documents="\n\n".join(doc_parts),
    )
    return [{"role": "user", "content": prompt}]


def parse_rerank_response(response_text: str, num_docs: int) -> list[dict[str, Any]]:
    """Parse the LLM's JSON response into scored results.

    Falls back to original ordering if parsing fails.
    """
    try:
        match = re.search(r"\[.*\]", response_text, re.DOTALL)
        if not match:
            raise ValueError("No JSON array found")

        scores = json.loads(match.group())
        scored: dict[int, float] = {}
        for item in scores:
            idx = int(item["index"])
            score = float(item["score"])
            if 0 <= idx < num_docs:
                scored[idx] = min(score / 10.0, 1.0)

        result = []
        for i in range(num_docs):
            result.append({
                "index": i,
                "score": scored.get(i, 0.0),
                "document": "",
            })
        result.sort(key=lambda x: x["score"], reverse=True)
        return result

    except Exception:
        logger.warning("Failed to parse rerank response, using original order")
        return [
            {"index": i, "score": 1.0 / (i + 1), "document": ""}
            for i in range(num_docs)
        ]


async def collect_completion(stream: AsyncIterator[str]) -> str:
    """Collect a streaming completion into a single string."""
    chunks: list[str] = []
    async for chunk in stream:
        chunks.append(chunk)
    return "".join(chunks)
