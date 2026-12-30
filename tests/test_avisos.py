# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Pruebas sin red: mensajes CAP con la misma forma que los de AEMET."""
from __future__ import annotations

import io
import json
import sys
import tarfile
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import avisos  # noqa: E402

NOW = datetime.now(timezone.utc).replace(microsecond=0)
# Polígono aproximado del litoral sur de Alicante (lat,lon como en CAP).
ALICANTE = "37.85,-0.76 38.26,-0.97 38.32,-0.50 37.95,-0.55 37.85,-0.76"


def iso(delta_h: float) -> str:
    return (NOW + timedelta(hours=delta_h)).astimezone(timezone(timedelta(hours=1))).isoformat()


def cap(ident="A1", level="naranja", severity="Severe", code="PR;Lluvias", zone="770303",
        area="Litoral sur de Alicante", polygon=ALICANTE, onset=-1, expires=6, effective=-2,
        msg_type="Alert", references="", minor=False) -> bytes:
    def info(lang, headline, name):
        lvl = "" if minor else f"""<parameter><valueName>AEMET-Meteoalerta nivel</valueName><value>{level}</value></parameter>"""
        return f"""<info>
    <language>{lang}</language><category>Met</category><event>{headline}</event>
    <responseType>Monitor</responseType><urgency>Future</urgency>
    <severity>{'Minor' if minor else severity}</severity><certainty>Likely</certainty>
    <eventCode><valueName>AEMET-Meteoalerta fenomeno</valueName><value>{code}</value></eventCode>
    <effective>{iso(effective)}</effective><onset>{iso(onset)}</onset><expires>{iso(expires)}</expires>
    <senderName>AEMET. Agencia Estatal de Meteorología</senderName>
    <headline>{headline}. {area}</headline>
    <description>{name}: 40 mm.</description><instruction>Esté preparado.</instruction>
    <web>https://www.aemet.es/{lang[:2]}/eltiempo/prediccion/avisos</web><contact>AEMET</contact>
    {lvl}
    <parameter><valueName>AEMET-Meteoalerta parametro</valueName><value>P1;{name};40 mm</value></parameter>
    <parameter><valueName>AEMET-Meteoalerta probabilidad</valueName><value>40%-70%</value></parameter>
    <area><areaDesc>{area}</areaDesc><polygon>{polygon}</polygon>
      <geocode><valueName>AEMET-Meteoalerta zona</valueName><value>{zone}</value></geocode></area>
  </info>"""
    refs = f"<references>{references}</references>" if references else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
  <identifier>{ident}</identifier><sender>http://www.aemet.es</sender><sent>{iso(effective)}</sent>
  <status>Actual</status><msgType>{msg_type}</msgType><scope>Public</scope>{refs}
  {info("es-ES", "Aviso de lluvias de nivel naranja", "Precipitación acumulada en una hora")}
  {info("en-GB", "Severe rain warning", "One-hour accumulated precipitation")}
</alert>""".encode("utf-8")


def tar_of(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))
    return buf.getvalue()


RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>AEMET - Avisos</title>
<item><title>Estado completo de avisos para Espana.</title>
<link>https://www.aemet.es/documentos_d/eltiempo/prediccion/avisos/cap/Z_CAP_C_LEMM_1_AFAE.tar.gz</link></item>
<item><title>Aviso. Nivel naranja.</title>
<link>https://www.aemet.es/documentos_d/eltiempo/prediccion/avisos/cap/Z_CAP_C_LEMM_1_AFAZ770303.xml</link></item>
</channel></rss>"""


