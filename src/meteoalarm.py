# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Avisos de los países europeos a través de MeteoAlarm (EUMETNET).

Se lee el canal Atom «legacy» de cada país, sin clave:
https://feeds.meteoalarm.org/feeds/meteoalarm-legacy-atom-<país>

Cada entrada lleva elementos CAP (cap:areaDesc, cap:onset, cap:expires, cap:polygon…).
El título, que MeteoAlarm escribe siempre en inglés, da el nivel y el tipo:
«Orange Wind Warning issued for Germany - Kreis und Stadt Rosenheim».
El nivel sale del título y no de cap:severity, porque cada país la usa a su manera
(Alemania publica avisos amarillos con severity «Minor»).

Algunos países mandan polígonos (Noruega, los costeros de Francia…); la mayoría solo un
código de zona (EMMA_ID o NUTS3). Sin polígono, el aviso no se dibuja como zona: se coloca
un marcador en el centro de la región de Natural Earth con el mismo nombre, si existe.
"""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET

import areas
from avisos import parse_polygon, parse_time

TITLE = re.compile(r"^\s*(yellow|orange|red)\s+(.+?)\s+warning\b", re.I)
LEVEL = {"yellow": "amarillo", "orange": "naranja", "red": "rojo"}
# Tipos de aviso de MeteoAlarm → los mismos códigos de fenómeno que usa AEMET.
TYPE_CODES = {
    "wind": "VI", "snow-ice": "NE", "snow/ice": "NE", "thunderstorm": "TO", "thunderstorms": "TO",
    "fog": "NI", "high-temperature": "AT", "extreme high temperature": "AT", "low-temperature": "BT",
    "extreme low temperature": "BT", "coastalevent": "CO", "coastal event": "CO", "forest-fire": "IF",
    "forestfire": "IF", "avalanches": "AL", "avalanche": "AL", "rain": "PR", "flooding": "IN",
    "rain-flood": "IN", "flood": "IN",
}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child_text(el, name: str) -> str:
    for child in el:
        if _local(child.tag) == name and child.text:
            return child.text.strip()
    return ""


def parse_feed(xml_bytes: bytes, iso: str) -> list[dict]:
    """Entradas del canal de un país → avisos con el mismo formato que los de AEMET."""
    root = ET.fromstring(xml_bytes)
    groups: dict[tuple, dict] = {}
    for entry in root:
        if _local(entry.tag) != "entry":
            continue
        title = _child_text(entry, "title")
        m = TITLE.match(title)
        if not m:
            continue  # verde u otro tipo de entrada
        if _child_text(entry, "status") not in ("", "Actual"):
            continue
        if _child_text(entry, "message_type").lower() == "cancel" or _child_text(entry, "msgType").lower() == "cancel":
            continue
        level = LEVEL[m.group(1).lower()]
        kind = m.group(2).strip()
        code = TYPE_CODES.get(kind.lower(), "")
        area = _child_text(entry, "areaDesc")
        onset = _child_text(entry, "onset") or _child_text(entry, "effective")
        expires = _child_text(entry, "expires")
        if not parse_time(expires):
            continue
        zone = ""
        polygons = []
        for child in entry:
            name = _local(child.tag)
            if name == "geocode" and not zone:
                zone = _child_text(child, "value")
            elif name == "polygon" and child.text:
                ring = parse_polygon(child.text)
                if ring:
                    polygons.append(ring)
        link = ""
        for child in entry:
            if _local(child.tag) == "link" and child.get("href"):
                link = child.get("href")
                break
        key = (iso, area, level, kind.lower(), onset, expires)
        if key in groups:  # un mismo aviso puede venir partido en varias entradas (Noruega)
            groups[key]["polygons"] += polygons
            continue
        text = {
            "headline": title, "event": _child_text(entry, "event") or kind, "description": "",
            "instruction": "", "parameter": "", "area": area, "web": link,
        }
        groups[key] = {
            "id": "MA-" + hashlib.sha1("|".join(key).encode("utf-8")).hexdigest()[:16],
            "sent": _child_text(entry, "sent") or _child_text(entry, "updated"),
            "msg_type": "Alert", "references": [], "effective": _child_text(entry, "effective"),
            "onset": onset, "expires": expires, "level": level, "phenomenon": code,
            "phenomenon_en": kind, "zone": zone, "coastal": code == "CO", "probability": "",
            "text": {"en": text}, "polygons": polygons, "area": area,
            "source": "MeteoAlarm", "country": iso, "province": "", "marker": None,
        }
    out = list(groups.values())
    for alert in out:
        if not alert["polygons"]:
            point = areas.region_point(iso, alert["area"])
            alert["marker"] = list(point) if point else None
    return out
