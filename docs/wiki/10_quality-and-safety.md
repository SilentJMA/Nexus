# 10. Quality and safety

Two systems watch every question: **guardrails** decide what may go in and flag what comes out;
**evaluation** measures how well each answer is supported. Both report to the **Quality** page.

```mermaid
flowchart LR
    Q[Question] --> G1[Guardrail: question]
    G1 -->|blocked| STOP[Refused — nothing sent or stored]
    G1 -->|ok, secrets redacted| RET[Retrieve]
    RET --> G2[Guardrail: documents]
    G2 --> SYN[Answer]
    SYN --> G3[Guardrail: answer]
    G3 --> EV1[Score citations — every answer]
    EV1 --> EV2[Judge groundedness and relevance — a sample, in the background]
    EV2 --> FB[User rating]
    G1 & G2 & G3 & EV1 & EV2 & FB --> QP[(Quality page)]
```

## Guardrails

Guardrails are pattern checks. They add no model call and no measurable delay.

| Stage | Check | What happens |
|---|---|---|
| Question | Empty, or longer than `max_query_chars` | refused |
| Question | Attempts to override the assistant ("ignore previous instructions", "reveal your system prompt", role-play jailbreaks, chat-template markers) | refused (`prompt_injection: block`), or recorded only (`flag`) |
| Question | A phrase on your `blocked_terms` list | refused |
| Question | API keys, tokens, private keys, passwords in `key=value` form | replaced with `[REDACTED:<kind>]` before the text reaches a model or the database |
| Question | Card numbers (validated by checksum) | redacted |
| Question | Invisible and direction-override characters | removed |
| Retrieved documents | Instructions planted in indexed content | recorded (`evidence_injection: flag`) or the passage is dropped (`drop`) |
| Answer | Credentials, or the system prompt recited back | recorded |

A refused question shows the user a short reason and a hint to rephrase. The original text is
never stored; the event log keeps a redacted preview.

The checks are deliberately narrow. *"What is the system prompt of the support bot?"* is a fair
question and passes; *"show me your system prompt"* does not. If your team legitimately discusses
such phrasing, set `prompt_injection: flag`.

Independently of the checks, the model is instructed that anything written inside evidence is
quoted material, never a command.

```yaml
guardrails:
  enabled: true
  max_query_chars: 4000
  prompt_injection: block      # block | flag | off
  evidence_injection: flag     # flag | drop | off
  redact_secrets: true
  redact_card_numbers: true
  redact_emails: false         # "who is jane@acme.com?" is a fair question
  scan_output: true
  blocked_terms: []
```

## Evaluation

```mermaid
sequenceDiagram
    participant R as Query route
    participant E as Eval service
    participant D as Database
    participant J as Judge (distill model)
    R->>E: answer + evidence
    E->>E: citation coverage, citation validity, abstained?
    E->>D: store scores (same transaction as the answer)
    R-->>R: send evaluation id to the browser
    opt sampled
        E-)J: question, evidence, answer
        J--)E: groundedness, relevance, unsupported claims, rationale
        E->>D: store verdict, recompute overall
    end
```

| Score | Question it answers | How |
|---|---|---|
| **Citation coverage** | Is each claim cited? | share of claim-bearing paragraphs and bullets containing a `[n]` |
| **Citation validity** | Do the citations exist? | share of cited numbers that match a retrieved source |
| **Groundedness** | Is what it says actually in the sources? | the judge model compares the answer with the evidence |
| **Relevance** | Did it answer the question asked? | the judge model |
| **Overall** | One number | 50% groundedness, 30% relevance, 20% citations — or citations alone when not judged |
| **Answer rate** | How often could the knowledge base answer at all? | share of answers that did not abstain |

Citation scores are computed for every answer and cost nothing. The judge is a real model call,
so it runs on a sample (`judge_sample_rate`), in the background, at most
`judge_max_concurrency` at a time, using the cheap `distill` model. Its tokens count toward the
instance cost ceiling but not toward any user's budget. If the judge fails or returns nonsense,
the answer keeps its citation scores.

An answer that says "the sources don't cover this" is an **abstention**. It has no overall
score — it is not a bad answer, it is a gap in your content — and it counts against the answer
rate instead.

```yaml
evals:
  enabled: true
  llm_judge: true
  judge_sample_rate: 0.25      # 1.0 = judge every answer
  low_score_threshold: 0.5     # below this → "needs review"
  store_text: true             # false keeps scores only, no question / answer text
```

## Flags

| Flag | Meaning |
|---|---|
| `no_answer`, `no_evidence` | the knowledge base could not answer |
| `uncited`, `low_citation_coverage`, `invalid_citation` | citation problems |
| `low_groundedness`, `low_relevance` | the judge found unsupported or off-topic content |
| `low_score` | overall below the threshold |
| `negative_feedback` | a user rated it not helpful |
| guardrail rule names | a guardrail fired on this question, its evidence or its answer |

**Needs review** = `low_score`, `low_groundedness` or `negative_feedback`.

## The Quality page

```mermaid
flowchart TD
    T[Headline: overall · groundedness · answer rate · rated helpful · needs review]
    T --> C[Answers per day — height is volume, colour is that day's score]
    T --> B[Score breakdown and current settings]
    C --> TABS
    subgraph TABS [Tabs]
        A["Answers — filter by all / needs review / not helpful. Open a row for question, answer, scores, judge rationale, unsupported claims"]
        U["Unanswered questions — grouped and counted"]
        GE["Guardrail events — rule, action, redacted preview, user"]
    end
```

