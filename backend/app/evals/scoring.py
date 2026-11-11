"""Heuristic answer scores — pure functions, no I/O.

These cost nothing, so they run on every answer. They cannot tell whether a
claim is *true*; they measure whether the answer is *checkable*: does it cite
its evidence, do the citations point at real items, did it abstain.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_CITATION = re.compile(r"\[(\d{1,3})\]")
_FENCE = re.compile(r"```.*?```", re.DOTALL)
_BULLET = re.compile(r"^\s*([-*+]|\d+[.)])\s+")

# Phrases the synthesis prompt steers the model towards when evidence is
# missing. Matching one in a short answer means "the KB could not answer".
_ABSTAIN = re.compile(
    r"(don'?t|do not|doesn'?t|does not|didn'?t|did not|not) (cover|contain|include|mention|answer|address|have)"
    r"|no (matching|relevant) (documents?|evidence|information|results?)"
    r"|(couldn'?t|could not|cannot|can'?t|unable to) find"
    r"|not (covered|found|available|documented) in"
    r"|no information (about|on|regarding)",
    re.IGNORECASE,
)

# Blocks shorter than this are connective tissue ("Roll back with:"), not claims.
_MIN_CLAIM_CHARS = 40


@dataclass(slots=True)
class HeuristicScores:
    # Share of claim-bearing blocks that carry at least one citation. None
    # when the answer has no claim blocks (or abstained).
    citation_coverage: float | None
    # Share of cited reference numbers that exist in the evidence list. None
    # when nothing was cited.
    citation_validity: float | None
    evidence_count: int
    evidence_used: int
    top_evidence_score: float | None
    abstained: bool
    flags: list[str] = field(default_factory=list)


def _claim_blocks(answer: str) -> list[str]:
    """Split an answer into paragraphs / bullets that plausibly state facts."""
    text = _FENCE.sub("", answer)
    blocks: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        lines = [ln for ln in para.splitlines() if ln.strip()]
        if not lines:
            continue
        if any(_BULLET.match(ln) for ln in lines):
            blocks.extend(ln.strip() for ln in lines)
        elif all(ln.lstrip().startswith("|") for ln in lines):
            blocks.append(" ".join(lines))  # a table is one block
        else:
            blocks.append(" ".join(ln.strip() for ln in lines))
    return [
        b for b in blocks
        # A line ending in ":" introduces a list, table or code block that follows;
        # it states nothing itself, so it is not held to the citation standard.
        if len(b) >= _MIN_CLAIM_CHARS and not b.startswith("#") and not b.rstrip().endswith(":")
    ]


def score_answer(answer: str, evidence: list[dict[str, Any]]) -> HeuristicScores:
    n_evidence = len(evidence)
    cited = [int(m) for m in _CITATION.findall(_FENCE.sub("", answer))]
    valid = [c for c in cited if 1 <= c <= n_evidence]

    abstained = (
        not answer.strip()
        or n_evidence == 0
        or (len(answer) < 600 and _ABSTAIN.search(answer) is not None)
    )

    blocks = _claim_blocks(answer)
    coverage: float | None = None
    if blocks and not abstained:
        coverage = sum(1 for b in blocks if _CITATION.search(b)) / len(blocks)

    validity = (len(valid) / len(cited)) if cited else None

    scores = [float(e["score"]) for e in evidence if isinstance(e.get("score"), (int, float))]

    flags: list[str] = []
    if n_evidence == 0:
        flags.append("no_evidence")
    if abstained:
        flags.append("no_answer")
    else:
        if not cited:
            flags.append("uncited")
        elif coverage is not None and coverage < 0.5:
            flags.append("low_citation_coverage")
    if validity is not None and validity < 1.0:
        flags.append("invalid_citation")

    return HeuristicScores(
        citation_coverage=round(coverage, 4) if coverage is not None else None,
        citation_validity=round(validity, 4) if validity is not None else None,
        evidence_count=n_evidence,
        evidence_used=len(set(valid)),
        top_evidence_score=round(max(scores), 6) if scores else None,
        abstained=abstained,
        flags=flags,
    )


def overall_score(
    h: HeuristicScores,
    *,
    groundedness: float | None = None,
    relevance: float | None = None,
) -> float | None:
    """Blend the available signals into one 0-1 number.

    With a judge verdict: groundedness dominates (a fluent, well-cited answer
    that misstates its evidence is the failure that matters most). Without:
    citations only. Abstentions have no overall score — they are counted
    separately as the answer rate, since "the KB has no such document" is a
    content gap, not a bad answer.
    """
    if h.abstained and groundedness is None:
        return None

    citation: float | None = None
    if h.citation_coverage is not None:
        citation = h.citation_coverage * (h.citation_validity if h.citation_validity is not None else 1.0)

    if groundedness is not None and relevance is not None:
        if citation is None:
            return round(0.6 * groundedness + 0.4 * relevance, 4)
        return round(0.5 * groundedness + 0.3 * relevance + 0.2 * citation, 4)
    return round(citation, 4) if citation is not None else None
