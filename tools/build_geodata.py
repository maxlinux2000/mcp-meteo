# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Genera src/geodata.json a partir de Natural Earth (dominio público).

Herramienta para quien desarrolla; el servidor solo lee el JSON resultante.

    pip install shapely
    curl -LO https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_0_countries.geojson
    curl -LO https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_1_states_provinces.geojson
    python tools/build_geodata.py ne_10m_admin_0_countries.geojson ne_10m_admin_1_states_provinces.geojson

Contenido:
- provinces: por código INE, cajas de cobertura [oeste, sur, este, norte] de cada provincia española.
- countries: por código ISO de cada país de MeteoAlarm, su canal, sus cajas de cobertura, su caja
  exterior y los centros de sus regiones (para colocar marcadores de avisos sin polígono).

Las cajas quedan dentro de la zona permitida: el territorio ampliado 3 km hacia el mar (para cubrir
la costa) y recortado 2 km frente a otros países y 0,5 km frente a otras provincias.
"""
from __future__ import annotations

import json
import math
import sys
import unicodedata
from pathlib import Path

try:
    import shapely
    from shapely.geometry import box, shape
    from shapely.ops import unary_union
    from shapely.prepared import prep
except ImportError:
    sys.exit("Falta shapely: pip install shapely")

OUT = Path(__file__).resolve().parent.parent / "src" / "geodata.json"

# Países de MeteoAlarm (sin España, que va por AEMET, ni Israel, que no es Europa).
COUNTRIES = {
    "AD": ("andorra", "AND"), "AT": ("austria", "AUT"), "BE": ("belgium", "BEL"),
    "BA": ("bosnia-herzegovina", "BIH"), "BG": ("bulgaria", "BGR"), "HR": ("croatia", "HRV"),
    "CY": ("cyprus", "CYP"), "CZ": ("czechia", "CZE"), "DK": ("denmark", "DNK"), "EE": ("estonia", "EST"),
    "FI": ("finland", "FIN"), "FR": ("france", "FRA"), "DE": ("germany", "DEU"), "GR": ("greece", "GRC"),
    "HU": ("hungary", "HUN"), "IS": ("iceland", "ISL"), "IE": ("ireland", "IRL"), "IT": ("italy", "ITA"),
    "LV": ("latvia", "LVA"), "LT": ("lithuania", "LTU"), "LU": ("luxembourg", "LUX"), "MT": ("malta", "MLT"),
    "MD": ("moldova", "MDA"), "ME": ("montenegro", "MNE"), "NL": ("netherlands", "NLD"),
    "MK": ("republic-of-north-macedonia", "MKD"), "NO": ("norway", "NOR"), "PL": ("poland", "POL"),
    "PT": ("portugal", "PRT"), "RO": ("romania", "ROU"), "RS": ("serbia", "SRB"), "SK": ("slovakia", "SVK"),
    "SI": ("slovenia", "SVN"), "SE": ("sweden", "SWE"), "CH": ("switzerland", "CHE"), "UA": ("ukraine", "UKR"),
    "GB": ("united-kingdom", "GBR"),
}
# ISO 3166-2 de Natural Earth → código INE de provincia (el de las zonas de AEMET).
ES_INE = {
    "ES-VI": "01", "ES-AB": "02", "ES-A": "03", "ES-AL": "04", "ES-AV": "05", "ES-BA": "06", "ES-PM": "07",
    "ES-B": "08", "ES-BU": "09", "ES-CC": "10", "ES-CA": "11", "ES-CS": "12", "ES-CR": "13", "ES-CO": "14",
    "ES-C": "15", "ES-CU": "16", "ES-GI": "17", "ES-GR": "18", "ES-GU": "19", "ES-SS": "20", "ES-H": "21",
    "ES-HU": "22", "ES-J": "23", "ES-LE": "24", "ES-L": "25", "ES-LO": "26", "ES-LU": "27", "ES-M": "28",
    "ES-MA": "29", "ES-MU": "30", "ES-NA": "31", "ES-OR": "32", "ES-O": "33", "ES-P": "34", "ES-GC": "35",
    "ES-PO": "36", "ES-SA": "37", "ES-TF": "38", "ES-S": "39", "ES-SG": "40", "ES-SE": "41", "ES-SO": "42",
    "ES-T": "43", "ES-TE": "44", "ES-TO": "45", "ES-V": "46", "ES-VA": "47", "ES-BI": "48", "ES-ZA": "49",
    "ES-Z": "50", "ES-CE": "51", "ES-ML": "52",
}
EUROPE = box(-25.0, 34.0, 45.0, 72.0)          # deja fuera territorios de ultramar
CRIMEA = box(32.4, 44.3, 36.7, 46.25)           # sin cobertura: no consta que se avise allí
SEA_KM, FOREIGN_KM, PROVINCE_KM = 3.0, 2.0, 0.5


def fold(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text or "")
    return " ".join("".join(c for c in norm if not unicodedata.combining(c)).lower().split())


def km_proj(lat0: float):
    k = (111.32 * math.cos(math.radians(lat0)), 110.57)
    to = lambda g: shapely.transform(g, lambda c: c * k)            # noqa: E731
    back = lambda g: shapely.transform(g, lambda c: c / k)          # noqa: E731
    return to, back


def buffer_km(geom, km: float, lat0: float):
    to, back = km_proj(lat0)
    return back(to(geom).buffer(km))


def quad_boxes(allowed, unit: float) -> list[list[float]]:
    """Cajas dentro de `allowed`: subdivisión en cuadrantes sobre una rejilla de `unit` grados.

    Una celda entra solo si está entera dentro de la zona permitida. Después se fusionan las
    celdas contiguas (primero en horizontal y luego en vertical) para reducir el número de cajas.
    """
    if allowed.is_empty:
        return []
    w, s, e, n = allowed.bounds
    nx, ny = math.ceil((e - w) / unit), math.ceil((n - s) / unit)
    size = 1 << max(0, math.ceil(math.log2(max(nx, ny, 1))))
    pa = prep(allowed)
    cells, stack = [], [(0, 0, size)]
    while stack:
        x, y, sz = stack.pop()
        cb = box(w + x * unit, s + y * unit, w + (x + sz) * unit, s + (y + sz) * unit)
        if not pa.intersects(cb):
            continue
        if pa.contains(cb):
            cells.append([x, y, x + sz, y + sz])
        elif sz > 1:
            h = sz // 2
            stack += [(x, y, h), (x + h, y, h), (x, y + h, h), (x + h, y + h, h)]

    # Celdas → tramos por fila → tramos iguales en filas consecutivas se unen en una caja.
    rows: dict[int, list[tuple[int, int]]] = {}
    for x0, y0, x1, y1 in cells:
        for y in range(y0, y1):
            rows.setdefault(y, []).append((x0, x1))
    runs: dict[int, list[tuple[int, int]]] = {}
    for y, spans in rows.items():
        spans.sort()
        merged = [list(spans[0])]
        for a, b in spans[1:]:
            if a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        runs[y] = [tuple(m) for m in merged]
    cells, open_boxes = [], {}
    for y in range(0, size + 1):
        current = set(runs.get(y, []))
        for span in list(open_boxes):
            if span not in current:
                y0 = open_boxes.pop(span)
                cells.append([span[0], y0, span[1], y])
        for span in current:
            open_boxes.setdefault(span, y)
    boxes = []
    for x0, y0, x1, y1 in sorted(cells, key=lambda c: (c[1], c[0])):
        bx = [math.ceil((w + x0 * unit) * 10000) / 10000, math.ceil((s + y0 * unit) * 10000) / 10000,
              math.floor((w + x1 * unit) * 10000) / 10000, math.floor((s + y1 * unit) * 10000) / 10000]
        if bx[0] < bx[2] and bx[1] < bx[3]:
            boxes.append(bx)
    return boxes


def region_names(p: dict) -> list[str]:
    names = set()
    for key in ("name", "name_local", "name_en", "name_es", "name_fr", "name_de", "name_it", "woe_name", "gn_name"):
        if p.get(key):
            names.add(fold(p[key]))
    for alt in (p.get("name_alt") or "").split("|"):
        if alt.strip():
            names.add(fold(alt))
    return sorted(n for n in names if n)


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    adm0 = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["features"]
    adm1 = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))["features"]
    countries = {f["properties"]["ADM0_A3"]: shape(f["geometry"]).buffer(0) for f in adm0}

    def foreign_near(a3: str, geom, extra_km: float = 60):
        lat0 = geom.centroid.y
        zone = buffer_km(box(*geom.bounds), extra_km, lat0)
        near = [g for k, g in countries.items() if k != a3 and g.intersects(zone)]
        return buffer_km(unary_union(near), FOREIGN_KM, lat0) if near else None

    out = {"source": "Natural Earth 1:10m (public domain)", "provinces": {}, "countries": {}}

    # Provincias españolas
    provs = {ES_INE[f["properties"]["iso_3166_2"]]: shape(f["geometry"]).buffer(0)
             for f in adm1 if f["properties"]["adm0_a3"] == "ESP"}
    foreign_es = foreign_near("ESP", countries["ESP"], 30)
    for ine, geom in sorted(provs.items()):
        lat0 = geom.centroid.y
        allowed = buffer_km(geom, SEA_KM, lat0)
        others = unary_union([g for k, g in provs.items() if k != ine and g.intersects(buffer_km(geom, 20, lat0))])
        if not others.is_empty:
            allowed = allowed.difference(buffer_km(others, PROVINCE_KM, lat0))
        if foreign_es is not None:
            allowed = allowed.difference(foreign_es)
        boxes = quad_boxes(allowed, unit=0.01)
        out["provinces"][ine] = {"boxes": boxes}
        print(f"provincia {ine}: {len(boxes)} cajas")

    # Países de MeteoAlarm
    for iso, (slug, a3) in sorted(COUNTRIES.items()):
        geom = countries[a3].intersection(EUROPE)
        if iso == "UA":
            geom = geom.difference(CRIMEA)
        lat0 = geom.centroid.y
        allowed = buffer_km(geom, SEA_KM, lat0).intersection(EUROPE)
        if iso == "UA":
            allowed = allowed.difference(CRIMEA)
        foreign = foreign_near(a3, geom)
        if foreign is not None:
            allowed = allowed.difference(foreign)
        boxes = quad_boxes(allowed, unit=0.02)
        regions = []
        for f in adm1:
            p = f["properties"]
            if p["adm0_a3"] != a3:
                continue
            g = shape(f["geometry"]).buffer(0)
            pt = g.representative_point()
            if not EUROPE.contains(pt):
                continue
            regions.append([region_names(p), round(pt.y, 4), round(pt.x, 4)])
        w, s, e, n = geom.bounds
        out["countries"][iso] = {"slug": slug, "bbox": [round(w, 3), round(s, 3), round(e, 3), round(n, 3)],
                                 "boxes": boxes, "regions": regions}
        print(f"país {iso} ({slug}): {len(boxes)} cajas, {len(regions)} regiones")

    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"escrito {OUT} ({OUT.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
