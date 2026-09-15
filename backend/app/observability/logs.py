"""Structured JSON logging, opt-in via ``LOG_FORMAT=json``.

Default remains human-readable text so ``./dev.sh`` and container logs stay
grep-friendly. Setting ``LOG_FORMAT=json`` in the environment switches every
logger to a single-line JSON formatter that downstream Grafana/Loki can parse
without regex gymnastics.

Any ``extra=...`` fields on a log record ride along as top-level keys in the
JSON payload, so callers can attach structured context:

    logger.info(
        "search timings",
        extra={"timings": {"embed": 0.14, "retrieve": 0.42, "rerank": 1.03}},
    )
"""

from __future__ import annotations

import json
import logging
import os
import sys
from typing import Any

_STANDARD_ATTRS = frozenset({
    "name", "msg", "args", "levelname", "levelno", "pathname", "filename",
    "module", "exc_info", "exc_text", "stack_info", "lineno", "funcName",
    "created", "msecs", "relativeCreated", "thread", "threadName",
    "processName", "process", "asctime", "message", "taskName",
})


class JsonFormatter(logging.Formatter):
    """Emit one JSON line per record.

    Keeps the record compact — only the fields a log aggregator actually
    keys on plus any extra context the caller attached. Falls back to
    ``str(value)`` for non-serialisable payloads so a bad ``extra`` never
    silently drops the record.
    """

    def format(self, record: logging.LogRecord) -> str:
        # ISO-8601 with millisecond precision — `%f` isn't a valid `strftime`
        # code inside `formatTime`, so we build the timestamp manually.
        payload: dict[str, Any] = {
            "time": f"{self.formatTime(record, '%Y-%m-%dT%H:%M:%S')}.{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)

        # Every attribute the caller passed via `extra=` becomes a top-level
        # key. We ignore the stdlib's own record fields so the payload stays
        # tight.
        for key, value in record.__dict__.items():
            if key in _STANDARD_ATTRS or key.startswith("_"):
                continue
            try:
                json.dumps(value)
            except (TypeError, ValueError):
                value = str(value)
            payload[key] = value

        return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def configure_logging() -> None:
    """Install the JSON formatter on the root logger if ``LOG_FORMAT=json``.

    Idempotent — reruns silently drop existing handlers and re-attach.
    ``LOG_LEVEL`` is respected in both modes (INFO by default).
    """
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    log_format = os.environ.get("LOG_FORMAT", "text").lower()

    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)

    handler = logging.StreamHandler(sys.stderr)
    if log_format == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s"
        ))
    root.addHandler(handler)
    root.setLevel(getattr(logging, level, logging.INFO))
