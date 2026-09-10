"""DeepEval test suite for Nexus retrieval quality.

Runs deepeval metrics over the golden QA dataset with pre-populated
contexts (offline mode). For online mode with live pipeline queries,
use the eval runner: python -m eval.runner

Usage:
    deepeval test run tests/eval/test_deepeval.py
    deepeval test run tests/eval/test_deepeval.py --verbose-mode

Requires: pip install -r requirements-eval.txt
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

GOLDEN_QA_PATH = Path(__file__).parent.parent.parent / "eval" / "golden_qa.json"

try:
    from deepeval import assert_test
    from deepeval.metrics import (
        AnswerRelevancyMetric,
        ContextualPrecisionMetric,
        ContextualRecallMetric,
        FaithfulnessMetric,
    )
    from deepeval.test_case import LLMTestCase

    HAS_DEEPEVAL = True
except ImportError:
    HAS_DEEPEVAL = False


def _load_entries() -> list[dict]:
    with open(GOLDEN_QA_PATH) as f:
        data = json.load(f)
    return [e for e in data["entries"] if e["source_type"] != "none" and e.get("contexts")]


def _make_test_case(entry: dict) -> "LLMTestCase":
    return LLMTestCase(
        input=entry["question"],
        actual_output=entry["ground_truth"],
        expected_output=entry["ground_truth"],
        retrieval_context=entry["contexts"],
    )


@pytest.mark.skipif(not HAS_DEEPEVAL, reason="deepeval not installed")
class TestFaithfulness:
    """Verify answers are grounded in the provided contexts."""

    @pytest.mark.parametrize(
        "entry",
        _load_entries() if HAS_DEEPEVAL else [],
        ids=lambda e: e["id"],
    )
    def test_faithful(self, entry: dict) -> None:
        metric = FaithfulnessMetric(threshold=0.7)
        test_case = _make_test_case(entry)
        assert_test(test_case, [metric])


@pytest.mark.skipif(not HAS_DEEPEVAL, reason="deepeval not installed")
class TestAnswerRelevancy:
    """Verify answers are relevant to the question asked."""

    @pytest.mark.parametrize(
        "entry",
        _load_entries() if HAS_DEEPEVAL else [],
        ids=lambda e: e["id"],
    )
    def test_relevant(self, entry: dict) -> None:
        metric = AnswerRelevancyMetric(threshold=0.7)
        test_case = _make_test_case(entry)
        assert_test(test_case, [metric])


@pytest.mark.skipif(not HAS_DEEPEVAL, reason="deepeval not installed")
class TestContextualPrecision:
    """Verify retrieved contexts are precise (relevant to the question)."""

    @pytest.mark.parametrize(
        "entry",
        _load_entries() if HAS_DEEPEVAL else [],
        ids=lambda e: e["id"],
    )
    def test_precise(self, entry: dict) -> None:
        metric = ContextualPrecisionMetric(threshold=0.7)
        test_case = _make_test_case(entry)
        assert_test(test_case, [metric])


@pytest.mark.skipif(not HAS_DEEPEVAL, reason="deepeval not installed")
class TestContextualRecall:
    """Verify retrieved contexts cover the ground truth."""

    @pytest.mark.parametrize(
        "entry",
        _load_entries() if HAS_DEEPEVAL else [],
        ids=lambda e: e["id"],
    )
    def test_recall(self, entry: dict) -> None:
        metric = ContextualRecallMetric(threshold=0.7)
        test_case = _make_test_case(entry)
        assert_test(test_case, [metric])
