# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Avisos meteorológicos de AEMET: descarga, lectura CAP y consultas.

Flujo:
1. Se descarga el canal RSS de AEMET (España o una comunidad).
2. Su primer elemento enlaza un .tar.gz con todos los avisos activos; si no
   está, se descargan los mensajes CAP sueltos que enlaza el canal.
3. Cada mensaje CAP (XML) se convierte en un aviso con su nivel, fenómeno,
   vigencia y polígonos.
4. Se descartan los avisos verdes, los caducados y los sustituidos por un
   Update, y el resultado se guarda en data/avisos.geojson (escritura atómica).

Todas las consultas leen lo que hay en memoria: no hay red en las herramientas,
salvo en meteo_update.
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import ssl
import tarfile
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

from i18n import number, t

VERSION = "0.3.0"
USER_AGENT = f"mcp-meteo/{VERSION} (+https://github.com/maxlinux2000/mcp-meteo)"
FEED_BASE = "https://www.aemet.es/documentos_d/eltiempo/prediccion/avisos/rss/"
AEMET_WEB = "https://www.aemet.es/es/eltiempo/prediccion/avisos"
CAP_NS = "{urn:oasis:names:tc:emergency:cap:1.2}"
MAX_DOWNLOAD = 30 * 1024 * 1024
MAX_SINGLE_FILES = 400

# Ámbitos de los canales de AEMET. "AE" es España entera; "ACxx", una comunidad.
CHANNELS = [
    ("AE", "España"),
    ("AC61", "Andalucía"),
    ("AC62", "Aragón"),
    ("AC63", "Asturias"),
    ("AC64", "Illes Balears"),
    ("AC65", "Canarias"),
    ("AC66", "Cantabria"),
    ("AC67", "Castilla y León"),
    ("AC68", "Castilla-La Mancha"),
    ("AC69", "Cataluña"),
    ("AC70", "Extremadura"),
    ("AC71", "Galicia"),
    ("AC72", "Comunidad de Madrid"),
    ("AC73", "Región de Murcia"),
    ("AC74", "Navarra"),
    ("AC75", "País Vasco"),
    ("AC76", "La Rioja"),
    ("AC77", "Comunitat Valenciana"),
    ("AC78", "Ceuta"),
    ("AC79", "Melilla"),
]
CHANNEL_NAMES = dict(CHANNELS)

# Códigos INE de provincia: las zonas de aviso peninsulares se codifican CCPPZZ
# (comunidad, provincia, zona). En Canarias el código no es el de provincia, así
# que allí la provincia se deduce del nombre de la isla.
PROVINCES = {
    "01": "Araba Álava", "02": "Albacete", "03": "Alicante Alacant", "04": "Almería", "05": "Ávila",
    "06": "Badajoz", "07": "Illes Balears Baleares", "08": "Barcelona", "09": "Burgos", "10": "Cáceres",
    "11": "Cádiz", "12": "Castellón Castelló", "13": "Ciudad Real", "14": "Córdoba", "15": "A Coruña La Coruña",
    "16": "Cuenca", "17": "Girona Gerona", "18": "Granada", "19": "Guadalajara", "20": "Gipuzkoa Guipúzcoa",
    "21": "Huelva", "22": "Huesca", "23": "Jaén", "24": "León", "25": "Lleida Lérida", "26": "La Rioja",
    "27": "Lugo", "28": "Madrid", "29": "Málaga", "30": "Murcia", "31": "Navarra Nafarroa", "32": "Ourense Orense",
    "33": "Asturias", "34": "Palencia", "36": "Pontevedra", "37": "Salamanca", "39": "Cantabria",
    "40": "Segovia", "41": "Sevilla", "42": "Soria", "43": "Tarragona", "44": "Teruel", "45": "Toledo",
    "46": "Valencia València", "47": "Valladolid", "48": "Bizkaia Vizcaya", "49": "Zamora", "50": "Zaragoza",
    "51": "Ceuta", "52": "Melilla",
}
CANARY_PROVINCES = {
    "Santa Cruz de Tenerife": ("tenerife", "la palma", "gomera", "hierro"),
    "Las Palmas": ("gran canaria", "lanzarote", "fuerteventura", "graciosa"),
}
# Palabras que no sirven para la búsqueda aproximada por palabras sueltas.
STOPWORDS = {"santa", "sant", "santo", "norte", "sur", "este", "oeste", "costa", "litoral", "interior", "zona",
             "zonas", "provincia", "comunidad", "region", "isla", "islas", "ciudad", "municipio", "pueblo",
             "del", "las", "los", "de", "la", "el", "y"}

