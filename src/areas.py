# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Zonas que puede vigilar mcp-meteo: España (AEMET) por provincias y países de Europa (MeteoAlarm).

Identificadores de zona en la configuración:
- "ES": toda España (AEMET).
- "ES-08": una provincia española, por su código INE.
- "FR", "DE"…: un país de MeteoAlarm, por su código ISO 3166-1.

Las cajas de cobertura y los centros de región salen de src/geodata.json, generado con
tools/build_geodata.py a partir de Natural Earth (dominio público).
"""
from __future__ import annotations

import json
import unicodedata
from functools import lru_cache
from pathlib import Path

GEODATA = Path(__file__).resolve().parent / "geodata.json"

# Comunidades autónomas con sus provincias (códigos INE). El código de comunidad es el de AEMET.
COMMUNITIES = [
    ("61", "Andalucía", ["04", "11", "14", "18", "21", "23", "29", "41"]),
    ("62", "Aragón", ["22", "44", "50"]),
    ("63", "Asturias", ["33"]),
    ("64", "Illes Balears", ["07"]),
    ("65", "Canarias", ["35", "38"]),
    ("66", "Cantabria", ["39"]),
    ("67", "Castilla y León", ["05", "09", "24", "34", "37", "40", "42", "47", "49"]),
    ("68", "Castilla-La Mancha", ["02", "13", "16", "19", "45"]),
    ("69", "Cataluña", ["08", "17", "25", "43"]),
    ("70", "Extremadura", ["06", "10"]),
    ("71", "Galicia", ["15", "27", "32", "36"]),
    ("72", "Comunidad de Madrid", ["28"]),
    ("73", "Región de Murcia", ["30"]),
    ("74", "Navarra", ["31"]),
    ("75", "País Vasco", ["01", "20", "48"]),
    ("76", "La Rioja", ["26"]),
    ("77", "Comunitat Valenciana", ["03", "12", "46"]),
    ("78", "Ceuta", ["51"]),
    ("79", "Melilla", ["52"]),
]
COMMUNITY_NAMES = {code: name for code, name, _ in COMMUNITIES}
COMMUNITY_OF = {prov: code for code, _, provs in COMMUNITIES for prov in provs}

# Nombre oficial de cada provincia, para mostrarlo (los nombres propios no se traducen).
PROVINCE_NAMES = {
    "01": "Araba/Álava", "02": "Albacete", "03": "Alicante/Alacant", "04": "Almería", "05": "Ávila",
    "06": "Badajoz", "07": "Illes Balears", "08": "Barcelona", "09": "Burgos", "10": "Cáceres",
    "11": "Cádiz", "12": "Castellón/Castelló", "13": "Ciudad Real", "14": "Córdoba", "15": "A Coruña",
    "16": "Cuenca", "17": "Girona", "18": "Granada", "19": "Guadalajara", "20": "Gipuzkoa",
    "21": "Huelva", "22": "Huesca", "23": "Jaén", "24": "León", "25": "Lleida", "26": "La Rioja",
    "27": "Lugo", "28": "Madrid", "29": "Málaga", "30": "Murcia", "31": "Navarra", "32": "Ourense",
    "33": "Asturias", "34": "Palencia", "35": "Las Palmas", "36": "Pontevedra", "37": "Salamanca",
    "38": "Santa Cruz de Tenerife", "39": "Cantabria", "40": "Segovia", "41": "Sevilla", "42": "Soria",
    "43": "Tarragona", "44": "Teruel", "45": "Toledo", "46": "Valencia/València", "47": "Valladolid",
    "48": "Bizkaia", "49": "Zamora", "50": "Zaragoza", "51": "Ceuta", "52": "Melilla",
}
# Otros nombres con los que se busca cada provincia («Gerona», «Vizcaya»…).
PROVINCE_ALIASES = {
    "01": "Araba Álava Alava", "03": "Alicante Alacant", "07": "Illes Balears Baleares", "12": "Castellón Castelló",
    "15": "A Coruña La Coruña", "17": "Girona Gerona", "20": "Gipuzkoa Guipúzcoa", "25": "Lleida Lérida",
    "31": "Navarra Nafarroa", "32": "Ourense Orense", "46": "Valencia València", "48": "Bizkaia Vizcaya",
}
CANARY_PROVINCES = {
    "38": ("tenerife", "la palma", "gomera", "hierro"),
    "35": ("gran canaria", "lanzarote", "fuerteventura", "graciosa"),
}

# Países de MeteoAlarm: código ISO → (canal, nombre en español; se traduce con t()).
# España va por AEMET; Israel no se incluye porque no es Europa.
COUNTRIES = {
    "AD": ("andorra", "Andorra"), "AT": ("austria", "Austria"), "BE": ("belgium", "Bélgica"),
    "BA": ("bosnia-herzegovina", "Bosnia y Herzegovina"), "BG": ("bulgaria", "Bulgaria"),
    "HR": ("croatia", "Croacia"), "CY": ("cyprus", "Chipre"), "CZ": ("czechia", "Chequia"),
    "DK": ("denmark", "Dinamarca"), "EE": ("estonia", "Estonia"), "FI": ("finland", "Finlandia"),
    "FR": ("france", "Francia"), "DE": ("germany", "Alemania"), "GR": ("greece", "Grecia"),
    "HU": ("hungary", "Hungría"), "IS": ("iceland", "Islandia"), "IE": ("ireland", "Irlanda"),
    "IT": ("italy", "Italia"), "LV": ("latvia", "Letonia"), "LT": ("lithuania", "Lituania"),
    "LU": ("luxembourg", "Luxemburgo"), "MT": ("malta", "Malta"), "MD": ("moldova", "Moldavia"),
    "ME": ("montenegro", "Montenegro"), "NL": ("netherlands", "Países Bajos"),
    "MK": ("republic-of-north-macedonia", "Macedonia del Norte"), "NO": ("norway", "Noruega"),
    "PL": ("poland", "Polonia"), "PT": ("portugal", "Portugal"), "RO": ("romania", "Rumanía"),
    "RS": ("serbia", "Serbia"), "SK": ("slovakia", "Eslovaquia"), "SI": ("slovenia", "Eslovenia"),
    "SE": ("sweden", "Suecia"), "CH": ("switzerland", "Suiza"), "UA": ("ukraine", "Ucrania"),
    "GB": ("united-kingdom", "Reino Unido"),
}
METEOALARM_FEED = "https://feeds.meteoalarm.org/feeds/meteoalarm-legacy-atom-{slug}"

# Cobertura de toda España (cajas hechas a mano y comprobadas contra las fronteras).
# Quedan DENTRO del territorio: cerca de otro país se responde «no puedo confirmarlo».
COVERAGE_ES = [
    [-6.1, 37.4, -0.9, 42.5],     # centro peninsular
    [-6.92, 38.0, -6.1, 39.5],    # Extremadura oeste
    [-7.0, 38.75, -6.92, 38.93],  # Badajoz
    [-6.75, 39.5, -6.1, 40.8],    # Cáceres y Salamanca oeste
    [-9.3, 42.2, -8.0, 43.8],     # Galicia oeste
    [-8.0, 42.2, -4.5, 43.6],     # Galicia este, Asturias, León
    [-4.5, 42.5, -1.83, 43.6],    # Cantabria, País Vasco, norte de Burgos (sin llegar al Bidasoa)
    [-1.8, 42.3, -0.8, 42.85],    # Navarra
    [-0.8, 42.3, 0.6, 42.6],      # Pirineo aragonés
    [0.6, 42.3, 1.35, 42.6],      # Pirineo de Lleida
    [0.74, 42.6, 0.98, 42.76],    # Val d'Aran
    [1.35, 42.3, 1.95, 42.36],    # Alt Urgell y Cerdanya, sin llegar a Andorra
    [2.76, 42.3, 3.35, 42.39],    # Alt Empordà
    [3.1, 41.6, 3.35, 42.3],      # Costa Brava
    [-1.8, 40.5, 3.1, 42.3],      # Aragón y Cataluña
    [-0.9, 37.6, 0.3, 40.5],      # Comunitat Valenciana y Murcia este
    [-6.0, 36.2, -0.9, 37.4],     # Andalucía sur y Almería
    [-6.4, 36.3, -6.0, 37.4],     # Cádiz
    [-7.3, 37.15, -6.0, 37.6],    # Huelva
    [1.1, 38.6, 4.4, 40.1],       # Illes Balears
    [-18.2, 27.6, -13.3, 29.5],   # Canarias
    [-5.35, 35.875, -5.28, 35.915],  # Ceuta
    [-2.945, 35.286, -2.925, 35.30],  # Melilla
]


def fold(text: str) -> str:
    """Minúsculas, sin acentos y con espacios simples, para comparar nombres."""
    norm = unicodedata.normalize("NFKD", text or "")
    return " ".join("".join(c for c in norm if not unicodedata.combining(c)).lower().split())


@lru_cache(maxsize=1)
def geodata() -> dict:
    try:
        return json.loads(GEODATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"provinces": {}, "countries": {}}


def is_valid(area: str) -> bool:
    if area == "ES":
        return True
    if area.startswith("ES-"):
        return area[3:] in PROVINCE_NAMES
    return area in COUNTRIES


def source_of(area: str) -> str:
    """Fuente de una zona: "ES" (AEMET) o el código del país (MeteoAlarm)."""
    return "ES" if area == "ES" or area.startswith("ES-") else area


def clean(areas: list) -> list[str]:
    """Zonas válidas, sin repetir y en orden. Con toda España, sobran las provincias sueltas."""
    out = []
    for a in areas or []:
        if isinstance(a, str) and is_valid(a) and a not in out:
            out.append(a)
    if "ES" in out:
        out = [a for a in out if not a.startswith("ES-")]
    return out


def provinces_of(areas: list[str]) -> set[str] | None:
    """Provincias elegidas, o None si se vigila toda España (o ninguna parte de España)."""
    if "ES" in areas:
        return None
    return {a[3:] for a in areas if a.startswith("ES-")}


def coverage_boxes(area: str) -> list[list[float]]:
    if area == "ES":
        return COVERAGE_ES
    if area.startswith("ES-"):
        return geodata()["provinces"].get(area[3:], {}).get("boxes", [])
    return geodata()["countries"].get(area, {}).get("boxes", [])


def country_bbox(iso: str) -> list[float] | None:
    return geodata()["countries"].get(iso, {}).get("bbox")


def region_point(iso: str, name: str) -> tuple[float, float] | None:
    """Centro de la región de Natural Earth que se llama exactamente así (sin acentos ni mayúsculas)."""
    key = fold(name)
    if not key:
        return None
    for names, lat, lon in geodata()["countries"].get(iso, {}).get("regions", []):
        if key in names:
            return lat, lon
    return None


def province_of_aemet_zone(zone: str, area_name: str) -> str:
    """Provincia (INE) de una zona de AEMET. El código es CCPPZZ, salvo en Baleares y Canarias."""
    if zone[:2] == "64":
        return "07"
    if zone[:2] == "65":
        name = fold(area_name)
        for prov, islands in CANARY_PROVINCES.items():
            if any(i in name for i in islands):
                return prov
        return ""
    return zone[2:4]


def migrate_channels(channels: list) -> list[str]:
    """Configuración anterior a la 0.4 (canales de AEMET) → zonas."""
    if not channels or "AE" in channels:
        return ["ES"]
    areas = []
    for ch in channels:
        for code, _, provs in COMMUNITIES:
            if ch == f"AC{code}":
                areas += [f"ES-{p}" for p in provs]
    return clean(areas) or ["ES"]
