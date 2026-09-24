<!-- PAGE_ID: diekg_05_providers -->
<details>
<summary>📚 Relevant source files</summary>

The following files were used as context for generating this wiki page:

- [base.py:1-32](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/base.py#L1-L32)
- [registry.py:1-71](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/registry.py#L1-L71)
- [anthropic.py:1-77](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/anthropic.py#L1-L77)
- [openai_provider.py:1-85](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/openai_provider.py#L1-L85)
- [ollama.py:1-69](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/ollama.py#L1-L69)

</details>

# LLM Provider System

> **Related Pages**: [[Search Pipeline|04_search-pipeline.md]], [[Configuration and Deployment|09_configuration.md]]

---

<!-- BEGIN:AUTOGEN diekg_05_providers_architecture -->
## Provider Architecture

DieKG decouples LLM capabilities from specific providers through a protocol-based abstraction. Four capabilities can each be independently routed to any provider:

| Capability | Purpose | Used By |
|-----------|---------|---------|
| `embed` | Generate dense vector embeddings | Ingestion pipeline, vector retriever |
| `distill` | Summarize or compress text | Thread summarization |
| `rerank` | Re-score candidate documents | Post-fusion reranking |
| `synthesize` | Generate streaming answers | Final answer generation |

### LLMProvider Protocol

All providers implement the `LLMProvider` protocol ([base.py:8-32](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/base.py#L8-L32)):

```mermaid
classDiagram
    class LLMProvider {
        <<protocol>>
        +embed(texts: list[str]) list[list[float]]
        +complete(messages: list[dict], stream: bool) AsyncIterator[str]
        +rerank(query: str, documents: list[str]) list[int]
    }

    class AnthropicProvider {
        -client: AsyncClient
        -model: str
        +embed(texts) list[list[float]]
        +complete(messages, stream) AsyncIterator[str]
        +rerank(query, documents) list[int]
    }

    class OpenAIProvider {
        -client: AsyncClient
        -model: str
        -embed_model: str
        +embed(texts) list[list[float]]
        +complete(messages, stream) AsyncIterator[str]
        +rerank(query, documents) list[int]
    }

    class OllamaProvider {
        -client: AsyncClient
        -model: str
        -base_url: str
        +embed(texts) list[list[float]]
        +complete(messages, stream) AsyncIterator[str]
        +rerank(query, documents) list[int]
    }

    LLMProvider <|.. AnthropicProvider
    LLMProvider <|.. OpenAIProvider
    LLMProvider <|.. OllamaProvider
```

### ProviderRegistry

The `ProviderRegistry` maps capabilities to provider instances ([registry.py:21-64](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/registry.py#L21-L64)). It is initialized at app startup from `config.yaml` and cached in `app.state` ([registry.py:28-39](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/registry.py#L28-L39)).

Key behaviors:
- **Instance caching**: Providers are cached by `{provider}:{model}:{base_url}` key, so identical configurations share a single HTTP client
- **Capability lookup**: `registry.get_provider("embed")` returns the provider instance assigned to the `embed` capability
- **Lazy instantiation**: Provider instances are created on first use, not at registration time
- **Readiness check**: `provider_readiness(config)` / `capability_problem(capability, pmc)` return, per capability, why it can't run yet: no provider/model, unknown provider, Anthropic used for `embed`, or a hosted provider (`anthropic`, `openai`, `openrouter`) without an API key. OpenAI-compatible URLs on `localhost`, `127.0.0.1` or `host.docker.internal` need no key. It backs `GET /api/providers/status`, the 409 on `POST /api/sources/{id}/sync` (which needs `embed`, plus `distill` for Slack), the same check in scheduled syncs, and the in-app provider banner
- **Hot reload**: saving providers in Settings builds a new registry and repoints the sync scheduler and the query orchestrator at it, so provider changes apply without a restart

**Credentials** come from the capability's own `api_key` / `base_url`, falling back to the provider-level sections in `config.yaml` (`anthropic`, `openai`, `openrouter`, `ollama`, `lmstudio`). An unresolved `${VAR}` placeholder (the variable isn't set) is treated as empty, not as a literal key.

Sources: [base.py:8-32](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/base.py#L8-L32), [registry.py:21-64](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/registry.py#L21-L64)
<!-- END:AUTOGEN diekg_05_providers_architecture -->

---

<!-- BEGIN:AUTOGEN diekg_05_providers_implementations -->
## Provider Implementations

### Anthropic (`anthropic.py`)

Uses the Anthropic Messages API for text generation ([anthropic.py:30-62](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/anthropic.py#L30-L62)):

| Method | Implementation | Status |
|--------|---------------|--------|
| `embed()` | Raises `NotImplementedError` | Anthropic has no embedding API; route `embed` elsewhere (the readiness check reports this) |
| `complete()` | Streaming Messages API via `httpx` | Implemented |
| `rerank()` | LLM scores each document 0-10 (`app/providers/rerank.py`) | Implemented |

Streaming uses `httpx.AsyncClient.stream()` with SSE parsing. The `content_block_delta` events yield individual text tokens ([anthropic.py:45-60](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/anthropic.py#L45-L60)).

### OpenAI (`openai_provider.py`)

Provides both embeddings and chat completions ([openai_provider.py:1-85](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/openai_provider.py#L1-L85)):

| Method | Implementation | Status |
|--------|---------------|--------|
| `embed()` | OpenAI Embeddings API (`text-embedding-3-small`) | Implemented |
| `complete()` | Streaming Chat Completions API | Implemented |
| `rerank()` | LLM scores each document 0-10 (`app/providers/rerank.py`) | Implemented |

The embed method batches texts and returns vectors matching the configured dimension ([openai_provider.py:28-44](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/openai_provider.py#L28-L44)).

### Ollama (`ollama.py`)

Targets locally-hosted models via the Ollama HTTP API ([ollama.py:1-69](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/ollama.py#L1-L69)):

| Method | Implementation | Status |
|--------|---------------|--------|
| `embed()` | `/api/embeddings` endpoint | Implemented |
| `complete()` | Streaming `/api/chat` endpoint | Implemented |
| `rerank()` | LLM scores each document 0-10 (`app/providers/rerank.py`) | Implemented |

Ollama's `base_url` defaults to `http://localhost:11434`, configurable via `config.yaml` ([ollama.py:12-16](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/ollama.py#L12-L16)).

### OpenRouter and LM Studio

Both subclass `OpenAIProvider` (same embeddings / chat-completions / rerank code):

| Provider | Default `base_url` | Key |
|----------|--------------------|-----|
| `openrouter` | `https://openrouter.ai/api/v1` | Required (`OPENROUTER_API_KEY` via the `openrouter:` section) |
| `lmstudio` | `http://localhost:1234/v1` | Not needed (sends a placeholder); `supports_stream_usage = False` because older builds reject unknown request fields |

When the backend runs in Docker, point local servers at `host.docker.internal`
instead of `localhost`. Set `providers.embedding_dim` to the embed model's
output size (e.g. 768 for `nomic-embed-text`).

### Prompt caching & token accounting

The `complete()` streaming paths carry the query-path cost optimizations (see
[Search Pipeline → Caching & Cost Control](04_search-pipeline.md#caching--cost-control)):

- **Anthropic** sends the system prompt as a text block with a `cache_control: {"type": "ephemeral"}`
  breakpoint, so the stable synthesis prefix is billed at the cached-read rate once it clears the
  provider's ~1 k-token minimum. Usage is parsed from the `message_start` / `message_delta` events.
- **OpenAI** requests `stream_options.include_usage` and reads `prompt_tokens_details.cached_tokens`;
  its automatic prefix caching needs no marker.
- **OpenRouter** (an `OpenAIProvider` subclass) wraps system messages in content parts carrying
  `cache_control`, which it forwards to Anthropic-family models and ignores for auto-caching ones.
- **LM Studio** opts out of `stream_options` (older local builds reject unknown fields).

Each call funnels its usage into `cache.record_usage()`, which accumulates
`tokens_input/output/cache_read/cache_write` and emits one `llm usage:` log line per LLM call.

Sources: [anthropic.py:1-77](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/anthropic.py#L1-L77), [openai_provider.py:1-85](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/openai_provider.py#L1-L85), [ollama.py:1-69](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/ollama.py#L1-L69)
<!-- END:AUTOGEN diekg_05_providers_implementations -->

---

<!-- BEGIN:AUTOGEN diekg_05_providers_adding-providers -->
## Adding a New Provider

To add a new LLM provider (e.g., Cohere, Mistral, Google Gemini):

### Step 1: Create the Provider Module

Create `backend/app/providers/your_provider.py` implementing the `LLMProvider` protocol:

```python
from httpx import AsyncClient
from .base import LLMProvider

class YourProvider:
    def __init__(self, model: str, api_key: str, **kwargs):
        self.client = AsyncClient(
            base_url="https://api.yourprovider.com",
            headers={"Authorization": f"Bearer {api_key}"}
        )
        self.model = model

    async def embed(self, texts: list[str]) -> list[list[float]]:
        # Call your provider's embedding API
        ...

    async def complete(self, messages: list[dict], stream: bool = True):
        # Implement streaming text generation
        ...

    async def rerank(self, query: str, documents: list[str]) -> list[int]:
        # Implement reranking or return default order
        return list(range(len(documents)))
```

### Step 2: Register in the Registry

Add the provider class to the import map in `registry.py` ([registry.py:10-19](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/registry.py#L10-L19)):

```python
PROVIDER_CLASSES = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
    "ollama": OllamaProvider,
    "your_provider": YourProvider,  # Add here
}
```

### Step 3: Configure in `config.yaml`

Route capabilities to your provider:

```yaml
providers:
  embed:
    provider: your_provider
    model: your-embed-model
    api_key: ${YOUR_PROVIDER_API_KEY}
  synthesize:
    provider: your_provider
    model: your-chat-model
    api_key: ${YOUR_PROVIDER_API_KEY}
```

The provider name in `config.yaml` must match the key in `PROVIDER_CLASSES`. Each capability can use a different provider and model independently.

Sources: [registry.py:10-19](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/registry.py#L10-L19), [base.py:8-32](https://github.com/SilentJMA/DieKG/blob/c3d2cb0b4e388dc6c77952fac856a2dcc83ae083/cerebras-knowledge/backend/app/providers/base.py#L8-L32)
<!-- END:AUTOGEN diekg_05_providers_adding-providers -->

---
