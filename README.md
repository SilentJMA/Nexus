# Nexus

A self-hosted knowledge base for teams. Nexus syncs Slack, code, wikis, tickets and documents,
searches them with both keywords and meaning, and answers questions in plain language with
numbered citations back to the source. Your data stays on your infrastructure, with the language
model of your choice — hosted or running entirely on your own hardware.

```mermaid
flowchart LR
    subgraph Your tools
        A[Slack]
        B[GitHub]
        C[Confluence · Notion · web]
        D[Jira · Linear]
        E[Google Drive · files · recordings]
    end
    A & B & C & D & E --> S[Sync and index]
    S --> DB[(PostgreSQL + pgvector)]
    Q([A question]) --> H[Hybrid search]
    DB --> H --> M[Answer with citations]
    M --> G[Evaluate and guard]
    M --> U[Web UI · REST API · MCP]
```

## Install

| You are on | Do this | You need |
|---|---|---|
| **macOS** | double-click **`Nexus.command`** | Homebrew (the launcher installs the rest after asking) |
| **Windows** | double-click **`Nexus.bat`** | Docker Desktop |
| **Linux** | `./setup.sh` | Docker, *or* Python 3.12+, Node 20+ and PostgreSQL with pgvector |
| **A server, for a team** | `./setup.sh --prod --hostname kb.example.com` | Linux, Docker, DNS pointing at the server, one LLM provider key |

```bash
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG/cerebras-knowledge
./setup.sh
```

Setup checks the machine, creates `.env` and `config.yaml` with generated secrets, installs or
builds, starts Nexus and prints the address. Open it, click **Create Admin Account**, and save
the API key it shows — it is shown once.

- **If something is missing, setup stops and says so**, with the exact command that fixes it on
  your system. Fix it and run setup again.
- **There is no database migration step.** The app updates its own schema whenever it starts.
- **Re-running is safe.** Existing configuration and secrets are never overwritten.

```
  ✗ The pgvector extension is not installed
      fix: brew install pgvector   (then: brew services restart postgresql@17)
  ! Redis is not running — the app works, but without rate limits or shared caches
      brew install redis && brew services start redis
```

Afterwards:

| Command | Does |
|---|---|
| `./setup.sh doctor` | check the machine and the install; changes nothing |
| `./setup.sh status` | what is running, and where |
| `./setup.sh update --check` | say whether a newer version exists |
| `./setup.sh update` | install it: snapshots settings and database first, keeps local edits, then restarts |
| `./setup.sh stop` | stop; your data is kept |

On Windows the same commands are `Nexus.bat doctor`, `status`, `update`, `stop`.

Full instructions, production setup and every setting: [docs/wiki/09_configuration.md](docs/wiki/09_configuration.md).

## What you get

| | |
|---|---|
| **Sources** | Slack, GitHub, Confluence, Notion, Jira, Linear, Google Drive, web pages, uploaded documents — each synced incrementally on its own schedule |
| **Audio & video** | Upload meeting recordings, calls or demos; speech is transcribed on your own machine by default and becomes searchable, with timestamps |
| **Search** | Up to seven retrievers run in parallel and are fused by rank, then reranked by a model; an optional knowledge graph answers "who / what depends on what" questions |
| **Answers** | Streamed, cited, limited to what the sources say; conversation history and follow-up suggestions |
| **Models** | Anthropic, OpenAI, OpenRouter, Ollama or LM Studio, chosen separately for embedding, summarising, reranking and answering |
| **Quality** | Every answer is scored for citations; a sample is graded for groundedness by a second model; users rate answers; admins see what needs review and which questions went unanswered |
| **Safety** | Injection attempts are refused; pasted keys and card numbers are redacted before reaching a model; instructions planted in documents are flagged |
| **Control** | Projects and roles, per-role rate limits, per-user token budgets, a daily spending ceiling |
| **Operations** | Encrypted source credentials, automatic HTTPS, nightly backups, Prometheus and Grafana, structured logs |
| **Languages** | English, French, Spanish, German, Arabic |

## How a question is answered

```mermaid
sequenceDiagram
    participant You
    participant Nexus
    participant Search
    participant Model
    You->>Nexus: question
    Nexus->>Nexus: limits and guardrails
    Nexus->>Search: retrieve from your projects
    Search-->>Nexus: ranked evidence
    Nexus-->>You: sources
    Nexus->>Model: evidence + question
    Model-->>You: answer, streamed, with [n] citations
    Nexus->>Nexus: score the answer
```

