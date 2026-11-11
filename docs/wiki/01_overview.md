# 1. Overview

Nexus gives a team one place to ask questions about everything it has written down. It syncs
content from the tools the team already uses, indexes it for both keyword and semantic search,
and answers questions in plain language with numbered citations back to the source.

It is self-hosted: your documents, your database, your choice of language model — including
models that run entirely on your own hardware.

## What it does

```mermaid
flowchart LR
    subgraph Sources
        SL[Slack]
        GH[GitHub]
        CF[Confluence / Notion / web pages]
        JR[Jira / Linear]
        GD[Google Drive / documents]
        AV[Audio / video recordings]
    end
    subgraph Nexus
        SY[Sync and index]
        DB[(PostgreSQL + pgvector)]
        SE[Hybrid search]
        AN[Answer with citations]
        QA[Evaluate and guard]
    end
    SL & GH & CF & JR & GD & AV --> SY --> DB --> SE --> AN --> QA
    AN --> UI[Web UI]
    AN --> API[REST API]
    AN --> MCP[MCP server]
```

| Capability | In short |
|---|---|
| **Multi-source sync** | Slack, GitHub, Confluence, Notion, Jira, Linear, Google Drive, web pages and uploaded files, each on its own schedule, incrementally |
| **Audio and video** | Uploaded recordings are transcribed — on your own machine by default — and searched like documents, with timestamps |
| **Hybrid search** | Up to seven retrievers (vector, full-text, code, Slack, wiki, thread summaries, optional knowledge graph) fused by rank, then reranked by a model |
| **Cited answers** | Streamed answers where every claim points at a numbered source |
| **Any model** | Anthropic, OpenAI, OpenRouter, Ollama or LM Studio, chosen separately for embedding, summarising, reranking and answering |
| **Projects and roles** | Sources are grouped into projects; users are admin, member or viewer |
| **Answer evaluation** | Every answer is scored; a sample is graded by a second model; users rate answers; admins review the results |
| **Guardrails** | Injection attempts are refused, pasted secrets are redacted, planted instructions in documents are flagged |
| **Cost and rate control** | Per-role request limits, per-user token budgets, an instance-wide daily spending ceiling |
| **Operations** | Encrypted source credentials, nightly backups, Prometheus metrics and Grafana dashboards, one-command install and update |
| **Five languages** | English, French, Spanish, German and Arabic (right-to-left) |

## The parts

```mermaid
flowchart TB
    B[Browser] -->|"/ and /api/*"| F[Frontend — Next.js]
    F -->|"forwards /api/*"| K[Backend — FastAPI]
    K --> P[(PostgreSQL 17 + pgvector)]
    K --> R[(Redis 7)]
    K --> L[LLM providers]
    K --> X[External sources]
    T[Other tools] -->|REST / MCP| K
```

| Part | Technology | Job |
|---|---|---|
| Frontend | Next.js 15, React 19, Tailwind CSS 4 | The web UI. The browser only ever talks to this origin; `/api/*` is forwarded to the backend |
| Backend | Python 3.12, FastAPI, SQLAlchemy (async) | API, search, synthesis, sync scheduler, evaluation |
| Database | PostgreSQL 17 with pgvector and pg_trgm | Documents, vectors, users, projects, history, evaluations |
| Cache | Redis 7 (optional on a laptop) | Rate limits, token budgets, embedding and answer caches |

## Three ways to use it

- **Web UI** — ask questions, manage sources and projects, review quality.
- **REST API** — everything the UI does, authenticated with an API key. See [7. API](07_api.md).
- **MCP server** — exposes search tools (`search`, `search_slack`, `search_code`, `search_wiki`,
  `who_knows`, `recent_prs`, `ripgrep_code`) to any MCP-compatible client:
  `python -m app.mcp` from `backend/`. With project scoping on it needs `NEXUS_MCP_API_KEY` and
  searches as that key's user.

## Getting started

```bash
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG/cerebras-knowledge
./setup.sh            # macOS / Linux — on a Mac you can double-click Nexus.command instead
```

On Windows, double-click `Nexus.bat`. Details, requirements and production setup are in
[9. Install and configure](09_configuration.md).