LEVELS = {"amarillo": 1, "naranja": 2, "rojo": 3}
SEVERITY_LEVEL = {"moderate": "amarillo", "severe": "naranja", "extreme": "rojo"}
LEVEL_ALIASES = {
    "amarillo": "amarillo", "yellow": "amarillo", "jaune": "amarillo", "giallo": "amarillo",
    "naranja": "naranja", "orange": "naranja", "arancione": "naranja",
    "rojo": "rojo", "red": "rojo", "rouge": "rojo", "rosso": "rojo",
}

# Nombres de nivel y de fenómeno para mostrar (se traducen con t()).
LEVEL_LABELS = {"amarillo": "Amarillo", "naranja": "Naranja", "rojo": "Rojo"}
PHENOMENA = {
    "PR": "Lluvias", "NE": "Nevadas", "VI": "Vientos", "TO": "Tormentas",
    "AT": "Temperaturas máximas", "BT": "Temperaturas mínimas", "CO": "Costeros",
    "VS": "Polvo en suspensión", "AL": "Aludes", "GA": "Galernas",
    "RI": "Rissagas", "NI": "Nieblas", "DH": "Deshielos",
}

DEFAULT_CONFIG = {
    "channels": ["AE"],
    "interval_min": 15,
    "max_age_min": 60,
    "hours": 48,
    "page_chars": 4000,
}
LIMITS = {"interval_min": (5, 1440), "max_age_min": (15, 1440), "hours": (1, 168), "page_chars": (1000, 20000)}


class UserError(Exception):
    """Error que ve el usuario. El texto va en español y se traduce al final."""

    def __init__(self, text: str, **values):
        super().__init__(text)
        self.text = text
        self.values = values

    def translate(self, lang: str) -> str:
        return t(self.text, lang, **self.values)


# ---------------------------------------------------------------- ficheros

