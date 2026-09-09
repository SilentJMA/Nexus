FROM python:3.12-slim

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

COPY requirements.txt requirements-optional.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Install optional deps but use core requirements as constraints so they
# cannot upgrade starlette/fastapi/etc. to incompatible versions.
RUN pip install --no-cache-dir -c requirements.txt -r requirements-optional.txt || \
    echo "[Dockerfile] Optional deps skipped — OCR, MCP, and crawl4ai features unavailable."
# Point crawl4ai at system Chromium so it doesn't download its own.
ENV CHROME_PATH=/usr/bin/chromium
ENV CRAWL4AI_BROWSER_PATH=/usr/bin/chromium

COPY . .

RUN chmod +x entrypoint.sh

EXPOSE 8000

CMD ["./entrypoint.sh"]
