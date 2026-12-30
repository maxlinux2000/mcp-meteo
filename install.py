# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Instalador común de mcp-meteo (lo llaman install.sh e install.ps1).

- Copia el código y los lanzadores a la carpeta de destino.
- Crea .venv con el Python que lo ejecuta (KASAII_PYTHON) e instala certifi.
- Conserva data/, mcp-meteo.env (token) y mcp.json al reinstalar encima.
- No crea servicios salvo con --service, y quita los que encuentre si no.
- No pregunta nada y no arranca el servidor.
"""
from __future__ import annotations

import argparse
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC / "src"))
from i18n import t  # noqa: E402

UNIT = "mcp-meteo.service"
LAUNCH_AGENT = "org.kasaii.mcp-meteo"
WIN_TASK = "mcp-meteo"
COPY_DIRS = ["src", "web", "i18n", "tools", "assets"]
COPY_FILES = ["start-mcp-meteo.sh", "start-mcp-meteo.bat", "requirements.txt", "kasaii.json", "LICENSE",
              "THIRD_PARTY.md", "README.md", "README.en.md", "README.fr.md", "README.it.md", "README.de.md",
              "install.py", "install.sh", "install.ps1"]


def _utf8_output() -> None:
    """La consola de Windows usa cp1252 y no puede escribir ▶, 🧠 ni →. Se fuerza UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def say(text: str, **values) -> None:
    print(t(text, None, **values), flush=True)


def default_target() -> Path:
    if os.environ.get("KASAII_TARGET"):
        return Path(os.environ["KASAII_TARGET"])
    ia = Path(os.environ.get("IA_DIR") or Path.home() / "IA")
    return ia / "MCP" / "meteo"


def venv_python(target: Path) -> Path:
    return target / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run(cmd: list, **kw) -> subprocess.CompletedProcess:
    return subprocess.run([str(c) for c in cmd], check=False, capture_output=True, text=True, **kw)


def copy_code(target: Path) -> None:
    if target.resolve() == SRC:
        return
    target.mkdir(parents=True, exist_ok=True)
    for name in COPY_DIRS:
        if (SRC / name).is_dir():
            shutil.rmtree(target / name, ignore_errors=True)
            shutil.copytree(SRC / name, target / name,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in COPY_FILES:
        if (SRC / name).is_file():
            shutil.copy2(SRC / name, target / name)
    sh = target / "start-mcp-meteo.sh"
    if sh.exists() and os.name != "nt":
        sh.chmod(0o755)


def make_venv(target: Path) -> None:
    py = venv_python(target)
    if not py.exists():
        say("Creando el entorno de Python")
        res = run([sys.executable, "-m", "venv", target / ".venv"])
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or res.stdout.strip())
    say("Instalando dependencias")
    res = run([py, "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", target / "requirements.txt"])
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip()[-800:])


def write_env(target: Path) -> None:
    env = target / "mcp-meteo.env"
    if env.exists():
        say("Se conservan los datos y el token existentes")
        return
    env.write_text(f"# mcp-meteo\nMCP_METEO_TOKEN={secrets.token_urlsafe(24)}\n", encoding="utf-8")
    try:
        env.chmod(0o600)
    except OSError:
        pass


def remove_services() -> None:
    """Quita los servicios que creó una instalación anterior con --service."""
    if sys.platform.startswith("linux"):
        unit = Path.home() / ".config" / "systemd" / "user" / UNIT
        if unit.exists():
            run(["systemctl", "--user", "disable", "--now", UNIT])
            unit.unlink(missing_ok=True)
            run(["systemctl", "--user", "daemon-reload"])
            say("Servicio antiguo desactivado: {nombre}", nombre=UNIT)
    elif sys.platform == "darwin":
        plist = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT}.plist"
        if plist.exists():
            run(["launchctl", "bootout", f"gui/{os.getuid()}/{LAUNCH_AGENT}"])
            plist.unlink(missing_ok=True)
            say("Servicio antiguo desactivado: {nombre}", nombre=LAUNCH_AGENT)
    elif os.name == "nt":
        if run(["schtasks", "/Query", "/TN", WIN_TASK]).returncode == 0:
            run(["schtasks", "/End", "/TN", WIN_TASK])
            run(["schtasks", "/Delete", "/TN", WIN_TASK, "/F"])
            say("Servicio antiguo desactivado: {nombre}", nombre=WIN_TASK)


def create_service(target: Path) -> None:
    """Solo para usar mcp-meteo sin KASAII. Con KASAII no hace falta ni conviene."""
    if not (sys.platform.startswith("linux") and shutil.which("systemctl")):
        say("El servicio solo está disponible en Linux con systemd. Usa el lanzador {lanzador}.",
            lanzador=target / ("start-mcp-meteo.bat" if os.name == "nt" else "start-mcp-meteo.sh"))
        return
    unit = Path.home() / ".config" / "systemd" / "user" / UNIT
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text(
        "[Unit]\nDescription=mcp-meteo (AEMET)\n\n[Service]\n"
        f"ExecStart=/bin/sh {target / 'start-mcp-meteo.sh'}\nRestart=on-failure\n\n"
        "[Install]\nWantedBy=default.target\n", encoding="utf-8")
    run(["systemctl", "--user", "daemon-reload"])
    run(["systemctl", "--user", "enable", "--now", UNIT])
    say("Servicio creado: {nombre}", nombre=UNIT)


def main() -> int:
    parser = argparse.ArgumentParser(description="mcp-meteo installer")
    parser.add_argument("--home", "--target", dest="target", default="")
    parser.add_argument("-y", "--yes", action="store_true", help="no questions (always the case)")
    parser.add_argument("--no-service", action="store_true", help="default; kept for compatibility")
    parser.add_argument("--service", action="store_true", help="create a systemd user service (without KASAII)")
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()
    _utf8_output()
    target = Path(args.target).expanduser() if args.target else default_target()

    try:
        if sys.version_info < (3, 9):
            raise RuntimeError(t("Se necesita Python 3.9 o posterior"))
        if args.uninstall:
            remove_services()
            shutil.rmtree(target, ignore_errors=True)
            say("mcp-meteo desinstalado")
            return 0
        say("Instalando mcp-meteo en {carpeta}", carpeta=target)
        copy_code(target)
        make_venv(target)
        write_env(target)
        (target / "data").mkdir(exist_ok=True)
        if args.service:
            create_service(target)
        else:
            remove_services()
        say("Listo. Abre KASAII o pulsa ▶ en 🧠 → Servidores MCP.")
        return 0
    except Exception as exc:  # el último mensaje lo ve el usuario
        say("Error: {error}", error=exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
