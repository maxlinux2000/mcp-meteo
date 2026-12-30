# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Comprueba que las cajas de cobertura hechas a mano para España (areas.COVERAGE_ES)
no pisan otros países. Las de provincias y países europeos salen de
tools/build_geodata.py, que ya deja los márgenes al generarlas.

Herramienta para quien desarrolla, no para el servidor ni para el CI: necesita
shapely y las fronteras 1:10m de Natural Earth (dominio público).

    pip install shapely
    curl -LO https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_0_countries.geojson
    python tools/check_coverage.py ne_10m_admin_0_countries.geojson [margen_km]

Falla si alguna caja queda a menos de `margen_km` (1 por defecto) de Francia,
Andorra, Portugal, Marruecos, Gibraltar o Argelia.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import avisos  # noqa: E402

NEIGHBOURS = {"France", "Andorra", "Portugal", "Morocco", "Gibraltar", "Algeria"}


def main() -> int:
    try:
        import shapely
        from shapely.geometry import box, shape
    except ImportError:
        print("Falta shapely: pip install shapely")
        return 2
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    margin = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
    doc = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    foreign = [(f["properties"]["ADMIN"], shape(f["geometry"])) for f in doc["features"]
               if f["properties"].get("ADMIN") in NEIGHBOURS]
    bad = 0
    for b in avisos.COVERAGE_AE:
        lat0 = (b[1] + b[3]) / 2
        k = [111.32 * math.cos(math.radians(lat0)), 110.57]
        to_km = lambda g: shapely.transform(g, lambda c: c * k)  # noqa: E731
        km, name = min((to_km(box(*b)).distance(to_km(g)), n) for n, g in foreign)
        mark = "" if km >= margin else "  <-- demasiado cerca"
        bad += km < margin
        print(f"{str(b):36s} {name:9s} {km:6.1f} km{mark}")
    print(f"cajas: {len(avisos.COVERAGE_AE)}, por debajo de {margin} km: {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
