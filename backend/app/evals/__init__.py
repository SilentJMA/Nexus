"""Per-answer quality evaluation.

``score_answer`` (heuristics, free, every answer) and ``judge_answer`` (LLM,
sampled, background) produce the numbers; ``EvalService`` persists them and
owns the background judge queue. The admin console reads them back through
``QualityRepository``.
"""

from app.evals.judge import JudgeResult, judge_answer, parse_judge_reply
from app.evals.scoring import HeuristicScores, overall_score, score_answer
from app.evals.service import EvalService

__all__ = [
    "EvalService",
    "HeuristicScores",
    "JudgeResult",
    "judge_answer",
    "overall_score",
    "parse_judge_reply",
    "score_answer",
]
