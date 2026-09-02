"""LLM-based query planner that selects which retrievers to invoke."""

from __future__ import annotations

import json
import logging
from typing import Any, AsyncIterator

logger = logging.getLogger(__name__)

AVAILABLE_TOOLS = [
    "vector",
    "fulltext",
    "code",
    "thread_summary",
    "slack_fts",
    "wiki_vector",
]

PLANNER_PROMPT = """You are a query planner for a knowledge base. Given a user query, decide which retrieval tools to invoke.

Available tools:
- vector: Semantic search across all sources (documents, code, wiki, Slack)
- fulltext: Full-text keyword search with IDF boosting across all sources
- code: Semantic search scoped to code repositories
- thread_summary: Search over distilled Slack thread summaries
- slack_fts: Full-text search over Slack messages
- wiki_vector: Semantic search scoped to wiki/documentation

Rules:
- Always include "vector" for broad questions
- Include "code" for programming/code questions
- Include "slack_fts" or "thread_summary" for questions about team discussions, decisions, or people
- Include "wiki_vector" for documentation/process questions
- Include "fulltext" for specific keyword/error message lookups
- Return 2-4 tools for most queries

Respond with ONLY a JSON array of tool names. Example: ["vector", "code", "fulltext"]

Query: {query}"""


async def plan_query(
    query: str,
    provider: Any,
    project_id: str | None = None,
) -> list[str]:
    """Use an LLM to select which retrieval tools to invoke for a query."""
    try:
        messages = [
            {"role": "user", "content": PLANNER_PROMPT.format(query=query)},
        ]
        parts: list[str] = []
        async for chunk in provider.complete(messages, max_tokens=128):
            parts.append(chunk)
        response = "".join(parts).strip()

        start = response.find("[")
        end = response.rfind("]") + 1
        if start >= 0 and end > start:
            tools = json.loads(response[start:end])
            valid = [t for t in tools if t in AVAILABLE_TOOLS]
            if valid:
                return valid
    except Exception:
        logger.warning("Query planner failed, falling back to defaults")

    return _fallback_plan(query)


def _fallback_plan(query: str) -> list[str]:
    """Rule-based fallback when the LLM planner fails."""
    query_lower = query.lower()
    tools = ["vector", "fulltext"]

    code_signals = [
        "code", "function", "class", "method", "error", "bug", "import",
        "module", "api", "endpoint", "def ", "return", "exception", "stack",
    ]
    if any(s in query_lower for s in code_signals):
        tools.append("code")

    slack_signals = [
        "slack", "message", "thread", "discussion", "said", "decided",
        "team", "who", "channel", "conversation",
    ]
    if any(s in query_lower for s in slack_signals):
        tools.extend(["slack_fts", "thread_summary"])

    wiki_signals = [
        "wiki", "documentation", "docs", "guide", "how to", "process",
        "procedure", "policy", "onboarding",
    ]
    if any(s in query_lower for s in wiki_signals):
        tools.append("wiki_vector")

    return list(dict.fromkeys(tools))
