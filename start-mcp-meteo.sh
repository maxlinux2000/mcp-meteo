#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# start-mcp-meteo.sh: arranca el servidor en primer plano (lo usa KASAII)
cd "$(dirname "$0")" || exit 1
exec ./.venv/bin/python -X utf8 src/server.py "$@"
