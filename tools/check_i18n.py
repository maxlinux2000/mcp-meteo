# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Falla si a un idioma le falta o le sobra un texto, o si cambia los {valores}.

Saca los textos de t(), table() y UserError() en Python, de t() en el panel,
de las marcas data-t, data-ph y data-label del HTML, y de los nombres de
niveles y fenómenos de src/avisos.py y los países de src/areas.py.

Uso: python tools/check_i18n.py [--list]
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY_CALL = re.compile(r'\b(?:t|table|UserError|say)\(\s*("(?:[^"\\]|\\.)*")')
JS_CALL = re.compile(r'\bt\(\s*("(?:[^"\\]|\\.)*")')
HTML_ATTR = re.compile(r'\bdata-(?:t|ph|label)="([^"]*)"')
FIELDS = re.compile(r"\{(\w+)\}")


def keys() -> set[str]:
    found: set[str] = set()
    for path in [*(ROOT / "src").glob("*.py"), ROOT / "install.py"]:
        for literal in PY_CALL.findall(path.read_text(encoding="utf-8")):
            found.add(ast.literal_eval(literal))
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for literal in JS_CALL.findall(html):
        found.add(json.loads(literal))
    found.update(HTML_ATTR.findall(html))
    sys.path.insert(0, str(ROOT / "src"))
    import avisos  # noqa: E402
    found.update(avisos.LEVEL_LABELS.values())
    found.update(avisos.PHENOMENA.values())
    import areas  # noqa: E402
    found.update(name for _, name in areas.COUNTRIES.values())
    return found


def main() -> int:
    wanted = keys()
    if "--list" in sys.argv:
        print(json.dumps(sorted(wanted), ensure_ascii=False, indent=1))
        return 0
    errors = []
    for code in ("en", "fr", "it", "de"):
        path = ROOT / "i18n" / f"{code}.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"{code}: {exc}")
            continue
        for key in sorted(wanted - data.keys()):
            errors.append(f"{code}: falta «{key}»")
        for key in sorted(data.keys() - wanted):
            errors.append(f"{code}: sobra «{key}»")
        for key in sorted(wanted & data.keys()):
            if not str(data[key]).strip():
                errors.append(f"{code}: vacío «{key}»")
            elif set(FIELDS.findall(key)) != set(FIELDS.findall(data[key])):
                errors.append(f"{code}: cambian los valores en «{key}»")
    for line in errors:
        print(line)
    print(f"i18n: {len(wanted)} textos, {len(errors)} errores")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