## Screenshots

<table>
  <tr>
    <td width="50%"><a href="docs/wiki/images/ask-answer.png"><img src="docs/wiki/images/ask-answer.png" alt="Ask: a streamed answer with numbered citations and follow-up questions"></a><br><sub><b>Ask</b> — a streamed answer, cited to its sources, with follow-ups and thumbs up / down</sub></td>
    <td width="50%"><a href="docs/wiki/images/quality.png"><img src="docs/wiki/images/quality.png" alt="Quality: answer scores over time and what needs review"></a><br><sub><b>Quality</b> — how well answers hold up against their evidence</sub></td>
  </tr>
  <tr>
    <td width="50%"><a href="docs/wiki/images/dashboard.png"><img src="docs/wiki/images/dashboard.png" alt="Home: questions, documents, source health and recent conversations"></a><br><sub><b>Home</b> — activity, source health and recent conversations</sub></td>
    <td width="50%"><a href="docs/wiki/images/add-source-media.png"><img src="docs/wiki/images/add-source-media.png" alt="Add Source: a catalogue of integrations including audio and video"></a><br><sub><b>Add Source</b> — one catalogue for tools, documents and recordings</sub></td>
  </tr>
</table>

More in [docs/wiki/08_frontend.md](docs/wiki/08_frontend.md). All screenshots show demo data.

## Configure

Two files, both created by setup and never committed:

- **`.env`** — secrets: provider keys, the encryption key, the database password.
- **`config.yaml`** — behaviour: which model does which job, search tuning, limits, guardrails,
  evaluation.

```yaml
providers:
  embed:      { provider: openai,    model: text-embedding-3-small }
  distill:    { provider: anthropic, model: <small model> }
  rerank:     { provider: anthropic, model: <small model> }
  synthesize: { provider: anthropic, model: <strong model> }
```

Providers and search settings can also be changed in the UI under **Settings**. To run with no
cloud keys at all, a local install defaults to Ollama models and downloads them for you.

## Use it from other tools

```bash
curl -N -X POST http://localhost:3000/api/query \
  -H "DK-API-Key: $NEXUS_KEY" -H "Content-Type: application/json" \
  -d '{"query": "How do I ship a hotfix?", "project_ids": []}'
```

The response is an event stream: sources first, then the answer token by token. Nexus also ships
an MCP server (`python -m app.mcp` from `backend/`) exposing its search tools to any
MCP-compatible client. See [docs/wiki/07_api.md](docs/wiki/07_api.md).

## Documentation

| | |
|---|---|
| [Overview](docs/wiki/01_overview.md) | what Nexus is and how the parts fit |
| [Architecture](docs/wiki/02_architecture.md) | the path of a question and of a sync |
| [Database](docs/wiki/03_database.md) | what is stored; self-updating schema; credentials; backups |
| [Search pipeline](docs/wiki/04_search-pipeline.md) | retrievers, fusion, reranking, caching, tuning |
| [LLM providers](docs/wiki/05_providers.md) | choosing models; adding a provider |
| [Connectors](docs/wiki/06_connectors.md) | Slack, Jira, Confluence and the rest; testing a connection |
| [API](docs/wiki/07_api.md) | endpoints, streaming protocol, limits |
| [Frontend](docs/wiki/08_frontend.md) | pages, structure, languages |
| [Install and configure](docs/wiki/09_configuration.md) | every platform, production, all settings, troubleshooting |
| [Quality and safety](docs/wiki/10_quality-and-safety.md) | evaluation, guardrails, the Quality page |
| [Development](docs/wiki/11_development.md) | layout, conventions, tests, supply chain |
| [Compliance](docs/wiki/12_compliance.md) | the strict profile, erasure and export, audit trail, restore drills |

## Project layout

```
backend/     FastAPI application, connectors, search, evaluation, tests
frontend/    Next.js web UI
docker/      backup, proxy, monitoring and database container files
docs/wiki/   documentation
setup.sh     installer for macOS and Linux        Nexus.command   double-click launcher (macOS)
setup.ps1    installer for Windows                Nexus.bat       double-click launcher (Windows)
dev.sh       start backend + frontend for development
```

## License

See [LICENSE](LICENSE).
