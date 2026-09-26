"""Unit tests for the conversation-history budget applied before synthesis."""

from __future__ import annotations

from app.query.orchestrator import _budget_history


def _turns(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"role": role, "content": content} for role, content in pairs]


def test_history_within_budget_is_unchanged() -> None:
    hist = _turns(("user", "q1"), ("assistant", "a1"), ("user", "q2"), ("assistant", "a2"))
    assert _budget_history(hist, 1_000) == hist


def test_oldest_turns_are_dropped_first() -> None:
    hist = _turns(("user", "u" * 40), ("assistant", "a" * 40), ("user", "q" * 10), ("assistant", "b" * 10))
    kept = _budget_history(hist, 30)
    assert [m["content"] for m in kept] == ["q" * 10, "b" * 10]


def test_newest_turn_over_budget_is_clipped_not_dropped() -> None:
    long_answer = "word " * 400  # 2000 chars
    hist = _turns(("user", "explain the deploy"), ("assistant", long_answer))
    kept = _budget_history(hist, 500)
    # The follow-up still sees the question and the start of the answer.
    assert [m["role"] for m in kept] == ["user", "assistant"]
    assert kept[0]["content"] == "explain the deploy"
    assert kept[1]["content"].startswith("word word")
    assert sum(len(m["content"]) for m in kept) <= 500 + len(" …")


def test_reply_without_its_question_is_dropped() -> None:
    hist = _turns(("assistant", "orphaned reply"), ("user", "q"), ("assistant", "a"))
    assert _budget_history(hist, 1_000) == _turns(("user", "q"), ("assistant", "a"))


def test_result_always_starts_on_a_user_turn() -> None:
    hist = _turns(("user", "x" * 100), ("assistant", "short"), ("user", "next"), ("assistant", "ok"))
    kept = _budget_history(hist, 20)
    assert kept[0]["role"] == "user"
    assert [m["content"] for m in kept] == ["next", "ok"]


def test_zero_budget_sends_no_history() -> None:
    assert _budget_history(_turns(("user", "q"), ("assistant", "a")), 0) == []