class CapTests(unittest.TestCase):
    def test_parse_orange(self):
        a = avisos.parse_cap(cap())
        self.assertEqual(a["level"], "naranja")
        self.assertEqual(a["phenomenon"], "PR")
        self.assertEqual(a["zone"], "770303")
        self.assertEqual(set(a["text"]), {"es", "en"})
        self.assertEqual(a["text"]["en"]["parameter"], "One-hour accumulated precipitation: 40 mm")
        # CAP da lat,lon y GeoJSON lon,lat.
        self.assertEqual(a["polygons"][0][0], [-0.76, 37.85])

    def test_level_from_severity_and_minor(self):
        a = avisos.parse_cap(cap(level="", severity="Extreme"))
        self.assertEqual(a["level"], "rojo")
        self.assertIsNone(avisos.parse_cap(cap(minor=True)))
        self.assertIsNone(avisos.parse_cap(b"<no-es-cap/>"))
        self.assertIsNone(avisos.parse_cap(b"basura"))

    def test_update_replaces_and_withdraws(self):
        old = avisos.parse_cap(cap("OLD"))
        new = avisos.parse_cap(cap("NEW", msg_type="Update", references="http://www.aemet.es,OLD,2026-12-20T09:00:00+01:00"))
        withdraw = avisos.parse_cap(cap("BAJA", level="amarillo", severity="Moderate", msg_type="Update",
                                        onset=-0.0003, effective=0, expires=0))
        expired = avisos.parse_cap(cap("EXP", onset=-5, expires=-1))
        ids = [a["id"] for a in avisos.current_alerts([old, new, withdraw, expired, new], NOW)]
        self.assertEqual(ids, ["NEW"])

    def test_point_in_polygon(self):
        a = avisos.parse_cap(cap())
        self.assertTrue(avisos.alert_contains(a, 38.05, -0.75))   # dentro
        self.assertFalse(avisos.alert_contains(a, 40.42, -3.70))  # Madrid

    def test_feed_and_tar(self):
        links = avisos.feed_links(RSS, avisos.feed_url("AE"))
        self.assertTrue(links[0].endswith(".tar.gz"))
        files = avisos.cap_files_from_tar(tar_of({"a.xml": cap("A"), "b.xml": cap("B"), "leeme.txt": b"x"}))
        self.assertEqual(len(files), 2)

    def test_describe_languages(self):
        a = avisos.parse_cap(cap())
        self.assertIn("NARANJA · Lluvias · Litoral sur de Alicante", avisos.describe(a, "es"))
        self.assertIn("ORANGE · Rain", avisos.describe(a, "en"))
        self.assertIn("ARANCIONE · Piogge", avisos.describe(a, "it"))

    def test_status_is_precomputed(self):
        madrid = timezone(timedelta(hours=1))
        now = datetime(2026, 12, 24, 17, 51, tzinfo=madrid)
        def status(onset, expires, lang="es"):
            a = {"onset": onset, "expires": expires}
            return avisos.status_text(a, lang, now)
        self.assertEqual(status("2026-12-24T12:00:00+01:00", "2026-12-24T23:59:00+01:00"),
                         "En vigor hasta hoy a las 23:59")
        self.assertEqual(status("2026-12-25T06:00:00+01:00", "2026-12-25T14:59:00+01:00"),
                         "Próximo: empieza mañana a las 06:00 (dentro de 12 h) y termina mañana a las 14:59")
        self.assertEqual(status("2026-12-24T18:20:00+01:00", "2026-12-26T11:59:00+01:00"),
                         "Próximo: empieza hoy a las 18:20 (dentro de 29 min) y termina el 26/12 a las 11:59")
        self.assertEqual(status("2026-12-27T06:00:00+01:00", "2026-12-27T20:00:00+01:00", "en"),
                         "Upcoming: starts on 27/12 at 06:00 (in 3 days) and ends on 27/12 at 20:00")
        # Canarias: hora local del aviso (una hora menos que en Madrid)
        self.assertEqual(status("2026-12-25T00:30:00+00:00", "2026-12-25T10:00:00+00:00"),
                         "Próximo: empieza mañana a las 00:30 (dentro de 8 h) y termina mañana a las 10:00")


class BindTests(unittest.TestCase):
    def test_bind_does_not_resolve_names(self):
        import socket
        import server
        orig = socket.getfqdn
        socket.getfqdn = lambda *a: (_ for _ in ()).throw(AssertionError("getfqdn no debe llamarse"))
        try:
            srv = server.Server(("127.0.0.1", 0), server.Handler)
            self.assertEqual(srv.server_name, "127.0.0.1")
            srv.server_close()
        finally:
            socket.getfqdn = orig


