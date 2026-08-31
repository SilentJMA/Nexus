# API Reference

## Base URL

```
http://localhost:8000/api
```

## Authentication

All endpoints except `/api/health` require authentication via one of:

### API Key

```
DK-API-Key: your-api-key-here
```

The key is SHA-256 hashed and compared against `api_keys.key_hash` in the database.

### OIDC Bearer Token

```
Authorization: Bearer <jwt-token>
```

The token is validated against the configured OIDC provider (issuer, audience, JWKS URL). Currently stubbed — returns `None` for all tokens.

### Auth Resolution Order

1. Check `DK-API-Key` header → look up hashed key in `api_keys` table → resolve user
2. Check `Authorization: Bearer` header → validate OIDC JWT → look up user by `oidc_sub`
3. If neither succeeds → `401 Unauthorized`

### Role-Based Access

The `require_role(*roles)` dependency enforces that the authenticated user has one of the specified roles (`admin`, `member`, `viewer`). Returns `403 Forbidden` if not authorized.

---

## Endpoints

### `GET /api/health`

Health check. No authentication required.

**Response** `200 OK`:
```json
{"status": "ok"}
```

---

### `POST /api/query`

Execute a knowledge base search with AI-synthesized answer. Returns Server-Sent Events (SSE).

**Auth**: Required

**Request body**:
```json
{
  "query": "How do I restore a checkpoint?",
  "project_id": "uuid-string",
  "tools": ["vector", "fulltext"],  // optional, defaults to all 6 retrievers
  "max_results": 10                 // optional, 1-50, default 10
}
```

**Response**: `text/event-stream`

SSE events are sent in this order:

| Event | Data | Description |
|-------|------|-------------|
| `status` | `{"stage": "searching"}` | Search phase started |
| `evidence` | `{"items": [...]}` | Retrieved evidence items |
| `status` | `{"stage": "synthesizing"}` | Synthesis phase started |
| `token` | `{"text": "..."}` | One token of the synthesized answer (repeated) |
| `done` | `{}` | Stream complete |

**Evidence item shape**:
```json
{
  "content": "The document text...",
  "source_url": "https://...",
  "source_type": "slack",
  "source_name": "engineering-channel",
  "score": 0.85
}
```

**Client example** (JavaScript):
```javascript
const response = await fetch('/api/query', {
  method: 'POST',
  headers: {
    'Content-Type': 'application/json',
    'DK-API-Key': 'your-key'
  },
  body: JSON.stringify({ query: 'How to deploy?', project_id: 'abc-123' })
});

const reader = response.body.getReader();
const decoder = new TextDecoder();
let buffer = '';

while (true) {
  const { done, value } = await reader.read();
  if (done) break;
  buffer += decoder.decode(value, { stream: true });

  const lines = buffer.split('\n');
  buffer = lines.pop();  // keep incomplete line

  for (const line of lines) {
    if (line.startsWith('event: ')) {
      const event = line.slice(7);
    } else if (line.startsWith('data: ')) {
      const data = JSON.parse(line.slice(6));
      // Handle event + data
    }
  }
}
```

---

### `GET /api/sources`

List all data sources.

**Auth**: Required

**Response** `200 OK`:
```json
[
  {
    "id": "uuid-string",
    "name": "engineering-slack",
    "type": "slack",
    "sync_status": "idle",
    "last_sync_at": "2024-03-01T12:00:00+00:00",
    "last_error": null
  }
]
```

---

### `POST /api/sources`

Create a new data source.

**Auth**: Required

**Request body**:
```json
{
  "name": "engineering-slack",
  "type": "slack",                  // slack | code | wiki | custom
  "config": {                       // source-specific configuration
    "api_token": "xoxb-...",
    "channels": ["C01234567"]
  },
  "sync_schedule": "0 */6 * * *"   // optional cron expression
}
```

**Response** `201 Created`:
```json
{
  "id": "uuid-string",
  "name": "engineering-slack",
  "type": "slack",
  "sync_status": "idle",
  "last_sync_at": null,
  "last_error": null
}
```

---

### `GET /api/projects`

List all projects.

**Auth**: Required

**Response** `200 OK`:
```json
[
  {
    "id": "uuid-string",
    "name": "Platform Team",
    "description": "Platform engineering knowledge",
    "created_at": "2024-03-01T12:00:00+00:00"
  }
]
```

---

### `POST /api/projects`

Create a new project.

**Auth**: Required

**Request body**:
```json
{
  "name": "Platform Team",
  "description": "Platform engineering knowledge"
}
```

**Response** `201 Created`:
```json
{
  "id": "uuid-string",
  "name": "Platform Team",
  "description": "Platform engineering knowledge",
  "created_at": "2024-03-01T12:00:00+00:00"
}
```

---

## Error Responses

All errors follow this format:

```json
{
  "detail": "Error message here"
}
```

| Status | Meaning |
|--------|---------|
| `401 Unauthorized` | Missing or invalid authentication credentials |
| `403 Forbidden` | User's role is not authorized for this action |
| `422 Unprocessable Entity` | Request body validation failed (Pydantic) |

## OpenAPI Documentation

FastAPI auto-generates interactive API docs:
- **Swagger UI**: `http://localhost:8000/docs`
- **ReDoc**: `http://localhost:8000/redoc`
- **OpenAPI JSON**: `http://localhost:8000/openapi.json`
