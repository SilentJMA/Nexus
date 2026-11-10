# Deploying Nexus

The complete guide is [docs/wiki/09_configuration.md](docs/wiki/09_configuration.md). This page
is the short version for a production server.

```mermaid
flowchart LR
    I((Internet)) -->|80 / 443| C[Caddy — automatic HTTPS]
    C -->|"/api/*"| B[Backend]
    C --> F[Frontend]
    B --> P[(PostgreSQL)]
    B --> R[(Redis)]
    K[Nightly backup] --> P
    M[Prometheus + Grafana] --> B
```

## 1. Prepare

- A Linux server (about 8 vCPU / 32 GB RAM for ~300 concurrent users) with Docker and
  Compose 2.24 or newer.
- A DNS record for your hostname pointing at the server; ports 80 and 443 open.
- One LLM provider key (Anthropic, OpenAI or OpenRouter).

## 2. Install

```bash
git clone https://github.com/SilentJMA/DieKG.git
cd DieKG/cerebras-knowledge
./setup.sh --prod --hostname kb.example.com --with-backups --with-observability
```

Setup checks the server first and prints a fix for anything missing. In a terminal it asks for
the provider key and a certificate contact email and stores them in `.env`. Then it builds,
starts, waits for the backend to report healthy, and prints the URL.

Open `https://kb.example.com` and click **Create Admin Account**.

## 3. Before inviting people

- [ ] Copy `ENCRYPTION_KEY` from `.env` somewhere safe. It is needed to read stored source
      credentials after a restore.
- [ ] Set `cost_caps.daily_usd_ceiling` and review `rate_limits` in `config.yaml`.
- [ ] For off-site backups, set `BACKUP_S3_*` (and `BACKUP_ENCRYPTION_KEY`) in `.env`.
- [ ] For single sign-on, set the `auth.oidc_*` values.

## 4. Operate

| Task | Command |
|---|---|
| Status | `./setup.sh status` |
| Logs | `docker compose logs -f backend` |
| Update | `./setup.sh update` |
| Back up now | `make backup` |
| Restore | `make restore FROM=<file>` |
| Stop | `./setup.sh stop` |
| Health check | `./setup.sh doctor` |

Updating never needs a migration command: the new version brings the database schema up to date
when it starts.

```mermaid
flowchart LR
    U["./setup.sh update"] --> G[git pull]
    G --> B[Rebuild images]
    B --> R[Restart containers]
    R --> S[Backend updates the schema, then serves]
```

## What is exposed

Only Caddy listens on the host. PostgreSQL, Redis, the backend, the frontend and the metrics
endpoint are reachable only inside the container network.
