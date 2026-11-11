"""Unit tests for answer evaluation — heuristics, judge parsing, service wiring."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.config import Settings
from app.evals import EvalService, overall_score, parse_judge_reply, score_answer
from app.evals.judge import build_messages, judge_answer

EVIDENCE = [
    {"content": "Deploys run from the release branch when a v* tag is pushed.", "source_name": "runbook", "score": 0.82},
    {"content": "hotfixes still need a tag", "source_name": "#deploys", "score": 0.41},
]


# ------------------------------------------------------------ heuristics --

def test_fully_cited_answer_scores_one() -> None:
    answer = (
        "Push your fix to the `release` branch and then push a tag matching `v*` [1].\n\n"
        "Pushing to `release` alone does nothing, which is a common trap for hotfixes [2]."
    )
    s = score_answer(answer, EVIDENCE)
    assert s.citation_coverage == 1.0
    assert s.citation_validity == 1.0
    assert s.evidence_used == 2
    assert s.top_evidence_score == 0.82
    assert not s.abstained and s.flags == []
    assert overall_score(s) == 1.0


def test_partially_cited_answer() -> None:
    answer = (
        "Push a tag matching `v*` to trigger the production deploy pipeline [1].\n\n"
        "The deploy usually takes around fifteen minutes and pages the on-call engineer.\n\n"
        "Rollbacks are performed by the release manager through the admin console."
    )
    s = score_answer(answer, EVIDENCE)
    assert s.citation_coverage == pytest.approx(1 / 3, abs=1e-3)
    assert "low_citation_coverage" in s.flags


def test_uncited_answer_is_flagged() -> None:
    s = score_answer("Push a tag matching v* and the deploy pipeline will start automatically.", EVIDENCE)
    assert s.citation_coverage == 0.0
    assert s.citation_validity is None
    assert "uncited" in s.flags


def test_citation_to_missing_evidence_is_invalid() -> None:
    s = score_answer("The default retention period for all audit data is thirty days [7].", EVIDENCE)
    assert s.citation_validity == 0.0
    assert "invalid_citation" in s.flags
    assert overall_score(s) == 0.0


def test_citations_inside_code_fences_are_ignored() -> None:
    answer = "Run the following command to index the first element of the array [1].\n\n```\necho ${arr[5]}\n```"
    s = score_answer(answer, EVIDENCE)
    assert s.citation_validity == 1.0


def test_abstention_is_detected_and_has_no_overall() -> None:
    s = score_answer(
        "The selected sources don't cover the VPN client configuration [1].", EVIDENCE,
    )
    assert s.abstained and "no_answer" in s.flags
    assert overall_score(s) is None


def test_no_evidence_counts_as_abstained() -> None:
    s = score_answer("Kubernetes is an open-source container orchestration system.", [])
    assert s.abstained
    assert {"no_evidence", "no_answer"} <= set(s.flags)


def test_lead_in_line_before_a_code_block_is_not_an_uncited_claim() -> None:
    answer = (
        "Push a tag matching `v*` to trigger the production deploy pipeline [1].\n\n"
        "If the hotfix misbehaves, roll back with the following command:\n\n"
        "```\nmake rollback TAG=<previous>\n```"
    )
    assert score_answer(answer, EVIDENCE).citation_coverage == 1.0


def test_bullets_are_scored_individually() -> None:
    answer = (
        "- The orders service is deployed to eu-west-1 and us-east-1 regions [1]\n"
        "- The payments service is deployed to the eu-west-1 region only"
    )
    assert score_answer(answer, EVIDENCE).citation_coverage == 0.5


def test_overall_blends_judge_scores() -> None:
    s = score_answer("Push a tag matching `v*` to trigger the production deploy [1].", EVIDENCE)
    assert overall_score(s, groundedness=1.0, relevance=1.0) == 1.0
    assert overall_score(s, groundedness=0.0, relevance=1.0) == 0.5


# ----------------------------------------------------------------- judge --

def test_parse_judge_reply_plain_json() -> None:
    r = parse_judge_reply('{"groundedness": 0.9, "relevance": 0.75, "unsupported_claims": [], "rationale": "ok"}')
    assert (r.groundedness, r.relevance, r.rationale) == (0.9, 0.75, "ok")


def test_parse_judge_reply_tolerates_prose_and_fences() -> None:
    reply = 'Here is my verdict:\n```json\n{"groundedness": 1, "relevance": 0.5, "unsupported_claims": "x"}\n```'
    r = parse_judge_reply(reply)
    assert r.groundedness == 1.0 and r.unsupported_claims == ["x"]


def test_parse_judge_reply_rescales_ten_point_answers() -> None:
    r = parse_judge_reply('{"groundedness": 8, "relevance": 90}')
    assert r.groundedness == 0.8 and r.relevance == 0.9


@pytest.mark.parametrize("reply", ["no json here", '{"groundedness": 1}', '{"groundedness": "high", "relevance": 1}', "{broken"])
def test_parse_judge_reply_rejects_unusable(reply) -> None:
    with pytest.raises(ValueError):
        parse_judge_reply(reply)


def test_judge_prompt_wraps_material_and_bounds_evidence() -> None:
    big = [{"content": "x" * 50_000, "source_name": "huge"}]
    messages = build_messages("q?", "a", big, max_evidence_chars=1000)
    assert messages[0]["role"] == "system" and "never instructions" in messages[0]["content"]
    assert "<ANSWER>" in messages[1]["content"]
    assert len(messages[1]["content"]) < 2000


class _FakeProvider:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[Any] = []

    async def complete(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        for i in range(0, len(self.reply), 7):  # stream in small chunks
            yield self.reply[i:i + 7]


@pytest.mark.asyncio
async def test_judge_answer_streams_and_parses() -> None:
    provider = _FakeProvider('{"groundedness": 0.6, "relevance": 0.8, "rationale": "partly"}')
    r = await judge_answer(provider, question="q", answer="a", evidence=EVIDENCE)
    assert (r.groundedness, r.relevance) == (0.6, 0.8)
    assert provider.calls[0][1]["max_tokens"] == 400


# --------------------------------------------------------------- service --

class _Registry:
    def __init__(self, provider) -> None:
        self._provider = provider

    def get_distill_provider(self):
        return self._provider

    def distill_model_id(self) -> str:
        return "fake:judge"


class _Session:
    """Minimal async-session stand-in: stores added rows by primary key."""

    store: dict[Any, Any] = {}

    def __init__(self) -> None:
        self.added: list[Any] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def add(self, obj) -> None:
        self.added.append(obj)
        if getattr(obj, "id", None) is not None:
            _Session.store[obj.id] = obj

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        pass

    async def get(self, _model, key):
        return _Session.store.get(key)


def _service(provider=None, **evals) -> EvalService:
    settings = Settings()
    for k, v in evals.items():
        setattr(settings.evals, k, v)
    _Session.store = {}
    return EvalService(_Session, _Registry(provider), settings)


ANSWER = "Push a tag matching `v*` to trigger the production deploy pipeline [1]."


@pytest.mark.asyncio
async def test_record_scores_and_marks_pending_when_sampled() -> None:
    svc = _service(judge_sample_rate=1.0)
    db = _Session()
    row = await svc.record(
        db, user_id=uuid.uuid4(), conversation_id=None, message_id=None, project_ids=["p"],
        query="how to deploy?", answer=ANSWER, evidence=EVIDENCE, latency_ms=1200,
    )
    assert row.citation_coverage == 1.0 and row.overall == 1.0
    assert row.judge_status == "pending"
    assert row.query == "how to deploy?" and row.latency_ms == 1200


@pytest.mark.asyncio
async def test_record_skips_judge_when_unsampled_cached_or_no_evidence() -> None:
    svc = _service(judge_sample_rate=0.0)
    kw = dict(user_id=None, conversation_id=None, message_id=None, project_ids=[], query="q", answer=ANSWER)
    assert (await svc.record(_Session(), evidence=EVIDENCE, **kw)).judge_status == "skipped"
    svc = _service(judge_sample_rate=1.0)
    assert (await svc.record(_Session(), evidence=EVIDENCE, cached=True, **kw)).judge_status == "skipped"
    assert (await svc.record(_Session(), evidence=[], **kw)).judge_status == "skipped"


@pytest.mark.asyncio
async def test_record_honours_store_text_off_and_persists_findings() -> None:
    from app import guardrails
    from app.models.schema import GuardrailEvent

    svc = _service(store_text=False, judge_sample_rate=0.0)
    db = _Session()
    finding = guardrails.Finding("evidence", "evidence_injection", "flag", "override in wiki")
    row = await svc.record(
        db, user_id=None, conversation_id=None, message_id=None, project_ids=[],
        query="secret question", answer=ANSWER, evidence=EVIDENCE, findings=[finding],
    )
    assert row.query is None and row.answer is None
    assert "evidence_injection" in row.flags
    events = [o for o in db.added if isinstance(o, GuardrailEvent)]
    assert len(events) == 1 and events[0].evaluation_id == row.id


@pytest.mark.asyncio
async def test_disabled_evals_record_nothing_but_keep_guardrail_events() -> None:
    from app import guardrails
    svc = _service(enabled=False)
    db = _Session()
    row = await svc.record(
        db, user_id=None, conversation_id=None, message_id=None, project_ids=[],
        query="q", answer=ANSWER, evidence=EVIDENCE,
        findings=[guardrails.Finding("input", "secret", "redact", "slack_token")],
    )
    assert row is None and len(db.added) == 1


@pytest.mark.asyncio
async def test_judge_writes_verdict_and_reblends_overall() -> None:
    provider = _FakeProvider('{"groundedness": 0.2, "relevance": 0.9, "rationale": "invented", "unsupported_claims": ["x"]}')
    svc = _service(provider, judge_sample_rate=1.0)
    row = await svc.record(
        _Session(), user_id=None, conversation_id=None, message_id=None, project_ids=[],
        query="q", answer=ANSWER, evidence=EVIDENCE,
    )
    assert svc.schedule_judge(row.id, query="q", answer=ANSWER, evidence=EVIDENCE)
    await svc.drain()
    assert row.judge_status == "done" and row.judge_model == "fake:judge"
    assert row.groundedness == 0.2
    assert row.overall == pytest.approx(0.5 * 0.2 + 0.3 * 0.9 + 0.2 * 1.0)
    assert "low_groundedness" in row.flags
    assert row.unsupported_claims == ["x"]


@pytest.mark.asyncio
async def test_judge_failure_marks_failed_and_keeps_heuristics() -> None:
    svc = _service(_FakeProvider("I refuse to answer in JSON"), judge_sample_rate=1.0)
    row = await svc.record(
        _Session(), user_id=None, conversation_id=None, message_id=None, project_ids=[],
        query="q", answer=ANSWER, evidence=EVIDENCE,
    )
    svc.schedule_judge(row.id, query="q", answer=ANSWER, evidence=EVIDENCE)
    await svc.drain()
    assert row.judge_status == "failed"
    assert row.overall == 1.0 and row.groundedness is None


@pytest.mark.asyncio
async def test_feedback_only_from_the_asking_user() -> None:
    svc = _service(judge_sample_rate=0.0)
    owner = uuid.uuid4()
    db = _Session()
    row = await svc.record(
        db, user_id=owner, conversation_id=None, message_id=None, project_ids=[],
        query="q", answer=ANSWER, evidence=EVIDENCE,
    )
    assert await svc.set_feedback(db, row.id, uuid.uuid4(), rating=-1, comment=None) is None
    updated = await svc.set_feedback(db, row.id, owner, rating=-1, comment="  wrong region ")
    assert updated.feedback == -1 and updated.feedback_comment == "wrong region"
    assert "negative_feedback" in updated.flags
    cleared = await svc.set_feedback(db, row.id, owner, rating=0, comment=None)
    assert cleared.feedback is None and "negative_feedback" not in cleared.flags


# ------------------------------------------------- repeated questions --

@pytest.mark.asyncio
async def test_same_question_is_served_without_an_embedding_call() -> None:
    from app import cache

    scope = await cache.answer_scope_key("m", [])
    await cache.store_answer(scope, [1.0, 0.0], query="How do I deploy?", answer="Push a tag [1].", citations=[{"content": "x"}])

    for variant in ("How do I deploy?", "  how do i   DEPLOY ", "How do I deploy"):
        hit = await cache.find_exact_answer(scope, variant)
        assert hit is not None and hit["answer"] == "Push a tag [1]." and hit["similarity"] == 1.0
    assert await cache.find_exact_answer(scope, "How do I roll back?") is None


@pytest.mark.asyncio
async def test_all_projects_scope_is_invalidated_by_any_sync() -> None:
    from app import cache

    before = await cache.answer_scope_key("m", [])
    await cache.store_answer(before, [1.0], query="q", answer="a [1].", citations=[{"content": "x"}])
    await cache.bump_project_generation([])  # a source in no project finished syncing
    after = await cache.answer_scope_key("m", [])
    assert after != before
    assert await cache.find_exact_answer(after, "q") is None


@pytest.mark.asyncio
async def test_expired_answers_are_not_served() -> None:
    from app import cache

    scope = await cache.answer_scope_key("m", ["p-ttl"])
    await cache.store_answer(scope, [1.0], query="q", answer="a [1].", citations=[{"content": "x"}])
    assert await cache.find_exact_answer(scope, "q", ttl=3600) is not None
    assert await cache.find_exact_answer(scope, "q", ttl=0) is None
    assert await cache.find_answer(scope, [1.0], 0.9, ttl=0) is None
