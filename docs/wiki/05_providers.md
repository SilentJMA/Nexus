# 5. LLM providers

Nexus uses language models for four separate jobs. Each job is configured on its own, so you can
mix providers and model sizes.

```mermaid
flowchart LR
    subgraph Capabilities
        E[embed]
        D[distill]
        R[rerank]
        S[synthesize]
    end
    E --> U1[Index chunks; embed questions]
    D --> U2[Summarise Slack threads; extract graph; judge answers]
    R --> U3[Score retrieved passages]
    S --> U4[Write the answer]
    REG[Provider registry] --- E & D & R & S
    REG --> A[Anthropic]
    REG --> O[OpenAI]
    REG --> OR[OpenRouter]
    REG --> OL[Ollama]
    REG --> LM[LM Studio]
```

| Capability | Called | Pick |
|---|---|---|
| `embed` | on every chunk at sync time, once per question | a dedicated embedding model |
| `distill` | per Slack thread, per graph batch, per judged answer | a small, cheap model |
| `rerank` | once per question | a small, fast model |
| `synthesize` | once per question, streamed | your strongest model |

## Supported providers

| Provider | Embeddings | Completion | Notes |
|---|---|---|---|
| `anthropic` | no — choose another provider for `embed` | yes, streaming | system prompt is marked for prompt caching |
| `openai` | yes | yes, streaming | prompt caching is automatic |
| `openrouter` | yes | yes, streaming | OpenAI-compatible; forwards the cache marker |
| `ollama` | yes | yes, streaming | local; default `http://localhost:11434` |
| `lmstudio` | yes | yes, streaming | local; OpenAI-compatible server, default `http://localhost:1234/v1` |

Reranking is prompt-based for every provider: the model is asked to score each passage 0–10.

## Configuration

```yaml
providers:
  embed:      { provider: openai,    model: text-embedding-3-small }
  distill:    { provider: anthropic, model: <small model> }
  rerank:     { provider: anthropic, model: <small model> }
  synthesize: { provider: anthropic, model: <strong model> }
  embedding_dim: 1536        # must match the embedding model's output size
```

Keys come from `.env` (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`). Every
capability must be set explicitly; there is no silent default. The same settings can be changed
from **Settings → LLM Providers**. Its **Quick setup** block shows the state of all four
capabilities, fills them from a starting point (Ollama, LM Studio, OpenAI, Anthropic with OpenAI
embeddings, OpenRouter), takes each provider's key once, and tests all four in one click; the
per-capability cards below it remain for fine-tuning.

![Settings → LLM Providers: quick setup](images/providers.png)

Providers with identical settings share one HTTP client.

## Reliability and cost

```mermaid
sequenceDiagram
    participant N as Nexus
    participant P as Provider
    N->>P: request
    P-->>N: 429 / 5xx / timeout
    N->>N: wait (exponential backoff, honours Retry-After)
    N->>P: retry (up to 3 attempts)
    P-->>N: response + token usage
    N->>N: record tokens → cost → token_usage
```

- **Retry:** transient failures (408, 429, 500–504, connection errors) are retried with backoff.
  Other errors surface immediately with a specific message in the UI (bad key, unknown model,
  provider unreachable).
- **Accounting:** each call's input, output and cached tokens are recorded per user and priced
  from the table in `backend/app/pricing.py`. Local providers cost zero.
- **Limits:** per-user daily token budgets and an instance-wide daily dollar ceiling
  (`cost_caps.daily_usd_ceiling`) are enforced before each question. See
  [9. Install and configure](09_configuration.md).

## Adding a provider

1. Create `backend/app/providers/<name>.py` with a class implementing `embed`, `complete`
   (an async generator of text chunks) and `rerank`. For an OpenAI-compatible API, subclass
   `OpenAIProvider` and change the base URL.
2. Register it in `_PROVIDER_CLASSES` in `backend/app/providers/registry.py`.
3. Add its prices to `backend/app/pricing.py` if it is paid.
4. Reference it by name under `providers:` in `config.yaml`.

```mermaid
classDiagram
    class LLMProvider {
        <<protocol>>
        embed(texts) list
        complete(messages) AsyncIterator
        rerank(query, documents) list
    }
    LLMProvider <|.. AnthropicProvider
    LLMProvider <|.. OpenAIProvider
    LLMProvider <|.. OllamaProvider
    OpenAIProvider <|-- OpenRouterProvider
    OpenAIProvider <|-- LMStudioProvider
```
