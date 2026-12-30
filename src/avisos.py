# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Avisos meteorológicos: AEMET para España y MeteoAlarm para el resto de Europa.

Flujo:
1. Por cada fuente de las zonas elegidas se descarga su canal: el de AEMET (un .tar.gz con
   todos los mensajes CAP de España) o el canal Atom de MeteoAlarm de cada país.
2. Cada aviso queda con su nivel, fenómeno, vigencia y, si los trae, sus polígonos.
3. Se descartan los avisos verdes, los caducados y los sustituidos por un Update. Los de
   AEMET se filtran por las provincias elegidas.
4. Se escriben, de forma atómica:
   - data/avisos.geojson: avisos con polígono (la capa que leen MCP-Maps y RadioChat);
   - data/marcadores.geojson: avisos sin polígono, como un punto en el centro de su región;
   - data/alerts.json: todos los avisos, para recargarlos al arrancar.

Las consultas leen lo que hay en memoria: no hay red en las herramientas, salvo en meteo_update.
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

import areas
from areas import fold
from i18n import LANGS, number, t

VERSION = "0.4.0"
USER_AGENT = f"mcp-meteo/{VERSION} (+https://github.com/maxlinux2000/mcp-meteo)"
FEED_BASE = "https://www.aemet.es/documentos_d/eltiempo/prediccion/avisos/rss/"
AEMET_WEB = "https://www.aemet.es/es/eltiempo/prediccion/avisos"
CAP_NS = "{urn:oasis:names:tc:emergency:cap:1.2}"
MAX_DOWNLOAD = 30 * 1024 * 1024
MAX_SINGLE_FILES = 400
COVERAGE_AE = areas.COVERAGE_ES  # nombre anterior, para herramientas y pruebas

# Palabras que no sirven para la búsqueda aproximada por palabras sueltas.
STOPWORDS = {"santa", "sant", "santo", "norte", "sur", "este", "oeste", "costa", "litoral", "interior", "zona",
             "zonas", "provincia", "comunidad", "region", "isla", "islas", "ciudad", "municipio", "pueblo",
             "del", "las", "los", "de", "la", "el", "y"}

LEVELS = {"amarillo": 1, "naranja": 2, "rojo": 3}
SEVERITY_LEVEL = {"moderate": "amarillo", "severe": "naranja", "extreme": "rojo"}
LEVEL_ALIASES = {
    "amarillo": "amarillo", "yellow": "amarillo", "jaune": "amarillo", "giallo": "amarillo", "gelb": "amarillo",
    "naranja": "naranja", "orange": "naranja", "arancione": "naranja",
    "rojo": "rojo", "red": "rojo", "rouge": "rojo", "rosso": "rojo", "rot": "rojo",
}
LEVEL_COLORS = {"amarillo": "#f2c037", "naranja": "#f08a24", "rojo": "#d7263d"}

# Nombres de nivel y de fenómeno para mostrar (se traducen con t()).
LEVEL_LABELS = {"amarillo": "Amarillo", "naranja": "Naranja", "rojo": "Rojo"}
PHENOMENA = {
    "PR": "Lluvias", "NE": "Nevadas", "VI": "Vientos", "TO": "Tormentas",
    "AT": "Temperaturas máximas", "BT": "Temperaturas mínimas", "CO": "Costeros",
    "VS": "Polvo en suspensión", "AL": "Aludes", "GA": "Galernas",
    "RI": "Rissagas", "NI": "Nieblas", "DH": "Deshielos",
    "IF": "Incendios forestales", "IN": "Inundaciones",
}
SOURCE_NAMES = {"AEMET": "AEMET", "MeteoAlarm": "MeteoAlarm (EUMETNET)"}
ATTRIBUTION = {"AEMET": "© AEMET. Agencia Estatal de Meteorología",
               "MeteoAlarm": "MeteoAlarm (EUMETNET), CC BY 4.0"}

