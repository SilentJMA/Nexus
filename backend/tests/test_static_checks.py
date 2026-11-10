"""Static guard: no undefined names anywhere in the application package.

Two shipped handlers once referenced ``text`` and ``asyncio`` without
importing them. Python only notices at call time, so the first hit was a 500
on every ``/api/query`` in production config. pyflakes notices at rest.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pyflakes_api = pytest.importorskip("pyflakes.api")
from pyflakes import messages, reporter as pyflakes_reporter  # noqa: E402


class _Collector(pyflakes_reporter.Reporter):
    def __init__(self) -> None:
        self.undefined: list[str] = []

    def unexpectedError(self, filename, msg):  # noqa: N802
        self.undefined.append(f"{filename}: {msg}")

    def syntaxError(self, filename, msg, lineno, offset, text):  # noqa: N802
        self.undefined.append(f"{filename}:{lineno}: syntax error: {msg}")

    def flake(self, message):
        if isinstance(message, (messages.UndefinedName, messages.UndefinedExport, messages.UndefinedLocal)):
            self.undefined.append(str(message))


def test_application_has_no_undefined_names() -> None:
    app_dir = Path(__file__).resolve().parent.parent / "app"
    collector = _Collector()
    for path in sorted(app_dir.rglob("*.py")):
        pyflakes_api.check(path.read_text(), str(path), collector)
    assert collector.undefined == [], "\n".join(collector.undefined)


def test_app_starts_with_a_session_secret(monkeypatch) -> None:
    # Regression: SessionMiddleware needs `itsdangerous`, which was not in
    # requirements.txt. Setup always generates SESSION_SECRET, so every
    # installed backend crashed on import of the middleware.
    monkeypatch.setenv("SESSION_SECRET", "x" * 64)
    from app.main import create_app

    assert create_app() is not None