class CoverageTests(unittest.TestCase):
    INSIDE = {
        "Roses": (42.262, 3.175), "Figueres": (42.267, 2.961), "Cadaqués": (42.289, 3.278), "Espot": (42.577, 1.088), "Vielha": (42.702, 0.796), "Baqueira": (42.699, 0.934),
        "Madrid": (40.42, -3.70), "Barcelona": (41.39, 2.17), "Sevilla": (37.39, -5.99), "Bilbao": (43.26, -2.93),
        "Santiago": (42.88, -8.54), "Vigo": (42.24, -8.72), "A Coruña": (43.36, -8.41), "Oviedo": (43.36, -5.85),
        "León": (42.60, -5.57), "Santander": (43.46, -3.80), "Donostia": (43.32, -1.98), "Pamplona": (42.81, -1.64),
        "Zaragoza": (41.65, -0.88), "Huesca": (42.14, -0.41), "Girona": (41.98, 2.82), "Lleida": (41.61, 0.62),
        "Valencia": (39.47, -0.38), "Alicante": (38.35, -0.48), "Murcia": (37.98, -1.13), "Almería": (36.84, -2.46),
        "Granada": (37.18, -3.60), "Málaga": (36.72, -4.42), "Cádiz": (36.53, -6.29), "Huelva": (37.26, -6.94),
        "Badajoz": (38.88, -6.97), "Cáceres": (39.47, -6.37), "Salamanca": (40.97, -5.66), "Palma": (39.57, 2.65),
        "Las Palmas": (28.12, -15.43), "Santa Cruz": (28.46, -16.25), "Ceuta": (35.89, -5.32), "Melilla": (35.29, -2.94),
    }
    OUTSIDE = {
        "Lisboa": (38.72, -9.14), "Barrancos": (38.13, -6.977), "Le Perthus": (42.463, 2.863), "Banyuls": (42.483, 3.129),
        "Bourg-Madame": (42.434, 1.944), "Campo Maior": (39.013, -7.07),
        "Porto": (41.15, -8.61), "Bragança": (41.81, -6.76), "Elvas": (38.88, -7.16),
        "Faro": (37.02, -7.93), "Toulouse": (43.60, 1.44), "Perpignan": (42.70, 2.90), "Andorra": (42.51, 1.52),
        "Bayonne": (43.49, -1.47), "Hendaye": (43.36, -1.77), "Gibraltar": (36.14, -5.35), "Tánger": (35.77, -5.80),
        "Fnideq": (35.85, -5.36), "Beni Ensar": (35.26, -2.93), "Farhana": (35.285, -2.96),
    }

    def test_spain_inside_neighbours_outside(self):
        for name, (lat, lon) in self.INSIDE.items():
            self.assertTrue(avisos.in_coverage(avisos.COVERAGE_AE, lat, lon), name)
        for name, (lat, lon) in self.OUTSIDE.items():
            self.assertFalse(avisos.in_coverage(avisos.COVERAGE_AE, lat, lon), name)

    def test_coverage_of_areas(self):
        self.assertEqual(avisos.coverage_for(["ES"]), avisos.COVERAGE_AE)
        self.assertIsNone(avisos.coverage_for([]))
        girona = avisos.coverage_for(["ES-17"])
        self.assertTrue(avisos.in_coverage(girona, 42.262, 3.175))      # Roses
        self.assertFalse(avisos.in_coverage(girona, 41.39, 2.17))       # Barcelona
        self.assertFalse(avisos.in_coverage(girona, 42.432, 1.928))     # Puigcerdà, a 1 km de Francia
        self.assertTrue(avisos.in_coverage(avisos.coverage_for(["PT"]), 38.72, -9.14))  # Lisboa
        self.assertFalse(avisos.in_coverage(None, 40.42, -3.70))


