FROM python:3.12-slim

WORKDIR /app

ENV PYTHONPATH=/app
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# gcc/libpq-dev build the native deps (asyncpg, cryptography); curl powers the
# container healthcheck defined in docker-compose.yml.
RUN apt-get update && \
    apt-get install -y --no-install-recommends gcc libpq-dev curl && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-optional.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Install optional deps but use core requirements as constraints so they
# cannot upgrade starlette/fastapi/etc. to incompatible versions.
RUN pip install --no-cache-dir -c requirements.txt -r requirements-optional.txt || \
    echo "[Dockerfile] Optional deps skipped — OCR, MCP, and crawl4ai features unavailable."

COPY . .

RUN chmod +x entrypoint.sh

EXPOSE 8000

CMD ["./entrypoint.sh"]
