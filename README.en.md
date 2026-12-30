🇪🇸 [Español](README.md) · 🇬🇧 [English](README.en.md) · 🇫🇷 [Français](README.fr.md) · 🇮🇹 [Italiano](README.it.md) · 🇩🇪 [Deutsch](README.de.md)

# mcp-meteo

MCP server with the official weather warnings for Spain ([AEMET](https://www.aemet.es)) and the rest of Europe ([MeteoAlarm](https://meteoalarm.org)) for the KASAII local AI.

## What it does

- Downloads yellow, orange and red warnings every 15 minutes for the areas you choose: Spanish provinces, the whole of Spain or European countries.
- The model can ask which warnings apply to an area ("are there warnings in Alicante?") or to some coordinates ("is there any warning where I am?").
- If the data is old or there is no connection, it says so. **It never answers "no warnings" without recent data.**
- Leaves the warnings and their polygons in a local GeoJSON file, so Maps or another server can draw them or cross them with routes.
- No API key or sign-up: it uses the public channels of AEMET and MeteoAlarm.

## Screenshots

![Warnings panel (example data)](assets/screenshot-1.png)
![Choosing areas in the initial setup](assets/screenshot-2.png)

The screenshots use example data.

## Installing from the KASAII store

Open the KASAII store, search for **Meteo** and press "Install". When it finishes, the initial setup opens so you can choose which areas to monitor.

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

The first time nothing is chosen and no warnings are downloaded: the Meteo panel asks you to choose what to monitor.

- **Spain (AEMET):** the whole of Spain or one or more provinces, grouped by autonomous community.
- **Other European countries (MeteoAlarm):** whole countries. There are 37: Spain goes through AEMET.

Upgrading from an earlier version keeps what you had: the whole of Spain, or the provinces of the communities you had chosen.

In **Settings** you choose how often to download, when data counts as outdated, how many hours ahead to look and the page size of answers.

The access token is in `mcp-meteo.env`, inside the server folder. It is created automatically and kept on reinstall.

## Tools

| Tool | Input | Returns |
| --- | --- | --- |
| `meteo_alerts` | `area?`, `min_level?` (`yellow`, `orange`, `red`), `hours?`, `page?` | Active or upcoming warnings matching the filters |
| `meteo_alerts_at_point` | `lat`, `lon`, `hours?` | Warnings whose official area contains that point |
| `meteo_update` | — | Downloads the warnings now |

Every answer starts with the current time and the time of the data, and ends by crediting the source. Each warning comes with its status already worked out ("In force until today at 23:59", "Upcoming: starts tomorrow at 06:00 (in 12 h)"), so a small model does not have to do date arithmetic.

### Warnings without a drawn area

AEMET and some countries (Norway, French coastal warnings…) send the polygon of each warning. Most European countries only send an area code. Those warnings:

- are not drawn as an area: they are placed as a marker at the centre of the Natural Earth region with exactly that name, and if there is none, they only appear in the list;
- do not count as "this point is inside" in coordinate queries, but the answer lists them separately for the user to check;
- stop their country from being declared covered: while there is one, "no warnings" is never said there.

### Layers for Maps

If MCP-Maps is installed, it draws the warnings with no setup. mcp-meteo announces two layers in the `layers` key of its `mcp.json`:

| Layer | Kind | Content |
| --- | --- | --- |
| `meteo-alerts` | `alerts` | `data/avisos.geojson`, also at `/avisos.geojson`: warnings with a polygon |
| `meteo-markers` | `geojson` | `data/marcadores.geojson`, also at `/marcadores.geojson`: warnings without a polygon, as a point |

The addresses only answer from this computer.

### Stable layer fields

Other programs read `/avisos.geojson` directly (MCP-Maps, RadioChat). These fields do not change without notice, and a test checks them:

| Where | Field | Value |
| --- | --- | --- |
| top | `checked` | ISO 8601 time, with offset, of the last successful download. Missing until the first download. |
| top | `max_age_min` | Minutes after `checked` beyond which "no warnings" cannot be claimed. |
| top | `coverage` | Boxes `[west, south, east, north]` where "no warnings" can be claimed. Missing if no areas are chosen or no source answered. |
| top | `features` | One item per warning with a polygon. |
| warning | `level` | `amarillo`, `naranja` or `rojo`. |
| warning | `phenomenon` / `phenomenon_name` | Two-letter code (`CO`, `TO`, `VI`…; AEMET's, also for MeteoAlarm) and its Spanish name. |
| warning | `area` / `zone` | Area name and code. |
| warning | `coastal` | `true` for coastal areas. |
| warning | `onset` / `expires` | ISO 8601 with offset. |
| warning | `source` / `country` | `AEMET` or `MeteoAlarm`, and the country's ISO code. |
| geometry | `MultiPolygon` | `[lon, lat]` coordinates. |

Each area's coverage is only included if its source answered in the last download. The boxes stay inside the territory on purpose, so near a border the answer is "I cannot confirm".

AEMET coastal zones are sea only: a coastal town usually falls just outside. `meteo_alerts_at_point` treats a point within 5 km of a coastal zone with a warning as affected, and says so in the answer.

## Requirements

- Linux, macOS or Windows, with Python 3.9 or later.
- Internet connection to download warnings (only `www.aemet.es` and `feeds.meteoalarm.org`). Offline, it answers with the latest data and gives its time.
- Single dependency: `certifi`.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE) and [THIRD_PARTY.md](THIRD_PARTY.md).

Weather data: © AEMET. Agencia Estatal de Meteorología (use authorised with credit to AEMET as author) and MeteoAlarm (EUMETNET), under terms equivalent to CC BY 4.0. Borders and regions: Natural Earth, public domain.
