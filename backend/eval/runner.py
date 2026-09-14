"""Evaluation harness runner — RAGAS metrics over the golden QA dataset.

Usage:
    python -m eval.runner                       # run all entries
    python -m eval.runner --source-type slack    # filter by source type
    python -m eval.runner --output results.json  # save JSON results
    python -m eval.runner --dry-run              # validate dataset only
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

GOLDEN_QA_PATH = Path(__file__).parent / "golden_qa.json"


def load_dataset(
    path: Path = GOLDEN_QA_PATH,
    *,
    source_type: str | None = None,
) -> list[dict[str, Any]]:
    with open(path) as f:
        data = json.load(f)

    entries = data["entries"]
    if source_type:
        entries = [e for e in entries if e["source_type"] == source_type]
    return entries


async def run_pipeline_query(
    entry: dict[str, Any],
    pipeline: Any,
    orchestrator: Any,
) -> dict[str, Any]:
    """Run a single query through the Nexus pipeline and collect results."""
    question = entry["question"]
    contexts_retrieved: list[str] = []
    answer_parts: list[str] = []

    async for evt in orchestrator.query(
        text=question,
        project_ids=[],
        pipeline=pipeline,
        history=[],
    ):
        if evt.event == "evidence":
            contexts_retrieved = [
                item.get("content", "") for item in evt.data.get("items", [])
            ]
        elif evt.event == "token":
            answer_parts.append(evt.data.get("text", ""))

    return {
        "question": question,
        "answer": "".join(answer_parts),
        "contexts": contexts_retrieved,
        "ground_truth": entry["ground_truth"],
        "reference_contexts": entry.get("contexts", []),
        "source_type": entry["source_type"],
        "id": entry["id"],
    }


def compute_ragas_scores(results: list[dict[str, Any]]) -> dict[str, float]:
    """Compute RAGAS metrics over evaluation results.

    Metrics:
    - faithfulness: is the answer grounded in the retrieved contexts?
    - answer_relevancy: does the answer address the question?
    - context_precision: are the retrieved contexts relevant to the question?
    - context_recall: do the retrieved contexts cover the ground truth?
    """
    try:
        from datasets import Dataset
        from ragas import evaluate
        from ragas.metrics import (
            answer_relevancy,
            context_precision,
            context_recall,
            faithfulness,
        )
    except ImportError:
        logger.error(
            "RAGAS not installed. Run: pip install -r requirements-eval.txt"
        )
        sys.exit(1)

    eval_data = {
        "question": [r["question"] for r in results],
        "answer": [r["answer"] for r in results],
        "contexts": [r["contexts"] or r["reference_contexts"] for r in results],
        "ground_truth": [r["ground_truth"] for r in results],
    }

    dataset = Dataset.from_dict(eval_data)

    scores = evaluate(
        dataset,
        metrics=[faithfulness, answer_relevancy, context_precision, context_recall],
    )

    return {k: round(float(v), 4) for k, v in scores.items() if isinstance(v, (int, float))}


def compute_offline_scores(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute lightweight offline metrics without running the pipeline.

    Validates the dataset and computes coverage statistics.
    """
    stats = {
        "total_entries": len(entries),
        "by_source_type": {},
        "by_difficulty": {},
        "by_reasoning": {},
        "has_contexts": 0,
        "unanswerable": 0,
    }

    for e in entries:
        st = e["source_type"]
        stats["by_source_type"][st] = stats["by_source_type"].get(st, 0) + 1

        diff = e.get("metadata", {}).get("difficulty", "unknown")
        stats["by_difficulty"][diff] = stats["by_difficulty"].get(diff, 0) + 1

        reason = e.get("metadata", {}).get("reasoning", "unknown")
        stats["by_reasoning"][reason] = stats["by_reasoning"].get(reason, 0) + 1

        if e.get("contexts"):
            stats["has_contexts"] += 1
        if e["source_type"] == "none":
            stats["unanswerable"] += 1

    return stats