def write_atomic(path: Path, data: bytes | str) -> None:
    """Escribe a un temporal y lo renombra, para que nadie lea un fichero a medias."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    for attempt in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # Windows: otro proceso lo tiene abierto un instante
            if attempt == 9:
                raise
            time.sleep(0.1)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# ---------------------------------------------------------------- red

def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def download(url: str, timeout: int = 30) -> bytes:
    if urlparse(url).scheme != "https":
        raise UserError("Solo se aceptan direcciones https: {url}", url=url)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
        data = resp.read(MAX_DOWNLOAD + 1)
    if len(data) > MAX_DOWNLOAD:
        raise UserError("La respuesta de AEMET es demasiado grande")
    return data


def feed_url(channel: str) -> str:
    return f"{FEED_BASE}CAP_AF{channel}_RSS.xml"


def feed_links(xml_bytes: bytes, base: str) -> list[str]:
    """Enlaces de un canal RSS 2.0 o Atom, en el orden del canal."""
    root = ET.fromstring(xml_bytes)
    links: list[str] = []
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "item":
            link = el.findtext("link") or el.findtext("guid")
            if link:
                links.append(urljoin(base, link.strip()))
        elif tag == "entry":
            for child in el:
                if child.tag.rsplit("}", 1)[-1] == "link" and child.get("href"):
                    links.append(urljoin(base, child.get("href").strip()))
                    break
    return links


def cap_files_from_tar(data: bytes) -> list[bytes]:
    """Mensajes CAP de un .tar.gz. Solo lee ficheros normales .xml, sin extraer a disco."""
    out: list[bytes] = []
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
        for member in tar.getmembers():
            if member.isfile() and member.name.lower().endswith(".xml") and member.size < 5 * 1024 * 1024:
                fh = tar.extractfile(member)
                if fh:
                    out.append(fh.read())
    return out


# ---------------------------------------------------------------- CAP

def _txt(el, name: str) -> str:
    found = el.find(CAP_NS + name)
    return (found.text or "").strip() if found is not None and found.text else ""


def _named_values(info, element: str) -> dict[str, str]:
    values = {}
    for item in info.findall(CAP_NS + element):
        values[_txt(item, "valueName")] = _txt(item, "value")
    return values


def parse_time(value: str) -> datetime | None:
    if not value:
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def parse_polygon(text: str) -> list[list[float]]:
    """'lat,lon lat,lon …' de CAP → [[lon, lat], …] de GeoJSON, con el anillo cerrado."""
    ring = []
    for pair in text.split():
        try:
            lat, lon = (float(v) for v in pair.split(","))
        except ValueError:
            continue
        ring.append([lon, lat])
    if len(ring) >= 3 and ring[0] != ring[-1]:
        ring.append(ring[0])
    return ring if len(ring) >= 4 else []


def _info_text(info) -> dict[str, str]:
    params = _named_values(info, "parameter")
    detail = params.get("AEMET-Meteoalerta parametro", "")
    parts = detail.split(";")
    return {
        "headline": _txt(info, "headline"),
        "event": _txt(info, "event"),
        "description": _txt(info, "description"),
        "instruction": _txt(info, "instruction"),
        # Los costeros llegan como «CO;Costeros;», sin valor: entonces vale la descripción
        # («Viento del norte … olas de 2 a 3 m»).
        "parameter": (f"{parts[1]}: {parts[2]}" if len(parts) >= 3 and parts[2].strip()
                      else _txt(info, "description").rstrip(".") or detail),
        "area": _txt(info.find(CAP_NS + "area"), "areaDesc") if info.find(CAP_NS + "area") is not None else "",
        "web": _txt(info, "web"),
    }


def parse_cap(xml_bytes: bytes) -> dict | None:
    """Un mensaje CAP de AEMET → un aviso, o None si no es un aviso amarillo, naranja o rojo."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return None
    if root.tag != CAP_NS + "alert":
        return None
    infos = root.findall(CAP_NS + "info")
    if not infos:
        return None
    by_lang = {(_txt(i, "language") or "es-ES")[:2].lower(): i for i in infos}
    main = by_lang.get("es")
    if main is None:
        main = infos[0]

    params = _named_values(main, "parameter")
    level = (params.get("AEMET-Meteoalerta nivel") or "").strip().lower()
    if level not in LEVELS:
        level = SEVERITY_LEVEL.get(_txt(main, "severity").lower(), "")
    if level not in LEVELS:  # verde / sin aviso (Minor)
        return None

    area = main.find(CAP_NS + "area")
    polygons, zone = [], ""
    if area is not None:
        for poly in area.findall(CAP_NS + "polygon"):
            ring = parse_polygon(poly.text or "")
            if ring:
                polygons.append(ring)
        zone = _named_values(area, "geocode").get("AEMET-Meteoalerta zona", "")

    code = _named_values(main, "eventCode").get("AEMET-Meteoalerta fenomeno", "").split(";")[0].strip()
    refs = [r.split(",")[1] for r in _txt(root, "references").split() if r.count(",") >= 2]
    onset = _txt(main, "onset") or _txt(main, "effective")
    return {
        "id": _txt(root, "identifier"),
        "sent": _txt(root, "sent"),
        "msg_type": _txt(root, "msgType"),
        "references": refs,
        "effective": _txt(main, "effective"),
        "onset": onset,
        "expires": _txt(main, "expires"),
        "level": level,
        "phenomenon": code,
        "zone": zone,
        "coastal": zone.upper().endswith("C"),
        "probability": params.get("AEMET-Meteoalerta probabilidad", ""),
        "text": {lang: _info_text(info) for lang, info in by_lang.items() if lang in ("es", "en")},
        "polygons": polygons,
    }


def current_alerts(alerts: list[dict], now: datetime) -> list[dict]:
    """Quita duplicados, los sustituidos por un Update, las bajas y los caducados."""
    unique = {a["id"]: a for a in alerts if a.get("id")}
    replaced = {ref for a in unique.values() for ref in a["references"]}
    out = []
    for alert in unique.values():
        if alert["id"] in replaced:
            continue
        onset, expires = parse_time(alert["onset"]), parse_time(alert["expires"])
        if not expires or expires <= now:
            continue
        # AEMET da de baja avisos con un Update que caduca en el mismo instante en que se emite.
        if parse_time(alert["effective"]) and parse_time(alert["effective"]) >= expires:
            continue
        if onset and onset >= expires:
            continue
        out.append(alert)
    out.sort(key=lambda a: (-LEVELS[a["level"]], a["onset"], a["text"].get("es", {}).get("area", "")))
    return out


