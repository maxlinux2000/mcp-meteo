# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""mcp-meteo: avisos meteorológicos de AEMET para la IA local de KASAII.

Un solo proceso y un solo puerto:
- POST /mcp            protocolo MCP (streamable-http, JSON sin sesiones)
- GET  /               panel web
- GET  /api/state      todo lo que dibuja el panel
- POST /api/*          acciones del panel
- GET  /setup          configuración inicial (el mismo panel, abierto en «Zonas»)
- GET  /avisos.geojson capa de avisos con polígono para otros servidores (MCP-Maps, RadioChat)
- GET  /marcadores.geojson avisos sin polígono, como un punto en el centro de su región
- GET  /health         para detectar una segunda copia
"""
from __future__ import annotations

import json
import os
import secrets
import signal
import socket
import socketserver
import sys
import threading
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

from avisos import (  # noqa: E402
    AEMET_WEB, LEVEL_LABELS, SOURCE_NAMES, VERSION, Avisos, UserError, alert_text, country_name, describe,
    fmt_time, in_coverage, phenomenon_label, status_text, write_atomic,
)
import areas  # noqa: E402
from areas import fold  # noqa: E402
from i18n import LANGS, lang_from_headers, norm, number, t, table  # noqa: E402

HOME = Path(os.environ.get("MCP_METEO_HOME") or Path(__file__).resolve().parent.parent)
NAME = "meteo"
ENV_FILE = HOME / "mcp-meteo.env"
TOKEN_VAR = "MCP_METEO_TOKEN"
MCP_JSON = HOME / "mcp.json"
WEB = Path(__file__).resolve().parent.parent / "web"
I18N = Path(__file__).resolve().parent.parent / "i18n"
PORTS = range(10090, 10110)
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
UI_HEADER = "X-METEO-UI"
CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
       "img-src 'self' data:; connect-src 'self'; "
       "frame-ancestors http://127.0.0.1:* http://localhost:*")

STOP = threading.Event()
PORT = 0
TOKEN = ""
METEOALARM_WEB = "https://meteoalarm.org"
AV: Avisos | None = None


def log(msg: str) -> None:
    print(f"[mcp-meteo] {msg}", flush=True)


# ---------------------------------------------------------------- configuración

def load_env_file() -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                values[key.strip()] = val.strip().strip('"').strip("'")
    except OSError:
        pass
    return values


def load_token() -> str:
    """Token de mcp-meteo.env. Si no existe el fichero, lo crea con un token aleatorio."""
    if TOKEN_VAR in os.environ:
        return os.environ[TOKEN_VAR]
    values = load_env_file()
    if TOKEN_VAR in values:
        return values[TOKEN_VAR]
    token = secrets.token_urlsafe(24)
    write_atomic(ENV_FILE, f"# mcp-meteo\n{TOKEN_VAR}={token}\n")
    try:
        os.chmod(ENV_FILE, 0o600)
    except OSError:
        pass
    return token


def read_mcp_json() -> dict:
    try:
        data = json.loads(MCP_JSON.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def announce(port: int) -> None:
    """Escribe mcp.json con el puerto real. Conserva enabled, icon y las claves desconocidas."""
    data = read_mcp_json()
    data.update({
        "name": NAME,
        "display_name": table("Meteo"),
        "description": table("Avisos meteorológicos oficiales de España y Europa"),
        "url": f"http://127.0.0.1:{port}/mcp",
        "web_url": f"http://127.0.0.1:{port}/",
    })
    data.pop("geojson_url", None)  # clave de la v0.1.0; la capa se anuncia en `layers`
    ours = [
        {"id": "meteo-alerts", "kind": "alerts", "url": f"http://127.0.0.1:{port}/avisos.geojson",
         "title": table("Avisos meteorológicos"), "refresh_s": 60},
        {"id": "meteo-markers", "kind": "geojson", "url": f"http://127.0.0.1:{port}/marcadores.geojson",
         "title": table("Avisos sin zona dibujada"), "refresh_s": 60},
    ]
    ids = {x["id"] for x in ours}
    others = [x for x in data.get("layers", []) if isinstance(x, dict) and x.get("id") not in ids]
    data["layers"] = ours + others
    data.setdefault("icon", "🌦️")
    data.setdefault("enabled", True)
    if TOKEN:
        data["auth"] = {"type": "bearer", "token_env": TOKEN_VAR}
    else:
        data.pop("auth", None)
    if AV is not None and not AV.configured():   # configuración inicial pendiente
        data["setup_url"] = f"http://127.0.0.1:{port}/setup"
    else:
        data.pop("setup_url", None)
    write_atomic(MCP_JSON, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def already_running() -> bool:
    url = urlparse(read_mcp_json().get("url", ""))
    if not url.port:
        return False
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{url.port}/health", timeout=1.5) as resp:
            info = json.loads(resp.read())
        return info.get("server") == "mcp-meteo" and info.get("home") == str(HOME)
    except Exception:
        return False


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # En Windows SO_REUSEADDR deja abrir un puerto ocupado.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        # HTTPServer.server_bind llama a socket.getfqdn("127.0.0.1"), una consulta DNS
        # inversa que en macOS puede tardar muchos segundos y retrasar el arranque.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def open_server() -> Server:
    previous = urlparse(read_mcp_json().get("url", "")).port
    candidates = ([previous] if previous else []) + [p for p in PORTS if p != previous] + [0]
    for port in candidates:
        try:
            return Server(("127.0.0.1", port), Handler)
        except OSError:
            continue
    raise SystemExit("mcp-meteo: no hay ningún puerto libre")


# ---------------------------------------------------------------- textos de respuesta

def local_time(dt: datetime | None) -> str:
    return dt.astimezone().strftime("%d/%m %H:%M") if dt else "?"


def sources_label() -> str:
    used = sorted({"AEMET" if areas.source_of(a) == "ES" else "MeteoAlarm" for a in AV.config["areas"]})
    return ", ".join(SOURCE_NAMES[x] for x in used) or "AEMET"


def area_label(area: str, lang: str) -> str:
    if area == "ES":
        return t("Toda España", lang)
    if area.startswith("ES-"):
        return areas.PROVINCE_NAMES.get(area[3:], area)
    return t(areas.COUNTRIES[area][1], lang) if area in areas.COUNTRIES else area


def not_configured(lang: str) -> str:
    return t("Falta la configuración inicial de Meteo: elige en su panel el país o las provincias que quieres vigilar. Hasta entonces no puedo saber si hay avisos.", lang)


def freshness(lang: str) -> str:
    updated = AV.updated()
    src = sources_label()
    if not updated:
        return t("Todavía no hay datos de {fuente}: no puedo confirmar si hay avisos. Usa meteo_update o revisa la conexión.", lang, fuente=src)
    if AV.is_stale():
        return t("Los datos de {fuente} son de {fecha} y pueden estar anticuados: no puedo confirmar que no haya avisos nuevos.",
                 lang, fuente=src, fecha=local_time(updated))
    text = t("Datos de {fuente} de {fecha}.", lang, fuente=src, fecha=local_time(updated))
    failed = AV.failed_sources()
    if failed:
        names = ", ".join(t("España", lang) if f == "ES" else area_label(f, lang) for f in failed)
        text += " " + t("Sin datos recientes de: {lista}. Allí no puedo confirmar si hay avisos.", lang, lista=names)
    return text


def paginate(blocks: list[str], page: int, lang: str) -> str:
    size = AV.config["page_chars"]
    pages, current = [], ""
    for block in blocks:
        if current and len(current) + len(block) + 2 > size:
            pages.append(current)
            current = ""
        current += ("\n\n" if current else "") + block
    pages.append(current)
    page = max(1, min(page, len(pages)))
    out = pages[page - 1]
    if len(pages) > 1:
        out += "\n\n" + t("Página {n} de {total}.", lang, n=page, total=len(pages))
        if page < len(pages):
            out += " " + t("Pide page={siguiente} para ver más.", lang, siguiente=page + 1)
    return out


def alerts_text(alerts: list[dict], lang: str, page: int, empty: str, note: str = "") -> str:
    now = datetime.now(timezone.utc)
    head = [t("Ahora: {fecha}.", lang, fecha=local_time(now)) + " " + freshness(lang)]
    if note:
        head.append(note)
    if AV.state.get("error"):
        head.append(t("Último error al descargar: {error}", lang, error=AV.state["error"]))
    if not alerts:
        if AV.is_stale():
            head.append(t("No hay avisos en los datos guardados, pero no puedo confirmar que no los haya ahora.", lang))
        else:
            head.append(empty)
        return "\n".join(head + [t("Fuente: {fuente}", lang, fuente=sources_label())])
    head.append(t("Avisos: {n}", lang, n=len(alerts)))
    blocks = [describe(a, lang, now) for a in alerts]
    body = paginate(blocks, page, lang)
    return "\n".join(head) + "\n\n" + body + "\n\n" + t("Fuente: {fuente}", lang, fuente=sources_label())


# ---------------------------------------------------------------- MCP

TOOLS = [
    {
        "name": "meteo_alerts",
        "description": ("Official severe-weather warnings (yellow, orange, red) for the areas chosen in the Meteo "
                        "panel: Spain from AEMET, other European countries from MeteoAlarm. Active now or starting "
                        "within the next hours. Filter by warning zone, island, province, region or country name, "
                        "and minimum level. Warning zones are districts, not municipalities: for a town or city, "
                        "prefer meteo_alerts_at_point with real coordinates. Only state that there are no "
                        "warnings if the answer says so explicitly."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "area": {"type": "string", "description": "Island, province, region, country or warning zone name, e.g. 'Tenerife', 'Alicante', 'Pirineo', 'Haute-Savoie', 'Portugal'. Empty = all."},
                "min_level": {"type": "string", "enum": ["yellow", "orange", "red"], "description": "Minimum level. Default yellow."},
                "hours": {"type": "integer", "minimum": 1, "maximum": 168, "description": "Look-ahead window in hours. Default 48."},
                "page": {"type": "integer", "minimum": 1, "description": "Result page, when the answer says there are more."},
            },
        },
    },
    {
        "name": "meteo_alerts_at_point",
        "description": ("Warnings whose official area contains a point (latitude, longitude in WGS84). Best tool "
                        "for a town, city or address. Take the coordinates from a map or geocoding tool; never "
                        "estimate them from memory. Some European warnings come without an area drawing: they are "
                        "listed apart and must be checked by the user. Same freshness rule as meteo_alerts."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "lat": {"type": "number", "minimum": 26, "maximum": 72},
                "lon": {"type": "number", "minimum": -32, "maximum": 45},
                "hours": {"type": "integer", "minimum": 1, "maximum": 168},
            },
            "required": ["lat", "lon"],
        },
    },
    {
        "name": "meteo_update",
        "description": "Download the latest warnings now. Only needed if the data is reported as outdated.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def as_int(args: dict, key: str, default):
    value = args.get(key, default)
    if value in (None, ""):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        raise UserError("Valor no válido en {campo}", campo=key)


def as_float(args: dict, key: str) -> float:
    try:
        return float(args[key])
    except (KeyError, TypeError, ValueError):
        raise UserError("Falta un número válido en {campo}", campo=key)


def call_tool(name: str, args: dict, lang: str) -> str:
    if name in ("meteo_alerts", "meteo_alerts_at_point", "meteo_update") and not AV.configured():
        return not_configured(lang)
    if name == "meteo_alerts":
        area = str(args.get("area") or "").strip()
        opts = {"hours": as_int(args, "hours", None), "min_level": str(args.get("min_level") or "")}
        alerts, note = AV.query(area=area, **opts), ""
        if area and not alerts:
            alerts = AV.query(area=area, fuzzy=True, **opts)
            if alerts:
                note = t("Coincidencia aproximada con «{area}»: comprueba que las zonas son las que buscas.", lang, area=area)
        if area and not alerts:
            # Nunca «no hay avisos»: puede que el nombre no sea el de ninguna zona de aviso.
            empty = t("Ningún aviso coincide con «{area}». Las zonas de aviso son comarcas, islas, provincias, regiones y países, no municipios: para un municipio usa meteo_alerts_at_point con sus coordenadas.",  # noqa: E501
                      lang, area=area)
            zones = sorted({f"{t(LEVEL_LABELS[a['level']], lang)} · {a.get('area') or a['zone']}"
                            + ("" if a.get("country", "ES") == "ES" else f" ({country_name(a, lang)})")
                            for a in AV.query(**opts)})
            if zones:
                empty += "\n" + t("Zonas con avisos: {lista}", lang, lista="; ".join(zones[:25]))
            return alerts_text([], lang, 1, empty)
        return alerts_text(alerts, lang, as_int(args, "page", 1),
                           t("No hay avisos activos con esos criterios.", lang), note)
    if name == "meteo_alerts_at_point":
        lat, lon = as_float(args, "lat"), as_float(args, "lon")
        hours = as_int(args, "hours", None) or AV.config["hours"]
        alerts = AV.query(hours=hours, lat=lat, lon=lon)
        undrawn = AV.undrawn_near(lat, lon, hours)
        note = ""
        if undrawn:
            countries = ", ".join(sorted({country_name(a, lang) for a in undrawn}))
            note = t("Hay avisos sin zona dibujada en {pais}: revísalos, porque podrían afectar a este punto.", lang, pais=countries)
            alerts = alerts + undrawn
        if not in_coverage(AV.coverage(), lat, lon):
            empty = t("Este punto está fuera de la zona vigilada o cerca de una frontera: no puedo confirmar si hay avisos.", lang)
        else:
            empty = t("Ningún aviso cubre el punto ({lat}; {lon}) en las próximas {h} horas.", lang,
                      lat=number(lat, lang, 4), lon=number(lon, lang, 4), h=hours)
        return alerts_text(alerts, lang, 1, empty, note)
    if name == "meteo_update":
        n = AV.fetch()
        return t("Avisos descargados. Avisos activos: {n}", lang, n=n) + "\n" + freshness(lang)
    raise UserError("Herramienta desconocida: {nombre}", nombre=name)


def handle_mcp(msg: dict, lang: str) -> dict | None:
    if not isinstance(msg, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    mid, method, params = msg.get("id"), msg.get("method", ""), msg.get("params") or {}
    if mid is None:  # notificación: no lleva respuesta
        return None

    def ok(result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    if method == "initialize":
        asked = params.get("protocolVersion")
        return ok({
            "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "mcp-meteo", "version": VERSION},
            "instructions": ("Official severe-weather warnings: AEMET for Spain, MeteoAlarm for other European "
                             "countries. If a tool says the data may be outdated or cannot confirm, never state "
                             "that there are no warnings."),
        })
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        try:
            text = call_tool(params.get("name", ""), params.get("arguments") or {}, lang)
            return ok({"content": [{"type": "text", "text": text}]})
        except UserError as exc:
            return ok({"content": [{"type": "text", "text": exc.translate(lang)}], "isError": True})
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


# ---------------------------------------------------------------- panel

def panel_state(lang: str) -> dict:
    now = datetime.now(timezone.utc)
    alerts = []
    for a in AV.query(hours=168):
        txt = alert_text(a, lang)
        aemet = a.get("source", "AEMET") == "AEMET"
        alerts.append({
            "id": a["id"], "level": a["level"], "level_label": t(LEVEL_LABELS[a["level"]], lang),
            "phenomenon": phenomenon_label(a, lang), "area": a.get("area") or a["zone"],
            "country": "" if a.get("country", "ES") == "ES" else country_name(a, lang),
            "coastal": a["coastal"], "headline": txt.get("headline", ""),
            "description": txt.get("description", ""), "instruction": txt.get("instruction", ""),
            "parameter": txt.get("parameter", ""), "probability": a["probability"],
            "onset": fmt_time(a["onset"]), "expires": fmt_time(a["expires"]),
            "active": AV.is_active_now(a, now), "drawn": bool(a["polygons"]),
            "status": status_text(a, lang, now),
            "source": SOURCE_NAMES.get(a.get("source", "AEMET"), ""),
            "web": txt.get("web") or (AEMET_WEB if aemet else METEOALARM_WEB),
        })
    chosen = set(AV.config["areas"])
    spain = {
        "all": "ES" in chosen,
        "communities": [{"name": name, "provinces": [
            {"id": f"ES-{p}", "name": areas.PROVINCE_NAMES[p], "enabled": f"ES-{p}" in chosen} for p in provs]}
            for _, name, provs in areas.COMMUNITIES],
    }
    countries = sorted(({"id": iso, "name": t(name, lang), "enabled": iso in chosen}
                        for iso, (_, name) in areas.COUNTRIES.items()), key=lambda c: fold(c["name"]))
    return {
        "version": VERSION,
        "busy": AV.busy,
        "configured": AV.configured(),
        "chosen": [area_label(a, lang) for a in AV.config["areas"]],
        "updated": local_time(AV.updated()) if AV.updated() else "",
        "stale": AV.is_stale(),
        "freshness": freshness(lang) if AV.configured() else "",
        "error": t("Último error al descargar: {error}", lang, error=AV.state["error"]) if AV.state.get("error") else "",
        "alerts": alerts,
        "spain": spain,
        "countries": countries,
        "settings": {k: AV.config[k] for k in ("interval_min", "max_age_min", "hours", "page_chars")},
        "geojson_path": str(AV.geojson_path),
        "markers_path": str(AV.markers_path),
    }


def panel_action(path: str, body: dict) -> None:
    if path == "/api/fetch":
        AV.fetch()
    elif path == "/api/areas":
        AV.save_settings({"areas": body.get("areas")})
        if PORT:
            announce(PORT)  # pone o quita setup_url
        if AV.configured():
            threading.Thread(target=_safe_fetch, daemon=True).start()
    elif path == "/api/settings":
        AV.save_settings(body.get("settings") or {})
    else:
        raise UserError("Acción desconocida")


def _safe_fetch() -> None:
    try:
        AV.fetch()
    except UserError:
        pass


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = f"mcp-meteo/{VERSION}"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # registro corto en stdout
        if os.environ.get("MCP_METEO_DEBUG"):
            log(f"{self.command} {self.path} " + (fmt % args))

    # -- comprobaciones

    def host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0] if not (self.headers.get("Host") or "").startswith("[") \
            else (self.headers.get("Host") or "").split("]")[0] + "]"
        return host in LOCAL_HOSTS

    def origin(self) -> str:
        return self.headers.get("Origin") or ""

    def origin_local(self) -> bool:
        origin = self.origin()
        return not origin or urlparse(origin).hostname in LOCAL_HOSTS

    def origin_same(self) -> bool:
        origin = self.origin()
        return not origin or origin == f"http://{self.headers.get('Host')}"

    # -- respuestas

    def send(self, code: int, body: bytes = b"", ctype: str = "application/json; charset=utf-8", extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, val in (extra or {}).items():
            self.send_header(key, val)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, code: int, data, extra: dict | None = None):
        self.send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), extra=extra)

    def cors(self) -> dict:
        origin = self.origin()
        if origin and urlparse(origin).hostname in LOCAL_HOSTS:
            return {"Access-Control-Allow-Origin": origin, "Vary": "Origin",
                    "Access-Control-Expose-Headers": "Mcp-Session-Id"}
        return {}

    def read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 1024 * 1024:
            raise ValueError("too large")
        return self.rfile.read(length) if length else b""

    # -- métodos

    def do_OPTIONS(self):
        if not self.host_ok() or self.path.split("?")[0] not in ("/mcp", "/avisos.geojson", "/marcadores.geojson") \
                or not self.origin_local():
            return self.send(403)
        extra = self.cors()
        extra.update({
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": ("Authorization, Content-Type, Accept, Accept-Language, X-Kasaii-Lang, "
                                             "Mcp-Session-Id, Mcp-Protocol-Version"),
            "Access-Control-Max-Age": "600",
        })
        self.send(204, extra=extra)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/health":
            return self.send_json(200, {"server": "mcp-meteo", "version": VERSION, "home": str(HOME)})
        if not self.host_ok():
            return self.send(403)
        if url.path in ("/", "/index.html", "/setup"):
            body = (WEB / "index.html").read_bytes()
            return self.send(200, body, "text/html; charset=utf-8",
                             {"Content-Security-Policy": CSP, "Referrer-Policy": "no-referrer"})
        if url.path.startswith("/i18n/") and url.path.endswith(".json"):
            code = url.path[6:-5]
            if code in LANGS and code != "es":
                return self.send(200, (I18N / f"{code}.json").read_bytes())
            return self.send(404)
        if url.path == "/api/state":
            lang = norm(parse_qs(url.query).get("lang", [""])[0] or lang_from_headers(self.headers))
            return self.send_json(200, panel_state(lang))
        if url.path in ("/avisos.geojson", "/marcadores.geojson"):
            try:
                body = (AV.geojson_path if url.path == "/avisos.geojson" else AV.markers_path).read_bytes()
            except OSError:
                body = b'{"type":"FeatureCollection","features":[]}'
            extra = self.cors()
            return self.send(200, body, "application/geo+json; charset=utf-8", extra)
        if url.path == "/mcp":
            return self.send(405, extra={"Allow": "POST"})
        if url.path == "/favicon.ico":
            return self.send(204)
        return self.send(404)

    def do_POST(self):
        url = urlparse(self.path)
        if not self.host_ok():
            return self.send(403)
        if url.path == "/mcp":
            return self.post_mcp()
        if url.path.startswith("/api/"):
            return self.post_api(url.path)
        return self.send(404)

    def post_mcp(self):
        extra = self.cors()
        if not self.origin_local():
            return self.send(403, extra=extra)
        if TOKEN and not secrets.compare_digest(self.headers.get("Authorization") or "", f"Bearer {TOKEN}"):
            return self.send_json(401, {"error": "unauthorized"}, extra)
        lang = lang_from_headers(self.headers)
        try:
            payload = json.loads(self.read_body() or b"null")
        except ValueError:
            return self.send_json(400, {"jsonrpc": "2.0", "id": None,
                                        "error": {"code": -32700, "message": "Parse error"}}, extra)
        if isinstance(payload, list):
            replies = [r for r in (handle_mcp(m, lang) for m in payload) if r is not None]
            return self.send_json(200, replies, extra) if replies else self.send(202, extra=extra)
        reply = handle_mcp(payload, lang)
        return self.send_json(200, reply, extra) if reply is not None else self.send(202, extra=extra)

    def post_api(self, path: str):
        if self.headers.get(UI_HEADER) != "1" or not self.origin_same():
            return self.send(403)
        lang = lang_from_headers(self.headers)
        try:
            body = json.loads(self.read_body() or b"{}")
            panel_action(path, body if isinstance(body, dict) else {})
            return self.send_json(200, {"ok": True})
        except UserError as exc:
            return self.send_json(400, {"error": exc.translate(lang)})
        except ValueError:
            return self.send_json(400, {"error": t("Petición no válida", lang)})


# ---------------------------------------------------------------- arranque y parada

def _stop(*_):
    STOP.set()


def main() -> int:
    global TOKEN, AV, PORT
    if already_running():
        print("mcp-meteo: ya hay una copia en marcha desde esta carpeta. Párala antes de arrancar otra.",
              file=sys.stderr, flush=True)
        return 1
    for key, val in load_env_file().items():
        os.environ.setdefault(key, val)
    TOKEN = load_token()
    AV = Avisos(HOME)
    server = open_server()
    port = PORT = server.server_address[1]
    announce(port)  # primero el puerto, después mcp.json
    log(f"MCP en http://127.0.0.1:{port}/mcp · panel en http://127.0.0.1:{port}/")

    for sig in ("SIGTERM", "SIGINT", "SIGBREAK", "SIGHUP"):
        if hasattr(signal, sig):
            try:
                signal.signal(getattr(signal, sig), _stop)
            except (ValueError, OSError):
                pass

    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=AV.schedule, args=(STOP,), daemon=True).start()
    while not STOP.wait(0.5):
        pass
    log("parando")
    try:
        server.socket.close()
    except OSError:
        pass
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