async def run_online_eval(
    entries: list[dict[str, Any]],
    *,
    graph_enabled: bool | None = None,
) -> tuple[list[dict[str, Any]], dict[str, float]]:
    """Run full online evaluation with the Nexus pipeline.

    ``graph_enabled`` overrides ``settings.graph.enabled`` at pipeline
    construction time — use it to A/B the graph retriever without editing
    config.yaml. ``None`` means "use whatever the config says".
    """
    os.environ.setdefault(
        "DK_CONFIG_PATH",
        str(Path(__file__).parent.parent.parent / "config.yaml"),
    )

    from app.config import load_settings
    from app.providers.registry import ProviderRegistry
    from app.query import QueryOrchestrator
    from app.search.pipeline import SearchPipeline

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    settings = load_settings()
    engine = create_async_engine(settings.database.url, echo=False)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    registry = ProviderRegistry(settings.providers)
    orchestrator = QueryOrchestrator(registry, settings)

    results: list[dict[str, Any]] = []

    graph_flag = settings.graph.enabled if graph_enabled is None else graph_enabled

    async with session_factory() as db:
        pipeline = SearchPipeline(
            db, registry, settings.search,
            session_factory=session_factory,
            graph_enabled=graph_flag,
        )

        for i, entry in enumerate(entries):
            if entry["source_type"] == "none":
                results.append({
                    "question": entry["question"],
                    "answer": "",
                    "contexts": [],
                    "ground_truth": entry["ground_truth"],
                    "reference_contexts": [],
                    "source_type": entry["source_type"],
                    "id": entry["id"],
                })
                continue

            logger.info("[%d/%d] Evaluating: %s", i + 1, len(entries), entry["question"][:60])
            try:
                result = await run_pipeline_query(entry, pipeline, orchestrator)
                results.append(result)
            except Exception:
                logger.exception("Failed to evaluate entry %s", entry["id"])
                results.append({
                    "question": entry["question"],
                    "answer": "[ERROR]",
                    "contexts": [],
                    "ground_truth": entry["ground_truth"],
                    "reference_contexts": entry.get("contexts", []),
                    "source_type": entry["source_type"],
                    "id": entry["id"],
                })

    await registry.close()
    await engine.dispose()

    scores = compute_ragas_scores([r for r in results if r["answer"] != "[ERROR]"])
    return results, scores


def main() -> None:
    parser = argparse.ArgumentParser(description="Nexus evaluation harness")
    parser.add_argument("--source-type", help="Filter by source type")
    parser.add_argument("--output", "-o", help="Output JSON file path")
    parser.add_argument("--dry-run", action="store_true", help="Validate dataset only")
    parser.add_argument(
        "--graph",
        choices=("on", "off", "auto"),
        default="auto",
        help="Override graph retriever: on/off, or 'auto' to use config",
    )
    parser.add_argument(
        "--compare-graph",
        action="store_true",
        help="Run the dataset twice (graph off, then on) and report both RAGAS score sets",
    )
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    entries = load_dataset(source_type=args.source_type)
    logger.info("Loaded %d evaluation entries", len(entries))

    if args.dry_run:
        stats = compute_offline_scores(entries)
        output = {"mode": "dry_run", "dataset_stats": stats}
        print(json.dumps(output, indent=2))
        if args.output:
            Path(args.output).write_text(json.dumps(output, indent=2))
        return

    graph_override: bool | None
    if args.graph == "on":
        graph_override = True
    elif args.graph == "off":
        graph_override = False
    else:
        graph_override = None

    t0 = time.perf_counter()
    if args.compare_graph:
        logger.info("Running with graph OFF (baseline)...")
        r_off, s_off = asyncio.run(run_online_eval(entries, graph_enabled=False))
        logger.info("Running with graph ON...")
        r_on, s_on = asyncio.run(run_online_eval(entries, graph_enabled=True))
        elapsed = time.perf_counter() - t0
        output = {
            "mode": "online_compare_graph",
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "elapsed_seconds": round(elapsed, 2),
            "entries_evaluated": len(r_on),
            "baseline": {"ragas_scores": s_off, "entries_failed": sum(1 for r in r_off if r["answer"] == "[ERROR]")},
            "with_graph": {"ragas_scores": s_on, "entries_failed": sum(1 for r in r_on if r["answer"] == "[ERROR]")},
            "delta": {k: round(s_on.get(k, 0) - s_off.get(k, 0), 4) for k in s_off},
            "dataset_stats": compute_offline_scores(entries),
        }
    else:
        results, scores = asyncio.run(
            run_online_eval(entries, graph_enabled=graph_override)
        )
        elapsed = time.perf_counter() - t0
        output = {
            "mode": "online",
            "graph_enabled": graph_override,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "elapsed_seconds": round(elapsed, 2),
            "entries_evaluated": len(results),
            "entries_failed": sum(1 for r in results if r["answer"] == "[ERROR]"),
            "ragas_scores": scores,
            "dataset_stats": compute_offline_scores(entries),
        }

    print(json.dumps(output, indent=2))
    if args.output:
        Path(args.output).write_text(json.dumps(output, indent=2))
        logger.info("Results written to %s", args.output)


if __name__ == "__main__":
    main()