# Polígonos reales de AEMET (mensajes CAP de 2026): las zonas costeras son solo de mar.
COSTA_AMPURDAN = ("41.82,3.08 41.83,3.09 41.85,3.15 41.89,3.2 41.97,3.23 42.0,3.2 42.05,3.2 42.06,3.21 42.12,3.17 "
                  "42.13,3.13 42.17,3.11 42.22,3.12 42.26,3.16 42.23,3.22 42.25,3.28 42.28,3.28 42.32,3.31 42.34,3.27 "
                  "42.34,3.24 42.36,3.16 42.41,3.16 42.44,3.18 42.43,3.25 42.44,3.71 42.41,3.75 42.35,3.77 42.29,3.77 "
                  "42.22,3.75 42.16,3.72 42.09,3.67 41.94,3.68 41.88,3.67 41.82,3.64 41.72,3.58 41.66,3.52 41.61,3.46 41.82,3.08")


class CoastalTests(unittest.TestCase):
    def setUp(self):
        self.alert = avisos.parse_cap(cap("CA", level="amarillo", code="CO;Costeros", zone="691703C",
                                          area="Costa - Ampurdán", polygon=COSTA_AMPURDAN))

    def test_beach_is_near_not_inside(self):
        for name, (lat, lon) in {"Roses": (42.262, 3.175), "Cadaqués": (42.289, 3.278), "L'Escala": (42.125, 3.135)}.items():
            self.assertFalse(avisos.alert_contains(self.alert, lat, lon), name)
            hit, near = avisos.match_point(self.alert, lat, lon)
            self.assertTrue(hit, name)
            self.assertLess(near, 2, name)
        self.assertEqual(avisos.match_point(self.alert, 42.267, 2.961), (False, None))  # Figueres, 14 km

    def test_only_coastal_zones_use_proximity(self):
        land = dict(self.alert, coastal=False)
        self.assertEqual(avisos.match_point(land, 42.262, 3.175), (False, None))

    def test_near_is_said_in_the_answer(self):
        a = dict(self.alert, near_km=0.9)
        self.assertIn("no está dentro de esta zona costera, sino a 0,9 km", avisos.describe(a, "es"))

    def test_empty_coastal_parameter_uses_description(self):
        xml = cap("CB", level="amarillo", code="CO;Costeros", zone="691703C").replace(
            b"P1;Precipitaci\xc3\xb3n acumulada en una hora;40 mm", b"CO;Costeros;").replace(
            b"<description>Precipitaci\xc3\xb3n acumulada en una hora: 40 mm.</description>",
            b"<description>Viento del norte de 50 a 60 km/h (fuerza 7) con olas de 2 a 3 m.</description>")
        a = avisos.parse_cap(xml)
        self.assertEqual(a["text"]["es"]["parameter"], "Viento del norte de 50 a 60 km/h (fuerza 7) con olas de 2 a 3 m")


def atom(*entries: str) -> bytes:
    return ("<?xml version='1.0' encoding='UTF-8'?>"
            "<feed xmlns='http://www.w3.org/2005/Atom' xmlns:cap='urn:oasis:names:tc:emergency:cap:1.2'>"
            "<title>MeteoAlarm</title>" + "".join(entries) + "</feed>").encode("utf-8")


def ma_entry(title, area, onset=-1, expires=12, geocode="", polygon="", severity="Moderate", event="x") -> str:
    geo = f"<cap:geocode><valueName>NUTS3</valueName><value>{geocode}</value></cap:geocode>" if geocode else ""
    poly = f"<cap:polygon>{polygon}</cap:polygon>" if polygon else ""
    return (f"<entry><title>{title}</title><link href='https://feeds.meteoalarm.org/api/v1/warnings/x'/>"
            f"<cap:areaDesc>{area}</cap:areaDesc><cap:event>{event}</cap:event><cap:severity>{severity}</cap:severity>"
            f"<cap:status>Actual</cap:status><cap:message_type>Alert</cap:message_type>"
            f"<cap:sent>{iso(-2)}</cap:sent><cap:effective>{iso(onset)}</cap:effective>"
            f"<cap:onset>{iso(onset)}</cap:onset><cap:expires>{iso(expires)}</cap:expires>{geo}{poly}</entry>")


