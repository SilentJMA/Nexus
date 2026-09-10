"""Dataset validation tests — run without external dependencies.

These tests verify the golden QA dataset structure and coverage
without requiring RAGAS, DeepEval, or a running backend.

Usage:
    pytest tests/eval/test_eval_dataset.py -v
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

GOLDEN_QA_PATH = Path(__file__).parent.parent.parent / "eval" / "golden_qa.json"


@pytest.fixture(scope="module")
def dataset() -> list[dict]:
    with open(GOLDEN_QA_PATH) as f:
        data = json.load(f)
    return data["entries"]


def test_dataset_minimum_size(dataset: list[dict]) -> None:
    assert len(dataset) >= 50, f"Expected ≥50 entries, got {len(dataset)}"


def test_all_entries_have_required_fields(dataset: list[dict]) -> None:
    required = {"id", "question", "ground_truth", "contexts", "source_type"}
    for entry in dataset:
        missing = required - set(entry.keys())
        assert not missing, f"Entry {entry.get('id', '?')} missing fields: {missing}"


def test_unique_ids(dataset: list[dict]) -> None:
    ids = [e["id"] for e in dataset]
    assert len(ids) == len(set(ids)), f"Duplicate IDs found: {[i for i in ids if ids.count(i) > 1]}"


def test_source_type_coverage(dataset: list[dict]) -> None:
    source_types = {e["source_type"] for e in dataset}
    expected = {"slack", "code", "wiki", "custom"}
    missing = expected - source_types
    assert not missing, f"Missing source types: {missing}"


def test_source_type_distribution(dataset: list[dict]) -> None:
    counts: dict[str, int] = {}
    for e in dataset:
        st = e["source_type"]
        counts[st] = counts.get(st, 0) + 1

    for st in ("slack", "code", "wiki", "custom"):
        assert counts.get(st, 0) >= 5, f"Source type '{st}' has only {counts.get(st, 0)} entries (need ≥5)"


def test_difficulty_coverage(dataset: list[dict]) -> None:
    difficulties = {e.get("metadata", {}).get("difficulty") for e in dataset}
    expected = {"easy", "medium", "hard"}
    missing = expected - difficulties
    assert not missing, f"Missing difficulty levels: {missing}"


def test_reasoning_type_coverage(dataset: list[dict]) -> None:
    reasoning = {e.get("metadata", {}).get("reasoning") for e in dataset}
    assert "direct_extraction" in reasoning, "Missing direct_extraction reasoning type"
    assert "synthesis" in reasoning, "Missing synthesis reasoning type"
    assert "multi_hop" in reasoning, "Missing multi_hop reasoning type"


def test_unanswerable_entries_exist(dataset: list[dict]) -> None:
    unanswerable = [e for e in dataset if e["source_type"] == "none"]
    assert len(unanswerable) >= 2, f"Expected ≥2 unanswerable entries, got {len(unanswerable)}"


def test_unanswerable_entries_have_no_contexts(dataset: list[dict]) -> None:
    for e in dataset:
        if e["source_type"] == "none":
            assert e["contexts"] == [], f"Unanswerable entry {e['id']} should have empty contexts"


def test_answerable_entries_have_contexts(dataset: list[dict]) -> None:
    for e in dataset:
        if e["source_type"] != "none":
            assert len(e["contexts"]) > 0, f"Entry {e['id']} should have at least one context"


def test_questions_are_non_empty(dataset: list[dict]) -> None:
    for e in dataset:
        assert e["question"].strip(), f"Entry {e['id']} has empty question"
        assert e["question"].endswith("?"), f"Entry {e['id']} question should end with '?'"


def test_ground_truths_are_non_empty(dataset: list[dict]) -> None:
    for e in dataset:
        assert len(e["ground_truth"]) >= 10, f"Entry {e['id']} ground_truth too short"
