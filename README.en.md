🇪🇸 [Español](README.md) · 🇬🇧 [English](README.en.md) · 🇫🇷 [Français](README.fr.md) · 🇮🇹 [Italiano](README.it.md)

# mcp-meteo

MCP server with the official weather warnings of [AEMET](https://www.aemet.es) (Spain) for the KASAII local AI.

## What it does

- Downloads AEMET's yellow, orange and red warnings every 15 minutes and keeps them on your computer.
- The model can ask which warnings apply to an area ("are there warnings in Alicante?") or to some coordinates ("is there any warning where I am?").
- If the data is old or there is no connection, it says so. **It never answers "no warnings" without recent data.**
- Leaves the warnings and their polygons in a local GeoJSON file, so Maps or another server can draw them or cross them with routes.
- No API key or sign-up: it uses AEMET's public RSS channels.

## Screenshots

![Warnings panel (example data)](assets/screenshot-1.png)
![Choosing areas, dark theme](assets/screenshot-2.png)

The screenshots use example data.

## Installing from the KASAII store

Open the KASAII store, search for **Meteo** and press "Install". KASAII starts it by itself and nothing needs configuring.

## Manual installation

You need Python 3.9 or later. The installer copies the server to `~/IA/MCP/meteo/` (or `$IA_DIR/MCP/meteo/`), creates its Python environment, and neither starts anything nor creates services.

**Linux and macOS**

```sh
git clone https://github.com/maxlinux2000/mcp-meteo
cd mcp-meteo
./install.sh --home ~/IA/MCP/meteo --no-service -y
```

**Windows (PowerShell)**

```powershell
git clone https://github.com/maxlinux2000/mcp-meteo
cd mcp-meteo
powershell -ExecutionPolicy Bypass -File install.ps1 -Target "$env:USERPROFILE\IA\MCP\meteo" -NoService
```

Then open KASAII or press ▶ in 🧠 → MCP servers. Without KASAII, run `start-mcp-meteo.sh` (or `start-mcp-meteo.bat`). To use it as a systemd service without KASAII, install with `--service`.

To uninstall: `./install.sh --home ~/IA/MCP/meteo --uninstall`.

## Initial setup

None needed. By default it downloads the warnings for the whole of Spain. In the panel (the Meteo tab in KASAII) you can:

- **Areas:** limit warnings to one or more autonomous communities.
- **Settings:** how often to download, when data counts as outdated, how many hours ahead to look, and the page size of answers.

The access token is in `mcp-meteo.env`, inside the server folder. It is created automatically and kept on reinstall.

## Tools

| Tool | Input | Returns |
| --- | --- | --- |
| `meteo_alerts` | `area?`, `min_level?` (`yellow`, `orange`, `red`), `hours?`, `page?` | Active or upcoming warnings matching the filters |
| `meteo_alerts_at_point` | `lat`, `lon`, `hours?` | Warnings whose official area contains that point |
| `meteo_update` | — | Downloads the warnings now |

Every answer starts with the time of the data and ends by crediting AEMET. Example:

```text
AEMET data from 23/12 22:59.
Warnings: 1

ORANGE · Rain · Litoral sur de Alicante
From 23/12 21:59 to 24/12 04:59 · in force
One-hour accumulated precipitation: 40 mm · probability 40%-70%

Source: AEMET
```

### Layer for Maps

If MCP-Maps is installed, it draws the warnings on its map with no setup: mcp-meteo announces the `meteo-alerts` layer (kind `alerts`) in the `layers` key of its `mcp.json`, and MCP-Maps reads it every minute. MCP-Maps' `warnings_at` tool uses it too.

The layer is `data/avisos.geojson`, also served at `/avisos.geojson` (from this computer only). It is a `FeatureCollection` with one `MultiPolygon` per warning, in `[lon, lat]` coordinates (WGS 84), with `level`, `title`, `phenomenon_name`, `areas`, `onset`, `expires` and `measure`. At the top level it has:

- `checked`: time of the last successful download. If it is old, nobody should claim "no warnings".
- `max_age_min`: minutes after which data counts as outdated.
- `coverage`: boxes of the monitored area. They stay inside the territory on purpose, so near a border the answer is "I cannot confirm". With individual regions selected, no coverage is declared.

### Stable layer fields

Other programs read `/avisos.geojson` directly (MCP-Maps, RadioChat). These fields do not change without notice, and a test checks them:

| Where | Field | Value |
| --- | --- | --- |
| top | `checked` | ISO 8601 time, with offset, of the last successful download. Missing until the first download. |
| top | `max_age_min` | Minutes after `checked` beyond which "no warnings" cannot be claimed. |
| top | `coverage` | Monitored boxes `[west, south, east, north]`. Missing if only some regions are monitored: then "no warnings" can never be claimed. |
| top | `features` | One item per warning. |
| warning | `level` | `amarillo`, `naranja` or `rojo`. |
| warning | `phenomenon` / `phenomenon_name` | AEMET code (`CO`, `TO`, `VI`…) and its Spanish name. |
| warning | `area` / `zone` | AEMET zone name and code. |
| warning | `coastal` | `true` for coastal zones (code ending in `C`). |
| warning | `onset` / `expires` | ISO 8601 with offset. |
| geometry | `MultiPolygon` | `[lon, lat]` coordinates. |

AEMET coastal zones are sea only: a coastal town usually falls just outside. `meteo_alerts_at_point` treats a point within 5 km of a coastal zone with a warning as affected, and says so in the answer.

## Requirements

- Linux, macOS or Windows, with Python 3.9 or later.
- Internet connection to download warnings (only `www.aemet.es`). Offline, it answers with the latest data and gives its time.
- Single dependency: `certifi`.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE) and [THIRD_PARTY.md](THIRD_PARTY.md).

Weather data: © AEMET. Agencia Estatal de Meteorología. Use authorised with credit to AEMET as author.