DEFAULT_CONFIG = {
    "areas": [],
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
        raise UserError("La respuesta del servicio de avisos es demasiado grande")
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

    area_name = _txt(area, "areaDesc") if area is not None else ""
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
        "area": area_name,
        "source": "AEMET",
        "country": "ES",
        "province": areas.province_of_aemet_zone(zone, area_name),
        "marker": None,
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
    return sort_alerts(out)


def sort_alerts(alerts: list[dict]) -> list[dict]:
    return sorted(alerts, key=lambda a: (-LEVELS[a["level"]], a["onset"], a.get("country", ""), a.get("area", "")))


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


def in_coverage(boxes: list[list[float]] | None, lat: float, lon: float) -> bool:
    return bool(boxes) and any(w <= lon <= e and s <= lat <= n for w, s, e, n in boxes)


def coverage_for(area_list: list[str]) -> list[list[float]] | None:
    """Cobertura de unas zonas (sin tener en cuenta qué fuentes han respondido)."""
    boxes = [b for a in area_list for b in areas.coverage_boxes(a)]
    return boxes or None


def _sources(alerts: list[dict]) -> list[str]:
    return sorted({a.get("source", "AEMET") for a in alerts}) or ["AEMET"]


def to_geojson(alerts: list[dict], checked: str | None, max_age_min: int = 60,
               coverage: list[list[float]] | None = None, sources: list[str] | None = None) -> dict:
    """Capa «alerts» de MCP-Maps con los avisos que tienen polígono. Los campos de más sirven para recargarla."""
    features = []
    drawn = [a for a in alerts if a["polygons"]]
    for a in drawn:
        txt = alert_text(a, "es")
        props = {k: a[k] for k in ("id", "zone", "level", "phenomenon", "onset", "expires", "sent", "probability", "coastal")}
        props.update({
            "level_rank": LEVELS[a["level"]],
            "title": txt.get("headline", ""),
            "phenomenon_name": PHENOMENA.get(a["phenomenon"], a.get("phenomenon_en") or a["phenomenon"]),
            "areas": [a["area"]] if a.get("area") else [],
            "measure": txt.get("parameter", ""),
            "description": txt.get("instruction", ""),
            "source": a.get("source", "AEMET"),
            "country": a.get("country", "ES"),
            # Campos propios de mcp-meteo
            "area": a.get("area", ""),
            "headline": txt.get("headline", ""),
            "parameter": txt.get("parameter", ""),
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
    used = sources or _sources(alerts)
    sent = [a["sent"] for a in drawn if parse_time(a["sent"])]
    doc = {
        "type": "FeatureCollection",
        "source": ", ".join(used),
        "attribution": "; ".join(ATTRIBUTION[s] for s in used if s in ATTRIBUTION),
        "updated": max(sent, key=parse_time) if sent else checked,
        "max_age_min": max_age_min,
        "features": features,
    }
    if checked:
        doc["checked"] = checked
    if coverage:
        doc["coverage"] = coverage
    return doc


def markers_geojson(alerts: list[dict], lang: str = "es") -> dict:
    """Avisos sin polígono, como un punto en el centro de su región (capa «geojson» de MCP-Maps)."""
    features = []
    for a in alerts:
        if a["polygons"] or not a.get("marker"):
            continue
        lat, lon = a["marker"]
        label = f"{t(LEVEL_LABELS[a['level']], lang)} · {phenomenon_label(a, lang)}"
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {
                "title": t("Zona sin dibujar: {zona}", lang, zona=a["area"]) + f" ({country_name(a, lang)})",
                "description": label + " · " + t("De {inicio} a {fin}", lang, inicio=fmt_time(a["onset"]),
                                                  fin=fmt_time(a["expires"])) + " · " + t("Revisa el aviso.", lang),
                "color": LEVEL_COLORS[a["level"]],
                "source": SOURCE_NAMES.get(a.get("source", ""), a.get("source", "")),
                "level": a["level"], "phenomenon": a["phenomenon"], "area": a["area"],
                "country": a.get("country", ""), "onset": a["onset"], "expires": a["expires"],
            },
        })
    return {"type": "FeatureCollection", "attribution": ATTRIBUTION["MeteoAlarm"], "features": features}


def from_geojson(doc: dict) -> list[dict]:
    """Avisos guardados por la versión 0.3 (solo AEMET), para no perderlos al actualizar."""
    alerts = []
    for f in doc.get("features", []):
        p = f.get("properties", {})
        try:
            zone, area = p.get("zone", ""), p.get("area", "")
            alerts.append({
                "id": p["id"], "sent": p.get("sent", ""), "msg_type": p.get("msg_type", ""),
                "references": p.get("references", []), "effective": p.get("effective", ""),
                "onset": p.get("onset", ""), "expires": p.get("expires", ""), "level": p["level"],
                "phenomenon": p.get("phenomenon", ""), "zone": zone,
                "coastal": p.get("coastal", False), "probability": p.get("probability", ""),
                "text": p.get("text", {}),
                "polygons": [poly[0] for poly in f.get("geometry", {}).get("coordinates", []) if poly],
                "area": area, "source": p.get("source", "AEMET"), "country": p.get("country", "ES"),
                "province": areas.province_of_aemet_zone(zone, area), "marker": None,
            })
        except (KeyError, TypeError, IndexError):
            continue
    return [a for a in alerts if a["level"] in LEVELS]


# ---------------------------------------------------------------- textos

def text_lang(lang: str) -> str:
    """AEMET publica en español e inglés: es para es, en para el resto."""
    return "es" if lang == "es" else "en"


def alert_text(alert: dict, lang: str) -> dict:
    texts = alert.get("text") or {}
    return texts.get(text_lang(lang)) or texts.get("es") or texts.get("en") or {}


def country_name(alert: dict, lang: str) -> str:
    iso = alert.get("country", "ES")
    return t("España", lang) if iso == "ES" else t(areas.COUNTRIES.get(iso, ("", iso))[1], lang)


def fmt_time(value: str) -> str:
    when = parse_time(value)
    return when.strftime("%d/%m %H:%M") if when else "?"


def phenomenon_label(alert: dict, lang: str) -> str:
    code = alert["phenomenon"]
    if code in PHENOMENA:
        return t(PHENOMENA[code], lang)
    return alert.get("phenomenon_en") or code or t("Aviso", lang)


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
    """Un aviso en tres o cuatro líneas cortas, para el modelo."""
    txt = alert_text(alert, lang)
    area = alert.get("area") or alert["zone"]
    if alert.get("country", "ES") != "ES":
        area += f" ({country_name(alert, lang)})"
    lines = [
        f"{t(LEVEL_LABELS[alert['level']], lang).upper()} · {phenomenon_label(alert, lang)} · {area}"
        + (f" ({t('costa', lang)})" if alert["coastal"] else ""),
        status_text(alert, lang, now),
    ]
    if not alert["polygons"]:
        lines.append(t("Zona sin dibujar: el servicio no da su contorno.", lang))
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
        self.markers_path = self.data / "marcadores.geojson"
        self.alerts_path = self.data / "alerts.json"
        self.lock = threading.Lock()
        self.busy = False
        self.state = read_json(self.data / "state.json", {})
        if not isinstance(self.state, dict):
            self.state = {}
        self.config = self._load_config()
        saved = read_json(self.alerts_path, None)
        if isinstance(saved, list):
            self.alerts = [a for a in saved if isinstance(a, dict) and a.get("level") in LEVELS]
        else:  # actualización desde la 0.3: los avisos estaban solo en avisos.geojson
            doc = read_json(self.geojson_path, {})
            self.alerts = from_geojson(doc) if isinstance(doc, dict) else []
            if self.state.get("updated"):
                self.state.setdefault("sources", {}).setdefault("ES", {"checked": self.state["updated"], "error": ""})
        # Al arrancar se reescriben las capas con el formato actual. `checked` sigue siendo la hora
        # de la última descarga correcta.
        if self.state.get("updated"):
            self.write_geojson()

    # -- configuración

    def _load_config(self) -> dict:
        cfg = dict(DEFAULT_CONFIG)
        saved = read_json(self.data / "config.json", {})
        if not isinstance(saved, dict):
            saved = {}
        cfg.update({k: v for k, v in saved.items() if k in DEFAULT_CONFIG})
        migrated = False
        if "areas" not in saved:
            if "channels" in saved:                    # configuración de la 0.3
                cfg["areas"] = areas.migrate_channels(saved["channels"])
                migrated = True
            elif self.state.get("updated"):            # instalación anterior sin configurar: vigilaba toda España
                cfg["areas"] = ["ES"]
                migrated = True
        cfg = self._clean(cfg)
        if migrated:
            write_atomic(self.data / "config.json", json.dumps(cfg, ensure_ascii=False, indent=2))
        return cfg

    @staticmethod
    def _clean(cfg: dict) -> dict:
        cfg["areas"] = areas.clean(cfg.get("areas"))
        for key, (low, high) in LIMITS.items():
            try:
                cfg[key] = max(low, min(high, int(cfg[key])))
            except (TypeError, ValueError):
                cfg[key] = DEFAULT_CONFIG[key]
        return cfg

    def configured(self) -> bool:
        return bool(self.config["areas"])

    def save_settings(self, values: dict) -> None:
        cfg = dict(self.config)
        for key in LIMITS:
            if key in values:
                try:
                    int(values[key])
                except (TypeError, ValueError):
                    raise UserError("Valor no válido en {campo}", campo=key)
                cfg[key] = values[key]
        if "areas" in values:
            if not isinstance(values["areas"], list):
                raise UserError("Lista de zonas no válida")
            cfg["areas"] = values["areas"]
        old_sources = {areas.source_of(a) for a in self.config["areas"]}
        self.config = self._clean(cfg)
        new_sources = {areas.source_of(a) for a in self.config["areas"]}
        # Lo de fuentes que ya no se vigilan desaparece al momento.
        if old_sources - new_sources:
            self.alerts = [a for a in self.alerts if self._source_key(a) in new_sources]
            for src in old_sources - new_sources:
                self.state.get("sources", {}).pop(src, None)
        if "areas" in values:
            self.alerts = self._filter_provinces(self.alerts)
        write_atomic(self.data / "config.json", json.dumps(self.config, ensure_ascii=False, indent=2))
        if self.state.get("updated"):  # max_age_min y coverage al día sin esperar a la descarga
            self.write_geojson()
        self._save_state()

    @staticmethod
    def _source_key(alert: dict) -> str:
        return "ES" if alert.get("source", "AEMET") == "AEMET" else alert.get("country", "")

    def _filter_provinces(self, alerts: list[dict]) -> list[dict]:
        provs = areas.provinces_of(self.config["areas"])
        if provs is None:
            return alerts
        return [a for a in alerts if a.get("source", "AEMET") != "AEMET" or a.get("province") in provs]

    # -- cobertura y capas

    def coverage(self) -> list[list[float]] | None:
        """Zonas donde se puede afirmar «sin avisos»: solo las de fuentes que respondieron en la última
        descarga, y en los países con algún aviso sin polígono, ninguna (ese aviso podría cubrir el punto)."""
        if not self.configured():
            return None
        sources = self.state.get("sources", {})
        last = self.state.get("updated")
        undrawn = {a.get("country") for a in self.alerts if not a["polygons"]}
        boxes = []
        for area in self.config["areas"]:
            src = areas.source_of(area)
            if not last or sources.get(src, {}).get("checked") != last:
                continue
            if src != "ES" and src in undrawn:
                continue
            boxes += areas.coverage_boxes(area)
        return boxes or None

    def write_geojson(self) -> None:
        used = sorted({"AEMET" if areas.source_of(a) == "ES" else "MeteoAlarm" for a in self.config["areas"]})
        doc = to_geojson(self.alerts, self.state.get("updated"), self.config["max_age_min"], self.coverage(),
                         used or None)
        write_atomic(self.geojson_path, json.dumps(doc, ensure_ascii=False))
        write_atomic(self.markers_path, json.dumps(markers_geojson(self.alerts), ensure_ascii=False))
        write_atomic(self.alerts_path, json.dumps(self.alerts, ensure_ascii=False))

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

    def failed_sources(self) -> list[str]:
        """Fuentes elegidas que fallaron en la última descarga."""
        sources = self.state.get("sources", {})
        last = self.state.get("updated")
        wanted = {areas.source_of(a) for a in self.config["areas"]}
        return sorted(s for s in wanted if sources.get(s, {}).get("checked") != last)

    # -- descarga

    def fetch(self) -> int:
        """Descarga los avisos de las zonas elegidas. Devuelve cuántos hay activos."""
        if not self.configured():
            raise UserError("Falta la configuración inicial de Meteo: elige en su panel el país o las provincias que quieres vigilar. Hasta entonces no puedo saber si hay avisos.")
        with self.lock:
            if self.busy:
                raise UserError("Ya hay una descarga en marcha")
            self.busy = True
        now = datetime.now(timezone.utc)
        stamp = now.isoformat(timespec="seconds")
        self.state["last_attempt"] = stamp
        sources = self.state.setdefault("sources", {})
        wanted = sorted({areas.source_of(a) for a in self.config["areas"]})
        errors, ok, messages = [], [], 0
        by_source: dict[str, list[dict]] = {}
        for a in self.alerts:
            by_source.setdefault(self._source_key(a), []).append(a)
        try:
            for src in wanted:
                try:
                    if src == "ES":
                        caps = self._fetch_channel("AE")
                        messages += len(caps)
                        fresh = current_alerts([a for a in (parse_cap(c) for c in caps) if a], now)
                    else:
                        import meteoalarm
                        slug = areas.COUNTRIES[src][0]
                        url = areas.METEOALARM_FEED.format(slug=slug)
                        fresh = [a for a in meteoalarm.parse_feed(download(url, timeout=45), src)
                                 if parse_time(a["expires"]) and parse_time(a["expires"]) > now]
                        messages += len(fresh)
                    by_source[src] = fresh
                    sources[src] = {"checked": stamp, "error": ""}
                    ok.append(src)
                except Exception as exc:  # esa fuente conserva lo anterior y queda sin cobertura
                    msg = exc.translate("es") if isinstance(exc, UserError) else f"{type(exc).__name__}: {exc}"
                    sources.setdefault(src, {})["error"] = msg
                    errors.append(f"{src}: {msg}")
            if not ok:
                self.state["error"] = "; ".join(errors)
                print(f"[mcp-meteo] error al descargar: {self.state['error']}", flush=True)
                raise UserError("No se han podido descargar los avisos: {error}", error=self.state["error"])
            alerts = [a for src in wanted for a in by_source.get(src, [])]
            alerts = [a for a in alerts if parse_time(a["expires"]) and parse_time(a["expires"]) > now]
            self.alerts = sort_alerts(self._filter_provinces(alerts))
            self.state.update({"updated": stamp, "error": "; ".join(errors), "messages": messages})
            self.write_geojson()
            print(f"[mcp-meteo] {len(self.alerts)} avisos activos ({', '.join(ok)})"
                  + (f"; errores: {'; '.join(errors)}" if errors else ""), flush=True)
            return len(self.alerts)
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
        """Hilo de fondo: descarga al arrancar y luego cada `interval_min` minutos (si hay zonas elegidas)."""
        while not stop.is_set():
            last = parse_time(self.state.get("last_attempt", ""))
            due = not last or datetime.now(timezone.utc) - last >= timedelta(minutes=self.config["interval_min"])
            if due and not self.busy and self.configured():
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

        `area` busca en la zona, la isla, la provincia, la comunidad y el país. Con `fuzzy`,
        basta con que coincida una palabra significativa (por ejemplo, «Tenerife»).
        Con coordenadas solo cuentan los avisos con polígono (y la cercanía a zonas costeras).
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

    def undrawn_near(self, lat: float, lon: float, hours: int | None = None) -> list[dict]:
        """Avisos sin polígono de los países cuya caja exterior contiene el punto."""
        out = []
        for a in self.query(hours=hours):
            if a["polygons"] or a.get("country", "ES") == "ES":
                continue
            bbox = areas.country_bbox(a["country"])
            if bbox and bbox[0] <= lon <= bbox[2] and bbox[1] <= lat <= bbox[3]:
                out.append(a)
        return out

    def is_active_now(self, alert: dict, now: datetime | None = None) -> bool:
        onset = parse_time(alert["onset"])
        return not onset or onset <= (now or datetime.now(timezone.utc))


def place_text(alert: dict) -> str:
    """Todo lo que nombra el lugar de un aviso: zona, titular, isla, provincia, comunidad y país."""
    names = [alert["zone"], alert.get("area", "")] + [x.get("area", "") + " " + x.get("headline", "")
                                                       for x in (alert.get("text") or {}).values()]
    iso = alert.get("country", "ES")
    if iso == "ES":
        prov = alert.get("province", "")
        names += [areas.PROVINCE_NAMES.get(prov, ""), areas.PROVINCE_ALIASES.get(prov, ""),
                  areas.COMMUNITY_NAMES.get(areas.COMMUNITY_OF.get(prov, ""), "")]
        names += [t("España", lang) for lang in LANGS]
    elif iso in areas.COUNTRIES:
        names += [t(areas.COUNTRIES[iso][1], lang) for lang in LANGS]
    return fold(" ".join(names))
