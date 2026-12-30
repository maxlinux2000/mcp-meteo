# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Prueba de arranque, MCP, seguridad, segunda copia y parada (sin red: la descarga falla y no importa)."""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def request(url, data=None, headers=None, method=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = resp.read()
            return resp.status, json.loads(body) if body else None
    except urllib.error.HTTPError as exc:
        return exc.code, None


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        (Path(cls.tmp) / "data").mkdir()
        (Path(cls.tmp) / "data" / "config.json").write_text(json.dumps({"areas": ["ES"]}), encoding="utf-8")
        env = dict(os.environ, MCP_METEO_HOME=cls.tmp, KASAII_LANG="es", PYTHONUNBUFFERED="1",
                   HTTPS_PROXY="http://127.0.0.1:9", HTTP_PROXY="http://127.0.0.1:9", NO_PROXY="127.0.0.1,localhost")
        cls.env = env
        cls.proc = subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "src" / "server.py")], env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        mcp_json = Path(cls.tmp) / "mcp.json"
        start = time.monotonic()
        while not mcp_json.exists() and cls.proc.poll() is None and time.monotonic() - start < 25:
            time.sleep(0.1)
        if not mcp_json.exists():  # muestra por qué no arrancó
            if cls.proc.poll() is None:
                cls.proc.kill()
            out = cls.proc.communicate()[0].decode("utf-8", "replace")
            raise AssertionError(f"el servidor no escribió mcp.json en 25 s (código {cls.proc.returncode}):\n{out}")
        cls.startup_s = time.monotonic() - start
        cls.info = json.loads(mcp_json.read_text(encoding="utf-8"))
        cls.base = cls.info["url"].rsplit("/mcp", 1)[0]
        env_file = (Path(cls.tmp) / "mcp-meteo.env").read_text(encoding="utf-8")
        cls.token = env_file.split("MCP_METEO_TOKEN=")[1].strip()
        cls.auth = {"Authorization": f"Bearer {cls.token}"}

    @classmethod
    def tearDownClass(cls):
        if cls.proc.poll() is None:
            cls.proc.kill()
        cls.proc.wait()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def rpc(self, method, params=None, headers=None, mid=1):
        return request(self.base + "/mcp", {"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}},
                       {**self.auth, **(headers or {})})

    def test_0_fast_startup(self):
        self.assertLess(self.startup_s, 5, "KASAII solo espera 25 s; el arranque debe ser casi inmediato")

    def test_1_mcp_json(self):
        self.assertEqual(self.info["name"], "meteo")
        self.assertEqual(self.info["auth"], {"type": "bearer", "token_env": "MCP_METEO_TOKEN"})
        self.assertEqual(self.info["display_name"]["it"], "Meteo")
        self.assertTrue(self.info["web_url"].endswith("/"))
        self.assertNotIn("geojson_url", self.info)
        self.assertTrue(self.info["enabled"])
        code, health = request(self.base + "/health")
        self.assertEqual((code, health["server"]), (200, "mcp-meteo"))
        self.assertNotIn("setup_url", self.info)
        self.assertEqual([x["id"] for x in self.info["layers"]], ["meteo-alerts", "meteo-markers"])
        layer = self.info["layers"][0]
        self.assertEqual((layer["id"], layer["kind"], layer["refresh_s"]), ("meteo-alerts", "alerts", 60))
        self.assertEqual(layer["url"], self.base + "/avisos.geojson")
        self.assertEqual(layer["title"]["fr"], "Alertes météo")

    def test_2_mcp_protocol(self):
        code, _ = request(self.base + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"})
        self.assertEqual(code, 401)
        code, reply = self.rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                              "clientInfo": {"name": "test", "version": "0"}})
        self.assertEqual(reply["result"]["protocolVersion"], "2025-03-26")
        code, _ = request(self.base + "/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"}, self.auth)
        self.assertEqual(code, 202)
        _, reply = self.rpc("tools/list")
        self.assertEqual([t["name"] for t in reply["result"]["tools"]],
                         ["meteo_alerts", "meteo_alerts_at_point", "meteo_update"])
        _, reply = self.rpc("tools/call", {"name": "meteo_alerts", "arguments": {}}, {"X-Kasaii-Lang": "fr"})
        text = reply["result"]["content"][0]["text"]
        self.assertIn("je ne peux pas confirmer", text)  # sin datos nunca dice «no hay avisos»
        _, reply = self.rpc("tools/call", {"name": "meteo_alerts_at_point", "arguments": {"lat": 38.72, "lon": -9.14}})
        self.assertIn("no puedo confirmar", reply["result"]["content"][0]["text"])  # Lisboa
        _, reply = self.rpc("tools/call", {"name": "meteo_alerts_at_point", "arguments": {"lat": "x"}})
        self.assertTrue(reply["result"]["isError"])
        _, reply = self.rpc("nada")
        self.assertEqual(reply["error"]["code"], -32601)

    def test_3_security(self):
        code, _ = self.rpc("ping", headers={"Origin": "https://malo.example"})
        self.assertEqual(code, 403)
        code, _ = request(self.base + "/api/fetch", {}, method="POST")
        self.assertEqual(code, 403)  # sin X-METEO-UI
        code, _ = request(self.base + "/api/state", headers={"Host": "malo.example"})
        self.assertEqual(code, 403)
        code, state = request(self.base + "/api/state?lang=it")
        self.assertEqual(code, 200)
        self.assertTrue(state["configured"])
        self.assertEqual(state["chosen"], ["Tutta la Spagna"])
        self.assertEqual(len(state["countries"]), 37)
        code, ok = request(self.base + "/api/settings", {"settings": {"hours": 24}}, {"X-METEO-UI": "1"})
        self.assertEqual(code, 200)
        code, geo = request(self.base + "/avisos.geojson")
        self.assertEqual(code, 200)

    def test_4_second_copy_and_stop(self):
        second = subprocess.run([sys.executable, str(ROOT / "src" / "server.py")], env=self.env,
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(second.returncode, 1)
        self.assertIn("ya hay una copia", second.stderr)
        if os.name == "nt":
            self.proc.terminate()
        else:
            self.proc.send_signal(signal.SIGTERM)
        self.assertEqual(self.proc.wait(timeout=10), 0 if os.name != "nt" else self.proc.returncode)


if __name__ == "__main__":
    unittest.main()


class SetupTest(unittest.TestCase):
    """Primera instalación: sin zonas elegidas, mcp.json anuncia setup_url hasta que se elige alguna."""

    def test_setup_flow(self):
        tmp = tempfile.mkdtemp()
        env = dict(os.environ, MCP_METEO_HOME=tmp, KASAII_LANG="es", PYTHONUNBUFFERED="1",
                   HTTPS_PROXY="http://127.0.0.1:9", HTTP_PROXY="http://127.0.0.1:9", NO_PROXY="127.0.0.1,localhost")
        proc = subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "src" / "server.py")], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            mcp_json = Path(tmp) / "mcp.json"
            start = time.monotonic()
            while not mcp_json.exists() and time.monotonic() - start < 25:
                time.sleep(0.1)
            info = json.loads(mcp_json.read_text(encoding="utf-8"))
            base = info["url"].rsplit("/mcp", 1)[0]
            self.assertEqual(info["setup_url"], base + "/setup")
            with urllib.request.urlopen(base + "/setup", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn(b"renderZones", resp.read())
            token = (Path(tmp) / "mcp-meteo.env").read_text(encoding="utf-8").split("MCP_METEO_TOKEN=")[1].strip()
            _, reply = request(base + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                               "params": {"name": "meteo_alerts", "arguments": {}}},
                               {"Authorization": f"Bearer {token}"})
            self.assertIn("Falta la configuración inicial", reply["result"]["content"][0]["text"])
            code, _ = request(base + "/api/areas", {"areas": ["ES-28"]}, {"X-METEO-UI": "1"})
            self.assertEqual(code, 200)
            info = json.loads(mcp_json.read_text(encoding="utf-8"))
            self.assertNotIn("setup_url", info)
            code, _ = request(base + "/api/areas", {"areas": []}, {"X-METEO-UI": "1"})
            self.assertIn("setup_url", json.loads(mcp_json.read_text(encoding="utf-8")))
        finally:
            proc.kill()
            proc.wait()
            shutil.rmtree(tmp, ignore_errors=True)
