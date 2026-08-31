# Cerebras Knowledge

Self-hosted enterprise knowledge base with hybrid search, pluggable LLM providers, and multi-source ingestion.

Inspired by [How Cerebras Built Its Knowledge Base](https://www.cerebras.ai/blog/how-we-built-our-knowledge-base).

## Architecture

- **Backend**: Python/FastAPI with async SQLAlchemy
- **Frontend**: Next.js with Tailwind CSS
- **Database**: Postgres + pgvector (HNSW indexes)
- **Search**: Hybrid (vector + full-text + IDF + age decay) with RRF fusion and LLM reranking
- **LLM Providers**: Pluggable — Anthropic, OpenAI, Ollama/vLLM
- **Ingestion**: Slack (Socket Mode), GitHub, Confluence, Notion, Google Docs, custom connectors
- **Interfaces**: Web UI, CLI, MCP server

## Quickstart

```bash
# Clone and setup
git clone https://github.com/SilentJMA/cerebras-knowledge.git
cd cerebras-knowledge
make setup

# Edit configuration
# 1. Set your LLM API keys and auth config in .env
# 2. Configure providers and search params in config.yaml

# Start all services
make up

# Run database migrations
make migrate

# Open the UI
open http://localhost:3000
```

## Development

```bash
# Run backend with hot reload
make backend-dev

# Run frontend with hot reload
make frontend-dev

# View logs
make logs

# Open a database shell
make db-shell

# Create a new migration
make migrate-new name="add_new_table"
```

## Configuration

Copy `config.example.yaml` to `config.yaml` and configure:

- **providers**: Map each capability (embed, distill, rerank, synthesize) to a provider and model
- **auth**: OIDC provider settings (Google, Okta, Azure AD, or generic)
- **search**: RRF parameters, retriever weights, age decay half-lives
- **database**: Connection pool settings

## MCP Server

Use the knowledge base from Claude Code, Cursor, or any MCP client:

```json
{
  "mcpServers": {
    "cerebras-knowledge": {
      "command": "cerebras-kb",
      "args": ["mcp"],
      "env": { "CK_API_KEY": "ck_..." }
    }
  }
}
```

Available tools: `search`, `search_slack`, `search_code`, `recent_prs`, `who_knows`, `subsystem_index`.

## Custom Connectors

Add a data source by creating a Python module that implements the `Connector` protocol:

```python
from app.connectors.base import Connector, RawDocument

class MyConnector(Connector):
    async def configure(self, config: dict) -> None: ...
    async def fetch(self, watermark: dict | None) -> AsyncIterator[RawDocument]: ...
    async def transform(self, doc: RawDocument) -> EmbeddingRow: ...
```

Register it in a YAML config file and submit a PR.

## License

MIT
