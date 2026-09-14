"""Graph-augmented retrieval — entity/relation extraction, storage, and search.

See ``docs/roadmap/specs/06-graph-retrieval.md`` and issue #79.
"""

from app.graph.communities import CommunityBuilder, RebuildStats
from app.graph.extractor import (
    ChunkInput,
    EntityDraft,
    ExtractionResult,
    GraphExtractor,
    RelationDraft,
)
from app.graph.persistence import persist_extraction

__all__ = [
    "ChunkInput",
    "CommunityBuilder",
    "EntityDraft",
    "ExtractionResult",
    "GraphExtractor",
    "RebuildStats",
    "RelationDraft",
    "persist_extraction",
]