FRANCE = atom(
    ma_entry("Yellow Snow-ice Warning issued for France - Haute-Savoie", "Haute-Savoie", geocode="FR718"),
    ma_entry("Orange Coastalevent Warning issued for France - Pyrénées-Atlantiques", "Pyrénées-Atlantiques",
             polygon="43.35,-1.75 43.6,-1.5 43.6,-1.3 43.35,-1.4 43.35,-1.75"),
    ma_entry("Green Warning issued for France - Paris", "Paris"),
    ma_entry("Yellow Wind Warning issued for France - Somewhere-Unknown", "Somewhere-Unknown"),
)


class MeteoAlarmTests(unittest.TestCase):
    def test_parse_feed(self):
        import meteoalarm
        alerts = {a["area"]: a for a in meteoalarm.parse_feed(FRANCE, "FR")}
        self.assertEqual(set(alerts), {"Haute-Savoie", "Pyrénées-Atlantiques", "Somewhere-Unknown"})  # verde fuera
        hs = alerts["Haute-Savoie"]
        self.assertEqual((hs["level"], hs["phenomenon"], hs["zone"], hs["country"]), ("amarillo", "NE", "FR718", "FR"))
        self.assertFalse(hs["polygons"])
        lat, lon = hs["marker"]                                   # centro de la región de Natural Earth
        self.assertTrue(45.7 < lat < 46.5 and 6.0 < lon < 7.1)
        pa = alerts["Pyrénées-Atlantiques"]
        self.assertEqual((pa["level"], pa["phenomenon"], pa["coastal"]), ("naranja", "CO", True))
        self.assertTrue(pa["polygons"] and pa["marker"] is None)
        self.assertIsNone(alerts["Somewhere-Unknown"]["marker"])  # sin región con ese nombre: solo en la lista

    def test_level_from_title_not_severity(self):
        import meteoalarm
        feed = atom(ma_entry("Yellow Wind Warning issued for Germany - Kreis Augsburg", "Kreis Augsburg", severity="Minor"))
        self.assertEqual(meteoalarm.parse_feed(feed, "DE")[0]["level"], "amarillo")

    def test_split_entries_are_merged(self):
        import meteoalarm
        a = "60.0,4.5 60.3,4.5 60.3,5.0 60.0,5.0"
        b = "60.4,4.5 60.7,4.5 60.7,5.0 60.4,5.0"
        feed = atom(ma_entry("Yellow Wind Warning issued for Norway - Karmoey - Maaloey", "Karmoey - Maaloey", polygon=a),
                    ma_entry("Yellow Wind Warning issued for Norway - Karmoey - Maaloey", "Karmoey - Maaloey", polygon=b))
        alerts = meteoalarm.parse_feed(feed, "NO")
        self.assertEqual(len(alerts), 1)
        self.assertEqual(len(alerts[0]["polygons"]), 2)


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.orig = avisos.download
        self.tar = tar_of({"1.xml": cap("A1"), "2.xml": cap("B1", level="amarillo", code="VI;Vientos",
                                                              zone="711501", area="Costa de A Coruña",
                                                              polygon="43.1,-8.9 43.4,-8.9 43.4,-8.2 43.1,-8.2", onset=20, expires=30),
                           "3.xml": cap("C1", minor=True),
                           "4.xml": cap("T1", level="amarillo", code="CO;Costeros", zone="653803C",
                                        area="Costa - Este, sur y oeste de Tenerife",
                                        polygon="28.0,-16.9 28.5,-16.9 28.5,-16.1 28.0,-16.1", onset=13, expires=24)})
        avisos.download = self.fake_download

    def fake_download(self, url, timeout=30):
        if "meteoalarm" in url:
            return FRANCE
        return RSS if url.endswith(".xml") and "rss" in url else self.tar

    def make(self, area_list=("ES",)):
        av = avisos.Avisos(self.home)
        av.save_settings({"areas": list(area_list)})
        return av

    def tearDown(self):
        avisos.download = self.orig
        self.tmp.cleanup()

    def test_fresh_install_needs_setup(self):
        import server
        av = avisos.Avisos(self.home)
        self.assertFalse(av.configured())
        self.assertIsNone(av.coverage())
        with self.assertRaises(avisos.UserError):
            av.fetch()
        server.AV = av
        for tool in ("meteo_alerts", "meteo_alerts_at_point", "meteo_update"):
            text = server.call_tool(tool, {"lat": 40.4, "lon": -3.7}, "de")
            self.assertIn("Ersteinrichtung", text)
            self.assertNotIn("keine Warnungen", text.lower())

    def test_migration_from_0_3(self):
        (self.home / "data").mkdir()
        (self.home / "data" / "config.json").write_text(json.dumps({"channels": ["AC69"]}), encoding="utf-8")
        self.assertEqual(avisos.Avisos(self.home).config["areas"], ["ES-08", "ES-17", "ES-25", "ES-43"])
        (self.home / "data" / "config.json").unlink()
        (self.home / "data" / "state.json").write_text(json.dumps({"updated": iso(-1)}), encoding="utf-8")
        self.assertEqual(avisos.Avisos(self.home).config["areas"], ["ES"])  # vigilaba toda España por defecto

    def test_fetch_query_and_reload(self):
        av = self.make()
        self.assertTrue(av.is_stale())
        self.assertEqual(av.fetch(), 3)
        self.assertFalse(av.is_stale())
        doc = json.loads((self.home / "data" / "avisos.geojson").read_text(encoding="utf-8"))
        self.assertEqual(doc["features"][0]["geometry"]["type"], "MultiPolygon")
        self.assertEqual(len(av.query(hours=12)), 1)              # el amarillo empieza dentro de 20 h
        self.assertEqual(len(av.query(hours=48)), 3)
        self.assertEqual(len(av.query(hours=48, min_level="orange")), 1)
        self.assertEqual(len(av.query(hours=48, area="coruna")), 1)  # sin acentos ni mayúsculas
        self.assertEqual(len(av.query(lat=38.05, lon=-0.75)), 1)
        # Formato de capa de MCP-Maps
        self.assertEqual(doc["checked"], av.state["updated"])
        self.assertEqual(doc["coverage"], avisos.COVERAGE_AE)
        self.assertEqual(doc["max_age_min"], 60)
        self.assertIn("attribution", doc)
        p = doc["features"][0]["properties"]
        self.assertEqual((p["level"], p["phenomenon_name"], p["source"]), ("naranja", "Lluvias", "AEMET"))
        self.assertEqual(p["areas"], ["Litoral sur de Alicante"])
        self.assertTrue(p["title"] and p["measure"])
        # Solo la provincia de Alicante: se filtran los avisos y la cobertura es la de la provincia
        av.save_settings({"max_age_min": 90, "areas": ["ES-03"]})
        doc = json.loads((self.home / "data" / "avisos.geojson").read_text(encoding="utf-8"))
        self.assertEqual(doc["max_age_min"], 90)
        self.assertEqual([f["properties"]["id"] for f in doc["features"]], ["A1"])
        self.assertTrue(avisos.in_coverage(doc["coverage"], 38.345, -0.481))      # Alicante
        self.assertFalse(avisos.in_coverage(doc["coverage"], 40.42, -3.70))       # Madrid
        av.save_settings({"areas": ["ES"]})
        av.fetch()
        again = avisos.Avisos(self.home)                          # se recarga de alerts.json
        self.assertEqual(len(again.query(hours=48)), 3)

    def test_upgrade_from_0_3_files(self):
        av = self.make()
        av.fetch()
        data = self.home / "data"
        doc = json.loads((data / "avisos.geojson").read_text(encoding="utf-8"))
        for key in ("checked", "coverage", "max_age_min"):
            doc.pop(key)
        (data / "avisos.geojson").write_text(json.dumps(doc), encoding="utf-8")
        (data / "alerts.json").unlink()
        (data / "config.json").unlink()
        state = json.loads((data / "state.json").read_text(encoding="utf-8"))
        state.pop("sources")
        (data / "state.json").write_text(json.dumps(state), encoding="utf-8")
        again = avisos.Avisos(self.home)                          # arranque sin red
        self.assertEqual(again.config["areas"], ["ES"])
        self.assertEqual(len(again.alerts), 3)
        doc = json.loads((data / "avisos.geojson").read_text(encoding="utf-8"))
        self.assertEqual(doc["checked"], av.state["updated"])
        self.assertEqual(doc["coverage"], avisos.COVERAGE_AE)

    def test_area_names(self):
        av = self.make()
        av.fetch()
        ids = lambda **kw: sorted(a["id"] for a in av.query(hours=48, **kw))  # noqa: E731
        self.assertEqual(ids(area="Santa Cruz de Tenerife"), ["T1"])   # provincia deducida de la isla
        self.assertEqual(ids(area="tenerife"), ["T1"])
        self.assertEqual(ids(area="Las Palmas"), [])
        self.assertEqual(ids(area="Alicante"), ["A1"])                 # provincia por código INE
        self.assertEqual(ids(area="Comunitat Valenciana"), ["A1"])     # comunidad
        self.assertEqual(ids(area="Galicia"), ["B1"])
        self.assertEqual(ids(area="Puerto de la Cruz, Tenerife"), [])
        self.assertEqual(ids(area="Puerto de la Cruz, Tenerife", fuzzy=True), ["T1"])
        self.assertEqual(ids(area="Santa Costa", fuzzy=True), [])      # solo palabras vacías

    def test_unknown_place_never_says_none(self):
        import server
        server.AV = self.make()
        server.AV.fetch()
        text = server.call_tool("meteo_alerts", {"area": "Benidorm"}, "es")
        self.assertNotIn("No hay avisos activos", text)
        self.assertIn("Ningún aviso coincide con «Benidorm»", text)
        self.assertIn("Amarillo · Costa - Este, sur y oeste de Tenerife", text)
        text = server.call_tool("meteo_alerts", {"area": "Santa Cruz de Tenerife"}, "es")
        self.assertIn("AMARILLO · Costeros · Costa - Este, sur y oeste de Tenerife", text)
        text = server.call_tool("meteo_alerts", {"area": "Puerto de la Cruz (Tenerife)"}, "es")
        self.assertIn("Coincidencia aproximada", text)
        self.assertTrue(text.startswith("Ahora: "))
        state = server.panel_state("it")                          # lo que dibuja el panel
        self.assertEqual(len(state["alerts"]), 3)
        self.assertTrue(all(a["status"].startswith(("In vigore", "Prossima")) for a in state["alerts"]))
        self.assertEqual(len(state["spain"]["communities"]), 19)
        self.assertTrue(state["spain"]["all"])

    def test_europe_layers_and_coverage(self):
        import server
        av = server.AV = self.make(["ES", "FR"])
        self.assertEqual(av.fetch(), 6)                           # 3 de AEMET y 3 de Francia
        data = self.home / "data"
        doc = json.loads((data / "avisos.geojson").read_text(encoding="utf-8"))
        ids = {f["properties"]["area"]: f["properties"] for f in doc["features"]}
        self.assertIn("Pyrénées-Atlantiques", ids)                # con polígono: en la capa de siempre
        self.assertNotIn("Haute-Savoie", ids)                     # sin polígono: no
        self.assertEqual(ids["Pyrénées-Atlantiques"]["country"], "FR")
        self.assertEqual(doc["source"], "AEMET, MeteoAlarm")
        markers = json.loads((data / "marcadores.geojson").read_text(encoding="utf-8"))
        self.assertEqual([f["properties"]["area"] for f in markers["features"]], ["Haute-Savoie"])
        self.assertEqual(markers["features"][0]["geometry"]["type"], "Point")
        # Francia tiene avisos sin polígono: no se declara cubierta; España sí
        self.assertTrue(avisos.in_coverage(doc["coverage"], 40.42, -3.70))
        self.assertFalse(avisos.in_coverage(doc["coverage"], 48.857, 2.352))
        text = server.call_tool("meteo_alerts_at_point", {"lat": 45.9, "lon": 6.4}, "es")  # Haute-Savoie
        self.assertIn("Hay avisos sin zona dibujada en Francia", text)
        self.assertIn("Zona sin dibujar", text)
        text = server.call_tool("meteo_alerts", {"area": "Francia"}, "en")
        self.assertIn("Haute-Savoie (France)", text)
        self.assertIn("MeteoAlarm (EUMETNET)", text)

    def test_failed_source_loses_only_its_coverage(self):
        import server
        av = server.AV = self.make(["ES", "PT"])

        def partial(url, timeout=30):
            if "meteoalarm" in url:
                raise OSError("sin red")
            return self.fake_download(url, timeout)
        avisos.download = partial
        av.fetch()
        self.assertEqual(av.failed_sources(), ["PT"])
        boxes = av.coverage()
        self.assertTrue(avisos.in_coverage(boxes, 40.42, -3.70))       # Madrid
        self.assertFalse(avisos.in_coverage(boxes, 38.72, -9.14))      # Lisboa
        self.assertIn("Sin datos recientes de: Portugal", server.freshness("es"))

    def test_layer_contract_for_readers(self):
        """Campos estables que leen otros programas (MCP-Maps, RadioChat). No cambiar sin avisar."""
        av = self.make(["ES", "FR"])
        av.fetch()
        doc = json.loads((self.home / "data" / "avisos.geojson").read_text(encoding="utf-8"))
        self.assertEqual(doc["type"], "FeatureCollection")
        for key in ("checked", "max_age_min", "coverage", "features"):
            self.assertIn(key, doc)
        self.assertIsNotNone(avisos.parse_time(doc["checked"]).tzinfo)
        for box in doc["coverage"]:
            w, s_, e, n = box
            self.assertTrue(w < e and s_ < n)
        for f in doc["features"]:
            p = f["properties"]
            for key in ("level", "phenomenon", "phenomenon_name", "area", "zone", "coastal", "onset", "expires",
                        "source", "country"):
                self.assertIn(key, p)
            self.assertIn(p["level"], ("amarillo", "naranja", "rojo"))
            self.assertRegex(p["phenomenon"], r"^[A-Z]{2}$")
            self.assertIsInstance(p["coastal"], bool)
            if p["source"] == "AEMET":
                self.assertEqual(p["coastal"], p["zone"].endswith("C"))
            for key in ("onset", "expires"):
                self.assertIsNotNone(avisos.parse_time(p[key]).tzinfo)
            self.assertEqual(f["geometry"]["type"], "MultiPolygon")   # solo avisos con polígono
            lon, lat = f["geometry"]["coordinates"][0][0][0]
            self.assertTrue(-32 < lon < 45 and 26 < lat < 72)  # [lon, lat], no al revés

    def test_failed_fetch_keeps_data(self):
        av = self.make()
        av.fetch()

        def boom(url, timeout=30):
            raise OSError("sin red")
        avisos.download = boom
        with self.assertRaises(avisos.UserError):
            av.fetch()
        self.assertEqual(len(av.alerts), 3)
        self.assertIn("sin red", av.state["error"])

    def test_settings_limits(self):
        av = self.make()
        av.save_settings({"interval_min": 1, "areas": ["ES-03", "XX", "FR", "ES-99", "IL"]})
        self.assertEqual(av.config["interval_min"], 5)
        self.assertEqual(av.config["areas"], ["ES-03", "FR"])
        av.save_settings({"areas": ["ES", "ES-03"]})
        self.assertEqual(av.config["areas"], ["ES"])


if __name__ == "__main__":
    unittest.main()
