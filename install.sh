#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# install.sh --home <carpeta> [--no-service | --service] [-y] [--uninstall]
cd "$(dirname "$0")" || exit 1
PY="${KASAII_PYTHON:-}"
if [ -z "$PY" ]; then
  PY=$(command -v python3 || command -v python)
fi
if [ -z "$PY" ]; then
  echo "Python 3.9+ not found / No se encuentra Python 3.9 o posterior" >&2
  exit 1
fi
exec "$PY" -X utf8 install.py "$@"
