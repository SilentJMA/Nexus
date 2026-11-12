# Nexus documentation

Nexus is a self-hosted knowledge base: it indexes Slack, code, wikis, tickets and documents, and
answers questions about them with cited sources.

| Page | Read it when you want to… |
|---|---|
| [1. Overview](01_overview.md) | understand what Nexus does and how the pieces fit |
| [2. Architecture](02_architecture.md) | follow a question or a sync through the system |
| [3. Database](03_database.md) | know what is stored and how the schema stays current |
| [4. Search pipeline](04_search-pipeline.md) | tune retrieval, reranking or caching |
| [5. LLM providers](05_providers.md) | choose models or add a provider |
| [6. Connectors](06_connectors.md) | connect Slack, Jira, Confluence, GitHub and others |
| [7. API](07_api.md) | call Nexus from your own code |
| [8. Frontend](08_frontend.md) | work on the web UI |
| [9. Install and configure](09_configuration.md) | install on macOS, Linux or Windows, or run in production |
| [10. Quality and safety](10_quality-and-safety.md) | read the Quality console, tune evaluation and guardrails |
| [11. Development](11_development.md) | contribute code and run the tests |
| [12. Compliance](12_compliance.md) | run Nexus under data-protection rules: the strict profile, erasure, export, audit, restore drills |

```mermaid
flowchart LR
    U([You]) --> Q{What do you need?}
    Q -->|Run it| C[9. Install and configure]
    Q -->|Connect data| S[6. Connectors]
    Q -->|Better answers| P[4. Search pipeline]
    Q -->|Trust the answers| G[10. Quality and safety]
    Q -->|Integrate| A[7. API]
    Q -->|Change the code| D[11. Development]
    Q -->|Meet data-protection rules| K[12. Compliance]
    C --> S --> P --> G
```