# ---------------------------------------------------------------- geometría

def point_in_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    """Prueba del rayo: ¿está el punto dentro del anillo?"""
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def alert_contains(alert: dict, lat: float, lon: float) -> bool:
    return any(point_in_ring(lon, lat, ring) for ring in alert["polygons"])


# Los polígonos costeros de AEMET son solo de mar, y su borde con tierra es una línea
# simplificada (0,01°). Quien está en la playa puede quedar fuera por poco, así que un
# aviso costero también afecta a los puntos a menos de esta distancia de su zona.
COASTAL_NEAR_KM = 5.0


def distance_km(alert: dict, lat: float, lon: float) -> float:
    """Distancia aproximada (km) del punto al borde más cercano de la zona del aviso."""
    kx, ky = 111.32 * math.cos(math.radians(lat)), 110.57
    best = math.inf
    for ring in alert["polygons"]:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
            ax, ay = (x1 - lon) * kx, (y1 - lat) * ky
            bx, by = (x2 - lon) * kx, (y2 - lat) * ky
            dx, dy = bx - ax, by - ay
            seg = dx * dx + dy * dy
            u = 0.0 if seg == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / seg))
            best = min(best, math.hypot(ax + u * dx, ay + u * dy))
    return best


def match_point(alert: dict, lat: float, lon: float) -> tuple[bool, float | None]:
    """(¿afecta?, km a la zona si no está dentro). Solo los costeros admiten cercanía."""
    if alert_contains(alert, lat, lon):
        return True, None
    if alert["coastal"]:
        d = distance_km(alert, lat, lon)
        if d <= COASTAL_NEAR_KM:
            return True, round(d, 1)
    return False, None


