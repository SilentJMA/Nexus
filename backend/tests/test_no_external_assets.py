"""The frontend loads nothing from someone else's server (C07).

Fonts come from src/fonts; no stylesheet, script or font URL points outside.
A page that fetched a font from a font host would tell that host which
employee opened the app, and would break a build with no internet access.
"""

from __future__ import annotations

import re
from pathlib import Path

FRONTEND_SRC = Path(__file__).resolve().parents[2] / "frontend" / "src"

# An external URL used as a resource: src=/href= in markup, url() or @import in CSS.
_EXTERNAL_ASSET = re.compile(
    r"""(?:\b(?:src|href)\s*=\s*\{?\s*["'`]https?://[^"'`]+\.(?:js|mjs|css|woff2?|ttf|otf)\b"""
    r"""|url\(\s*["']?https?://"""
    r"""|@import\s+(?:url\()?\s*["']https?://)""",
    re.IGNORECASE,
)


def _sources() -> list[Path]:
    return [p for p in FRONTEND_SRC.rglob("*") if p.suffix in {".ts", ".tsx", ".css"}]


def test_no_hosted_font_loader() -> None:
    offenders = [str(p.relative_to(FRONTEND_SRC)) for p in _sources() if "next/font/google" in p.read_text()]
    assert offenders == [], f"next/font/google fetches from a font host: {offenders}"


def test_no_external_font_script_or_stylesheet_urls() -> None:
    offenders = []
    for path in _sources():
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if _EXTERNAL_ASSET.search(line):
                offenders.append(f"{path.relative_to(FRONTEND_SRC)}:{n}")
    assert offenders == [], f"external asset URLs: {offenders}"


def test_the_bundled_font_ships_with_its_licence() -> None:
    fonts = FRONTEND_SRC / "fonts"
    assert list(fonts.glob("*.woff2")), "no bundled font"
    assert "SIL OPEN FONT LICENSE" in (fonts / "OFL.txt").read_text().upper()
