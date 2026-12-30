# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Traducciones de mcp-meteo.

El texto en español es a la vez el texto de partida y la clave de traducción.
Los otros idiomas están en i18n/{en,fr,it,de}.json. Si falta una traducción se
usa el inglés y, si tampoco está, el español.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

LANGS = ("es", "en", "fr", "it", "de")
_DIR = Path(__file__).resolve().parent.parent / "i18n"
_cache: dict[str, dict[str, str]] = {}


def norm(lang: str | None) -> str:
    """Devuelve uno de los cinco idiomas; cualquier otro se trata como inglés."""
    code = (lang or "").strip().lower().replace("_", "-")[:2]
    return code if code in LANGS else "en"


def default_lang() -> str:
    return norm(os.environ.get("KASAII_LANG") or "en")


def _load(lang: str) -> dict[str, str]:
    if lang not in _cache:
        try:
            _cache[lang] = json.loads((_DIR / f"{lang}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _cache[lang] = {}
    return _cache[lang]


def t(text: str, lang: str | None = None, **values) -> str:
    """Traduce `text` (en español) al idioma pedido y rellena los {valores}."""
    code = norm(lang) if lang else default_lang()
    out = text if code == "es" else (_load(code).get(text) or _load("en").get(text) or text)
    if values:
        try:
            out = out.format(**values)
        except (KeyError, IndexError, ValueError):
            out = text.format(**values)
    return out


def table(text: str) -> dict[str, str]:
    """El mismo texto en los cinco idiomas, para mcp.json y kasaii.json."""
    return {code: t(text, code) for code in LANGS}


def lang_from_headers(headers) -> str:
    """Idioma de una llamada: X-Kasaii-Lang, luego Accept-Language, luego KASAII_LANG."""
    value = headers.get("X-Kasaii-Lang") if headers else None
    if not value and headers:
        accept = headers.get("Accept-Language") or ""
        value = accept.split(",")[0].split(";")[0]
    return norm(value) if value else default_lang()


def number(value: float, lang: str, decimals: int = 1) -> str:
    """Número con la coma decimal de es, fr, it y de, y el punto de en."""
    text = f"{value:.{decimals}f}"
    return text if norm(lang) == "en" else text.replace(".", ",")
