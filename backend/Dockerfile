# Pinned by digest so a rebuild gets the same base; Dependabot moves the pin.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

WORKDIR /app

ENV PYTHONPATH=/app
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# gcc/libpq-dev build the native deps (asyncpg, cryptography); curl powers the
# container healthcheck defined in docker-compose.yml.
# Chromium deps are needed for crawl4ai's headless browser.
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
      gcc libpq-dev curl \
      chromium fonts-liberation libnss3 libatk-bridge2.0-0 libdrm2 \
      libxcomposite1 libxdamage1 libxrandr2 libgbm1 libasound2 \
      libpango-1.0-0 libcairo2 libcups2 libxkbcommon0 && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements.lock requirements-optional.txt ./
# Exact versions, each checked against its recorded hash: nothing that is not
# in requirements.lock can be installed here.
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
# Install optional deps but use core requirements as constraints so they
# cannot upgrade starlette/fastapi/etc. to incompatible versions.
RUN pip install --no-cache-dir -c requirements.txt -r requirements-optional.txt || \
    echo "[Dockerfile] Optional deps skipped — OCR, MCP, and crawl4ai features unavailable."
# Point crawl4ai at system Chromium so it doesn't download its own.
ENV CHROME_PATH=/usr/bin/chromium
ENV CRAWL4AI_BROWSER_PATH=/usr/bin/chromium

COPY . .

# The application runs as an unprivileged user. The container still starts as
# root so that drop-privileges.sh can hand the mounted volumes to that user
# (volumes created by an older, root-running image stay usable), and then
# switches before anything else runs. See docs/wiki/11_development.md.
RUN groupadd --system --gid 10001 nexus && \
    useradd --system --uid 10001 --gid nexus --home-dir /home/nexus --create-home nexus && \
    mkdir -p /app/uploads /backups && \
    chown nexus:nexus /app /app/uploads /backups && \
    chmod +x entrypoint.sh drop-privileges.sh
ENV HOME=/home/nexus

EXPOSE 8000

ENTRYPOINT ["./drop-privileges.sh"]
CMD ["./entrypoint.sh"]