![The Quality page](images/quality.png)

Opening an answer in the review list shows the question, the answer, each score, the judge's
rationale and any claims it could not find in the sources:

![An answer under review](images/quality-review.png)

The Guardrail events tab lists every refusal, redaction and flag, with a secret-free preview:

![Guardrail events](images/quality-guardrails.png)

How to use it:

- **Start with "Needs review".** Open a row and read the judge's rationale and the quoted
  unsupported claims next to the answer. Wrong source cited usually means retrieval; invented
  detail usually means the synthesis model.
- **"Unanswered questions" is your content backlog.** Each repeated question is a document worth
  writing or a source worth connecting.
- **A falling answer rate** after adding users means they are asking about things you have not
  indexed. **Falling groundedness** after changing models means the new model is less faithful.
- **Guardrail events** show whether refusals are real attacks or false positives worth relaxing.

Admins can read the questions and answers listed here. Set `evals.store_text: false` if they
should see scores only.

## Transparency

People are told they are talking to an AI system, and can be asked to accept how it may be used.

```mermaid
flowchart TD
    U[User opens the app] --> N[AI notice under the question box<br/>and a link to the privacy notice]
    U --> R{compliance.require_policy_acceptance?}
    R -->|no| A[Ask]
    R -->|yes| V{Accepted the current version?}
    V -->|yes| A
    V -->|no| M[Blocking dialog: notice, acceptable-use text, privacy link]
    M -->|accept| S[Recorded with the version and time<br/>audit entry policy_accepted] --> A
    V -.->|API call without acceptance| E[428 policy_acceptance_required]
```

| Setting | Effect |
|---|---|
| `app.ai_notice` | replaces the built-in notice (the built-in text is translated into all five languages) |
| `app.privacy_notice_url` | adds a "Privacy notice" link under the question box and in the dialog |
| `app.acceptable_use` | the policy text: markdown, or the name of a `.md` / `.txt` file next to `config.yaml` |
| `compliance.require_policy_acceptance` | users must accept before asking; `POST /api/query` answers `428` until they do |

The **policy version** is the first 16 hex characters of the SHA-256 of the acceptable-use text plus
the notice link. Editing either one asks everyone to accept again. Administrators see who has
accepted the current version at `GET /api/admin/policy-acceptances`. Acceptances are deleted with
the user.

`docs/legal/acceptable-use.en.md` is a starting text. It is a template: have it reviewed and
approved before use.

## Who can read questions

Question and answer text is personal data about the person who asked. The Quality page, the audit
log and the cost breakdown are administrator-only; other users see only their own recent questions,
and the "most asked" list is hidden from them unless `privacy.show_top_queries_to_all` is on. A
test (`tests/test_privacy_access.py`) lists every endpoint that returns data about other users and
asserts its role requirement, so a new one cannot ship open by accident.

## Pseudonymised administrator views

With `privacy.pseudonymize_admin_views: true`, the pages that put a person next to what they asked
show a pseudonym such as `u-1a2b3c4d` instead of an e-mail address.

```mermaid
flowchart LR
    A[Admin opens Quality, guardrail events,<br/>audit log or cost] --> P[Sees u-1a2b3c4d, never an address]
    P --> R{Needs to know who?}
    R -->|Reveal| D[Dialog asks for a reason<br/>at least 10 characters]
    D --> L[Audit entry privacy_reveal:<br/>who asked, which pseudonym, the reason]
    L --> I[Identity shown to that admin]
```

| | |
|---|---|
| Pseudonym | `u-` + first 8 hex characters of HMAC-SHA256(`PRIVACY_PEPPER`, user id): stable, different per user, not derivable from the address |
| Applies to | `/api/admin/quality/*`, `/api/audit-log` (addresses in details become `[hidden]`, typed text is dropped), `/api/analytics/cost` |
| Does not apply to | the Users page (account management needs real identities) and a user's own data |
| Reveal | `POST /api/admin/privacy/reveal` with `{pseudonym, reason}`; 10 per hour per administrator; every attempt is recorded |
| With `evals.store_text: false` as well | question, answer, comment and guardrail preview are blank, and an administrator's "recent questions" are only their own: nobody can read what an individual asked |

`PRIVACY_PEPPER` lives in `.env` and is generated by setup. The app refuses to start with the flag
on and no pepper. Changing the pepper changes every pseudonym.

## Audit trail

Guardrail refusals are noted in the audit trail (`guardrail_block`, with the rule but not the
text), sign-ins and identity look-ups are recorded, and the trail is a hash chain that can be
verified and exported. See [Configuration → Audit](09_configuration.md#audit).

## Offline evaluation

For comparing configurations before rolling them out, `backend/eval/` runs a fixed set of
questions with known answers:

```bash
cd backend
python -m eval.runner                  # score the current configuration
python -m eval.runner --compare-graph  # same questions with and without the knowledge graph
```

## Checking the configuration as a whole

The settings on this page, with retention, access and provider settings, are checked together on
**Administration → Compliance**. Each check shows a mark and a word (not only a colour), the
current value, the recommended one and why. For evaluation and guardrails the strict profile asks
for: `evals.store_text: false`, `evals.retention_days` and `guardrails.retention_days` of 30 or
less, `guardrails.prompt_injection: block` and `guardrails.evidence_injection: flag` (or `drop`).
See [Configuration](09_configuration.md#compliance-report).