# Zonas que vigila el canal de toda España, como cajas [oeste, sur, este, norte].
# Las cajas quedan DENTRO del territorio a propósito: cerca de Portugal, Francia,
# Andorra, Gibraltar o Marruecos no se cubre todo, para no afirmar nunca «sin
# avisos» en un punto de otro país. Un punto fuera de las cajas recibe «no puedo
# confirmarlo», que es la respuesta segura.
COVERAGE_AE = [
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


def coverage_for(channels: list[str]) -> list[list[float]] | None:
    """Cobertura del canal elegido. Con comunidades sueltas no se declara: así nunca se dice «sin avisos»."""
    return COVERAGE_AE if channels == ["AE"] else None


def in_coverage(boxes: list[list[float]] | None, lat: float, lon: float) -> bool:
    return bool(boxes) and any(w <= lon <= e and s <= lat <= n for w, s, e, n in boxes)


def to_geojson(alerts: list[dict], checked: str | None, max_age_min: int = 60,
               coverage: list[list[float]] | None = None) -> dict:
    """Capa con el formato de MCP-Maps (kind «alerts»). Los campos de más se conservan para recargarla."""
    features = []
    for a in alerts:
        es = a["text"].get("es", {})
        props = {k: a[k] for k in ("id", "zone", "level", "phenomenon", "onset", "expires", "sent", "probability", "coastal")}
        props.update({
            "level_rank": LEVELS[a["level"]],
            "title": es.get("headline", ""),
            "phenomenon_name": PHENOMENA.get(a["phenomenon"], a["phenomenon"]),
            "areas": [es["area"]] if es.get("area") else [],
            "measure": es.get("parameter", ""),
            "description": es.get("instruction", ""),
            "source": "AEMET",
            # Campos propios de mcp-meteo
            "area": es.get("area", ""),
            "headline": es.get("headline", ""),
            "parameter": es.get("parameter", ""),
            "text": a["text"],
            "references": a["references"],
            "effective": a["effective"],
            "msg_type": a["msg_type"],
        })
        features.append({
            "type": "Feature",
            "properties": props,
            "geometry": {"type": "MultiPolygon", "coordinates": [[ring] for ring in a["polygons"]]},
        })
    sent = [a["sent"] for a in alerts if parse_time(a["sent"])]
    doc = {
        "type": "FeatureCollection",
        "source": "AEMET",
        "attribution": "© AEMET. Agencia Estatal de Meteorología",
        "updated": max(sent, key=parse_time) if sent else checked,
        "max_age_min": max_age_min,
        "features": features,
    }
    if checked:
        doc["checked"] = checked
    if coverage:
        doc["coverage"] = coverage
    return doc


def from_geojson(doc: dict) -> list[dict]:
    alerts = []
    for f in doc.get("features", []):
        p = f.get("properties", {})
        try:
            alerts.append({
                "id": p["id"], "sent": p.get("sent", ""), "msg_type": p.get("msg_type", ""),
                "references": p.get("references", []), "effective": p.get("effective", ""),
                "onset": p.get("onset", ""), "expires": p.get("expires", ""), "level": p["level"],
                "phenomenon": p.get("phenomenon", ""), "zone": p.get("zone", ""),
                "coastal": p.get("coastal", False), "probability": p.get("probability", ""),
                "text": p.get("text", {}),
                "polygons": [poly[0] for poly in f.get("geometry", {}).get("coordinates", []) if poly],
            })
        except (KeyError, TypeError, IndexError):
            continue
    return [a for a in alerts if a["level"] in LEVELS]


# ---------------------------------------------------------------- textos

def text_lang(lang: str) -> str:
    """AEMET publica en español e inglés: es para es, en para en, fr e it."""
    return "es" if lang == "es" else "en"


def fmt_time(value: str) -> str:
    when = parse_time(value)
    return when.strftime("%d/%m %H:%M") if when else "?"


def phenomenon_label(alert: dict, lang: str) -> str:
    code = alert["phenomenon"]
    return t(PHENOMENA[code], lang) if code in PHENOMENA else (code or t("Aviso", lang))


def _when(dt: datetime, tz, now: datetime, lang: str) -> str:
    """«hoy a las 18:00», «mañana a las 06:00» o «el 27/12 a las 06:00», en la hora local del aviso."""
    local = dt.astimezone(tz)
    days = (local.date() - now.astimezone(tz).date()).days
    hora = local.strftime("%H:%M")
    if days == 0:
        return t("hoy a las {hora}", lang, hora=hora)
    if days == 1:
        return t("mañana a las {hora}", lang, hora=hora)
    return t("el {fecha} a las {hora}", lang, fecha=local.strftime("%d/%m"), hora=hora)


def status_text(alert: dict, lang: str, now: datetime | None = None) -> str:
    """Estado ya calculado, para que el modelo no tenga que restar fechas.

    «En vigor hasta hoy a las 18:00» o
    «Próximo: empieza mañana a las 06:00 (dentro de 12 h) y termina mañana a las 14:59».
    """
    now = now or datetime.now(timezone.utc)
    onset, expires = parse_time(alert["onset"]), parse_time(alert["expires"])
    if not expires:
        return ""
    tz = (onset or expires).tzinfo
    end = _when(expires, tz, now, lang)
    if not onset or onset <= now:
        return t("En vigor hasta {cuando}", lang, cuando=end)
    minutes = max(1, int((onset - now).total_seconds() // 60))
    if minutes < 60:
        plazo = f"{minutes} min"
    elif minutes < 48 * 60:
        plazo = f"{round(minutes / 60)} h"
    else:
        plazo = t("{n} días", lang, n=round(minutes / 1440))
    return t("Próximo: empieza {cuando} (dentro de {plazo}) y termina {fin}", lang,
             cuando=_when(onset, tz, now, lang), plazo=plazo, fin=end)


def describe(alert: dict, lang: str, now: datetime | None = None) -> str:
    """Un aviso en tres líneas cortas, para el modelo."""
    txt = alert["text"].get(text_lang(lang)) or alert["text"].get("es") or {}
    area = (alert["text"].get("es") or txt).get("area", alert["zone"])
    lines = [
        f"{t(LEVEL_LABELS[alert['level']], lang).upper()} · {phenomenon_label(alert, lang)} · {area}"
        + (f" ({t('costa', lang)})" if alert["coastal"] else ""),
        status_text(alert, lang, now),
    ]
    if alert.get("near_km") is not None:
        lines.append(t("El punto no está dentro de esta zona costera, sino a {km} km: si está en la costa, le afecta.",
                       lang, km=number(alert["near_km"], lang)))
    extra = [x for x in (txt.get("parameter"), alert["probability"] and t("probabilidad {p}", lang, p=alert["probability"])) if x]
    if extra:
        lines.append(" · ".join(extra))
    return "\n".join(lines)


# ---------------------------------------------------------------- estado

class Avisos:
    """Estado del servidor: configuración, avisos en memoria y descarga programada."""

    def __init__(self, home: Path):
        self.home = Path(home)
        self.data = self.home / "data"
        self.data.mkdir(parents=True, exist_ok=True)
        self.geojson_path = self.data / "avisos.geojson"
        self.lock = threading.Lock()
        self.busy = False
        self.config = self._load_config()
        self.state = read_json(self.data / "state.json", {})
        doc = read_json(self.geojson_path, {})
        self.alerts = from_geojson(doc) if isinstance(doc, dict) else []
        # Al arrancar se reescribe la capa con el formato actual (por ejemplo, tras actualizar
        # desde una versión anterior). `checked` sigue siendo la hora de la última descarga correcta.
        if self.state.get("updated"):
            self.write_geojson()

    # -- configuración

    def _load_config(self) -> dict:
        cfg = dict(DEFAULT_CONFIG)
        saved = read_json(self.data / "config.json", {})
        if isinstance(saved, dict):
            cfg.update({k: v for k, v in saved.items() if k in DEFAULT_CONFIG})
        return self._clean(cfg)

    @staticmethod
    def _clean(cfg: dict) -> dict:
        channels = [c for c in cfg.get("channels", []) if c in CHANNEL_NAMES]
        if not channels or "AE" in channels:
            channels = ["AE"]
        cfg["channels"] = channels
        for key, (low, high) in LIMITS.items():
            try:
                cfg[key] = max(low, min(high, int(cfg[key])))
            except (TypeError, ValueError):
                cfg[key] = DEFAULT_CONFIG[key]
        return cfg

    def save_settings(self, values: dict) -> None:
        cfg = dict(self.config)
        for key in LIMITS:
            if key in values:
                try:
                    int(values[key])
                except (TypeError, ValueError):
                    raise UserError("Valor no válido en {campo}", campo=key)
                cfg[key] = values[key]
        if "channels" in values:
            if not isinstance(values["channels"], list):
                raise UserError("Lista de zonas no válida")
            cfg["channels"] = values["channels"]
        self.config = self._clean(cfg)
        write_atomic(self.data / "config.json", json.dumps(self.config, ensure_ascii=False, indent=2))
        if self.state.get("updated"):  # max_age_min y coverage al día sin esperar a la descarga
            self.write_geojson()

    def coverage(self) -> list[list[float]] | None:
        return coverage_for(self.config["channels"])

    def write_geojson(self) -> None:
        doc = to_geojson(self.alerts, self.state.get("updated"), self.config["max_age_min"], self.coverage())
        write_atomic(self.geojson_path, json.dumps(doc, ensure_ascii=False))

    def _save_state(self) -> None:
        write_atomic(self.data / "state.json", json.dumps(self.state, ensure_ascii=False, indent=2))

    # -- antigüedad

    def updated(self) -> datetime | None:
        return parse_time(self.state.get("updated", ""))

    def age_min(self, now: datetime | None = None) -> float | None:
        when = self.updated()
        if not when:
            return None
        return ((now or datetime.now(timezone.utc)) - when).total_seconds() / 60

    def is_stale(self, now: datetime | None = None) -> bool:
        age = self.age_min(now)
        return age is None or age > self.config["max_age_min"]

    # -- descarga

    def fetch(self) -> int:
        """Descarga los avisos de los canales elegidos. Devuelve cuántos hay activos."""
        with self.lock:
            if self.busy:
                raise UserError("Ya hay una descarga en marcha")
            self.busy = True
        self.state["last_attempt"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            caps: list[bytes] = []
            for channel in self.config["channels"]:
                caps += self._fetch_channel(channel)
            now = datetime.now(timezone.utc)
            parsed = [a for a in (parse_cap(c) for c in caps) if a]
            alerts = current_alerts(parsed, now)
            stamp = now.isoformat(timespec="seconds")
            self.alerts = alerts
            self.state.update({"updated": stamp, "error": "", "messages": len(caps)})
            self.write_geojson()
            print(f"[mcp-meteo] {len(alerts)} avisos activos ({len(caps)} mensajes CAP)", flush=True)
            return len(alerts)
        except Exception as exc:  # se conserva el fichero anterior
            self.state["error"] = exc.translate("es") if isinstance(exc, UserError) else f"{type(exc).__name__}: {exc}"
            print(f"[mcp-meteo] error al descargar: {self.state['error']}", flush=True)
            raise UserError("No se han podido descargar los avisos: {error}", error=self.state["error"]) from exc
        finally:
            self._save_state()
            self.busy = False

    def _fetch_channel(self, channel: str) -> list[bytes]:
        url = feed_url(channel)
        links = feed_links(download(url), url)
        archives = [u for u in links if u.lower().endswith((".tar.gz", ".tgz", ".tar"))]
        if archives:
            return cap_files_from_tar(download(archives[0], timeout=60))
        singles = [u for u in links if u.lower().endswith(".xml")][:MAX_SINGLE_FILES]
        return [download(u) for u in singles]

    def schedule(self, stop: threading.Event) -> None:
        """Hilo de fondo: descarga al arrancar y luego cada `interval_min` minutos."""
        while not stop.is_set():
            last = parse_time(self.state.get("last_attempt", ""))
            due = not last or datetime.now(timezone.utc) - last >= timedelta(minutes=self.config["interval_min"])
            if due and not self.busy:
                try:
                    self.fetch()
                except UserError:
                    pass
            stop.wait(20)

    # -- consultas

    def query(self, *, hours: int | None = None, area: str = "", min_level: str = "",
              lat: float | None = None, lon: float | None = None, now: datetime | None = None,
              fuzzy: bool = False) -> list[dict]:
        """Avisos vigentes o que empiezan dentro de `hours`.

        `area` busca en la zona, la isla, la provincia y la comunidad. Con `fuzzy`,
        basta con que coincida una palabra significativa (por ejemplo, «Tenerife»).
        """
        now = now or datetime.now(timezone.utc)
        limit = now + timedelta(hours=hours or self.config["hours"])
        rank = LEVELS.get(LEVEL_ALIASES.get((min_level or "").strip().lower(), ""), 1)
        needle = fold(area).strip()
        words = [w for w in re.findall(r"[a-z0-9]+", needle) if len(w) >= 4 and w not in STOPWORDS]
        if fuzzy and not words:
            return []
        out = []
        for a in self.alerts:
            expires, onset = parse_time(a["expires"]), parse_time(a["onset"])
            if not expires or expires <= now or (onset and onset > limit):
                continue
            if LEVELS[a["level"]] < rank:
                continue
            if needle:
                hay = place_text(a)
                if (fuzzy and not any(re.search(rf"\b{w}\b", hay) for w in words)) or (not fuzzy and needle not in hay):
                    continue
            if lat is not None and lon is not None:
                hit, near = match_point(a, lat, lon)
                if not hit:
                    continue
                if near is not None:
                    a = dict(a, near_km=near)
            out.append(a)
        return out

    def is_active_now(self, alert: dict, now: datetime | None = None) -> bool:
        onset = parse_time(alert["onset"])
        return not onset or onset <= (now or datetime.now(timezone.utc))


def place_text(alert: dict) -> str:
    """Todo lo que nombra el lugar de un aviso: zona, titular, isla, provincia y comunidad."""
    names = [alert["zone"]] + [x.get("area", "") + " " + x.get("headline", "") for x in alert["text"].values()]
    zone = alert["zone"]
    names.append(CHANNEL_NAMES.get(f"AC{zone[:2]}", ""))
    if zone[:2] == "65":
        area = fold(" ".join(names))
        names += [prov for prov, islands in CANARY_PROVINCES.items() if any(i in area for i in islands)]
    elif zone[:2] != "64":
        names.append(PROVINCES.get(zone[2:4], ""))
    return fold(" ".join(names))


def fold(text: str) -> str:
    """Minúsculas y sin acentos, para comparar nombres de zonas."""
    import unicodedata
    norm = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in norm if not unicodedata.combining(c)).lower()
