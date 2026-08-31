# LLM Provider System

## Overview

DieKG uses a pluggable provider system where four LLM capabilities are independently routed to different providers. This allows mixing the best model for each job while keeping the application code provider-agnostic.

## Capabilities

| Capability | Purpose | Used By |
|------------|---------|---------|
| `embed` | Generate vector embeddings from text | Ingestion pipeline, vector search |
| `distill` | Summarize/distill documents during ingestion | Connector transform step |
| `rerank` | Re-score search results by relevance | Search pipeline after RRF fusion |
| `synthesize` | Generate natural-language answers from evidence | Query response synthesis |

## Architecture

```
config.yaml                    ProviderRegistry
┌──────────────┐              ┌──────────────────────┐
│ providers:   │              │ get_embed_provider()  │──→ OpenAIProvider
│   embed:     │──creates──→  │ get_distill_provider()│──→ AnthropicProvider
│   distill:   │              │ get_rerank_provider() │──→ OpenAIProvider
│   rerank:    │              │ get_synth_provider()  │──→ AnthropicProvider
│   synthesize:│              └──────────────────────┘
└──────────────┘
```

### ProviderRegistry (`backend/app/providers/registry.py`)

The registry:
1. Takes a `ProvidersConfig` at initialization
2. Lazily creates provider instances on first access
3. Caches instances by `{provider}:{model}:{base_url}` key (same config = same instance)
4. Provides typed getters: `get_embed_provider()`, `get_distill_provider()`, etc.
5. Has a generic `get_provider_for(capability)` for dynamic lookup
6. Closes all HTTP clients on shutdown via `close()`

## Provider Protocol

All providers must implement `LLMProvider` (defined in `backend/app/providers/base.py`):

```python
@runtime_checkable
class LLMProvider(Protocol):
    async def embed(self, texts: list[str], **kwargs) -> list[list[float]]:
        """Generate embeddings. Returns list of vectors."""
        ...

    async def complete(self, messages: list[dict], **kwargs) -> AsyncIterator[str]:
        """Stream chat completion. Yields string chunks."""
        ...

    async def rerank(self, query: str, documents: list[str], **kwargs) -> list[dict]:
        """Rerank documents. Returns [{index, score, document}] sorted by score."""
        ...
```

## Implemented Providers

### AnthropicProvider (`anthropic.py`)

- **API**: Anthropic Messages API (`/v1/messages`)
- **Streaming**: SSE with `content_block_delta` events
- **Auth**: `x-api-key` header with `anthropic-version: 2023-06-01`
- **Embed**: Stub (returns zero vectors — Anthropic doesn't have an embedding API)
- **Rerank**: Stub (returns original order)
- **Best for**: `distill`, `synthesize`

### OpenAIProvider (`openai_provider.py`)

- **API**: OpenAI-compatible (`/embeddings`, `/chat/completions`)
- **Streaming**: SSE with `choices[0].delta.content`
- **Auth**: `Authorization: Bearer` header
- **Embed**: Real implementation via `/embeddings` endpoint
- **Rerank**: Stub (returns original order)
- **Best for**: `embed`, can also handle `distill`/`synthesize`/`rerank`
- **Note**: File is named `openai_provider.py` to avoid conflict with the `openai` stdlib module

### OllamaProvider (`ollama.py`)

- **API**: Ollama REST API (`/api/embeddings`, `/api/chat`)
- **Streaming**: NDJSON with `message.content` and `done: true` terminator
- **Auth**: None (local model)
- **Embed**: Real implementation via `/api/embeddings` (one text at a time)
- **Rerank**: Stub (returns original order)
- **Best for**: Privacy-first deployments, local development without API keys
- **Default base URL**: `http://localhost:11434`
- **Timeout**: 120s (local models can be slow on first load)

## Adding a New Provider

1. Create `backend/app/providers/my_provider.py`
2. Implement the `LLMProvider` protocol (all three methods)
3. Register in `_PROVIDER_CLASSES` dict in `registry.py`:
   ```python
   _PROVIDER_CLASSES["my_provider"] = MyProvider
   ```
4. Use in `config.yaml`:
   ```yaml
   providers:
     embed:
       provider: my_provider
       model: my-model-name
   ```

All providers use `httpx.AsyncClient` with configurable timeouts. Remember to implement `close()` to clean up the HTTP client.

## Configuration

```yaml
providers:
  embed:
    provider: openai              # Provider name (key in _PROVIDER_CLASSES)
    model: text-embedding-3-large # Model identifier
    api_key: ${OPENAI_API_KEY}    # From environment variable
    base_url: ""                  # Optional custom endpoint
  distill:
    provider: anthropic
    model: claude-sonnet-5
  rerank:
    provider: openai
    model: gpt-4o-mini
  synthesize:
    provider: anthropic
    model: claude-sonnet-5
```

Provider instances are shared when the same `{provider}:{model}:{base_url}` combination appears in multiple capabilities. For example, if both `distill` and `synthesize` use `anthropic:claude-sonnet-5`, they share one `AnthropicProvider` instance and HTTP connection pool.
