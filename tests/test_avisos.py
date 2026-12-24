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
        self.assertIn("ARANCIONE · Piogge", avisos.describe(a, "it", active=True))


class CoverageTests(unittest.TestCase):
    INSIDE = {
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
        "Lisboa": (38.72, -9.14), "Porto": (41.15, -8.61), "Bragança": (41.81, -6.76), "Elvas": (38.88, -7.16),
        "Faro": (37.02, -7.93), "Toulouse": (43.60, 1.44), "Perpignan": (42.70, 2.90), "Andorra": (42.51, 1.52),
        "Bayonne": (43.49, -1.47), "Hendaye": (43.36, -1.77), "Gibraltar": (36.14, -5.35), "Tánger": (35.77, -5.80),
    }

    def test_spain_inside_neighbours_outside(self):
        for name, (lat, lon) in self.INSIDE.items():
            self.assertTrue(avisos.in_coverage(avisos.COVERAGE_AE, lat, lon), name)
        for name, (lat, lon) in self.OUTSIDE.items():
            self.assertFalse(avisos.in_coverage(avisos.COVERAGE_AE, lat, lon), name)

    def test_only_whole_spain_declares_coverage(self):
        self.assertEqual(avisos.coverage_for(["AE"]), avisos.COVERAGE_AE)
        self.assertIsNone(avisos.coverage_for(["AC77"]))
        self.assertFalse(avisos.in_coverage(None, 40.42, -3.70))


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.orig = avisos.download
        tar = tar_of({"1.xml": cap("A1"), "2.xml": cap("B1", level="amarillo", code="VI;Vientos",
                                                         zone="711501", area="Costa de A Coruña",
                                                         polygon="43.1,-8.9 43.4,-8.9 43.4,-8.2 43.1,-8.2", onset=20, expires=30),
                      "3.xml": cap("C1", minor=True)})
        avisos.download = lambda url, timeout=30: RSS if url.endswith(".xml") and "rss" in url else tar

    def tearDown(self):
        avisos.download = self.orig
        self.tmp.cleanup()

    def test_fetch_query_and_reload(self):
        av = avisos.Avisos(self.home)
        self.assertTrue(av.is_stale())
        self.assertEqual(av.fetch(), 2)
        self.assertFalse(av.is_stale())
        doc = json.loads((self.home / "data" / "avisos.geojson").read_text(encoding="utf-8"))
        self.assertEqual(doc["features"][0]["geometry"]["type"], "MultiPolygon")
        self.assertEqual(len(av.query(hours=12)), 1)              # el amarillo empieza dentro de 20 h
        self.assertEqual(len(av.query(hours=48)), 2)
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
        av.save_settings({"max_age_min": 90, "channels": ["AC77"]})
        doc = json.loads((self.home / "data" / "avisos.geojson").read_text(encoding="utf-8"))
        self.assertEqual(doc["max_age_min"], 90)
        self.assertNotIn("coverage", doc)                         # comunidades sueltas: sin cobertura
        av.save_settings({"channels": ["AE"]})
        again = avisos.Avisos(self.home)                          # se recarga del GeoJSON
        self.assertEqual(len(again.query(hours=48)), 2)

    def test_upgrade_rewrites_old_layer(self):
        av = avisos.Avisos(self.home)
        av.fetch()
        path = self.home / "data" / "avisos.geojson"
        doc = json.loads(path.read_text(encoding="utf-8"))
        for key in ("checked", "coverage", "max_age_min"):  # así era el fichero de la v0.1.0
            doc.pop(key)
        path.write_text(json.dumps(doc), encoding="utf-8")
        avisos.Avisos(self.home)                                  # arranque sin red
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(doc["checked"], av.state["updated"])
        self.assertEqual(doc["coverage"], avisos.COVERAGE_AE)

    def test_failed_fetch_keeps_data(self):
        av = avisos.Avisos(self.home)
        av.fetch()

        def boom(url, timeout=30):
            raise OSError("sin red")
        avisos.download = boom
        with self.assertRaises(avisos.UserError):
            av.fetch()
        self.assertEqual(len(av.alerts), 2)
        self.assertIn("sin red", av.state["error"])

    def test_settings_limits(self):
        av = avisos.Avisos(self.home)
        av.save_settings({"interval_min": 1, "channels": ["AC77", "XX"]})
        self.assertEqual(av.config["interval_min"], 5)
        self.assertEqual(av.config["channels"], ["AC77"])
        av.save_settings({"channels": ["AE", "AC77"]})
        self.assertEqual(av.config["channels"], ["AE"])


if __name__ == "__main__":
    unittest.main()
