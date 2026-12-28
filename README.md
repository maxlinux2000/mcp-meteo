🇪🇸 [Español](README.md) · 🇬🇧 [English](README.en.md) · 🇫🇷 [Français](README.fr.md) · 🇮🇹 [Italiano](README.it.md)

# mcp-meteo

Servidor MCP con los avisos meteorológicos oficiales de [AEMET](https://www.aemet.es) (España) para la IA local de KASAII.

## Qué hace

- Descarga cada 15 minutos los avisos amarillos, naranjas y rojos de AEMET y los guarda en el equipo.
- El modelo puede preguntar qué avisos hay en una zona («¿hay avisos en Alicante?») o en unas coordenadas («¿hay algún aviso donde estoy?»).
- Si los datos son antiguos o no hay conexión, lo dice. **Nunca responde «no hay avisos» sin datos recientes.**
- Deja los avisos con sus polígonos en un GeoJSON local, para que Mapas u otro servidor los dibuje o los cruce con rutas.
- No necesita clave de API ni registro: usa los canales públicos RSS de AEMET.

## Capturas

![Panel de avisos (datos de ejemplo)](assets/screenshot-1.png)
![Elección de zonas, tema oscuro](assets/screenshot-2.png)

Las capturas usan datos de ejemplo.

## Instalación desde la tienda de KASAII

Abre la tienda de KASAII, busca **Meteo** y pulsa «Instalar». KASAII lo arranca solo y no hace falta configurar nada.

## Instalación a mano

Necesitas Python 3.9 o posterior. El instalador copia el servidor a `~/IA/MCP/meteo/` (o a `$IA_DIR/MCP/meteo/`), crea su entorno de Python y no arranca nada ni crea servicios.

**Linux y macOS**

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

Después abre KASAII o pulsa ▶ en 🧠 → Servidores MCP. Sin KASAII, ejecuta `start-mcp-meteo.sh` (o `start-mcp-meteo.bat`). Para usarlo como servicio de systemd sin KASAII, instala con `--service`.

Para desinstalar: `./install.sh --home ~/IA/MCP/meteo --uninstall`.

## Configuración inicial

No hace falta. Por defecto descarga los avisos de toda España. En el panel (pestaña de Meteo en KASAII) puedes:

- **Zonas:** limitar los avisos a una o varias comunidades autónomas.
- **Ajustes:** cada cuántos minutos se descarga, a partir de cuándo los datos se consideran anticuados, cuántas horas mira hacia delante y el tamaño de página de las respuestas.

El token de acceso está en `mcp-meteo.env`, dentro de la carpeta del servidor. Se crea solo y se conserva al reinstalar.

## Herramientas

| Herramienta | Entrada | Devuelve |
| --- | --- | --- |
| `meteo_alerts` | `area?`, `min_level?` (`yellow`, `orange`, `red`), `hours?`, `page?` | Avisos activos o próximos que cumplen los filtros |
| `meteo_alerts_at_point` | `lat`, `lon`, `hours?` | Avisos cuya zona oficial contiene ese punto |
| `meteo_update` | — | Descarga los avisos ahora |

Todas las respuestas empiezan con la hora de los datos y terminan citando a AEMET. Ejemplo:

```text
Datos de AEMET de 23/12 22:59.
Avisos: 1

NARANJA · Lluvias · Litoral sur de Alicante
De 23/12 21:59 a 24/12 04:59 · en vigor
Precipitación acumulada en una hora: 40 mm · probabilidad 40%-70%

Fuente: AEMET
```

### Capa para Mapas

Si MCP-Maps está instalado, dibuja los avisos en su mapa sin configurar nada: mcp-meteo anuncia la capa `meteo-alerts` (tipo `alerts`) en la clave `layers` de su `mcp.json`, y MCP-Maps la lee cada minuto. La herramienta `warnings_at` de MCP-Maps también la usa.

La capa es `data/avisos.geojson`, que también se sirve en `/avisos.geojson` (solo desde este equipo). Es un `FeatureCollection` con un `MultiPolygon` por aviso, en coordenadas `[lon, lat]` (WGS 84), con `level`, `title`, `phenomenon_name`, `areas`, `onset`, `expires` y `measure`. En el nivel superior lleva:

- `checked`: hora de la última descarga correcta. Si es antigua, nadie debe afirmar «sin avisos».
- `max_age_min`: minutos tras los que los datos se consideran anticuados.
- `coverage`: cajas de la zona vigilada. Quedan dentro del territorio a propósito, así que cerca de una frontera la respuesta es «no puedo confirmarlo». Con comunidades sueltas no se declara cobertura.

### Campos estables de la capa

Otros programas leen `/avisos.geojson` directamente (MCP-Maps, RadioChat). Estos campos no cambian sin aviso, y una prueba comprueba que están:

| Dónde | Campo | Valor |
| --- | --- | --- |
| arriba | `checked` | Hora ISO 8601, con desfase, de la última descarga correcta. Falta hasta la primera descarga. |
| arriba | `max_age_min` | Minutos tras `checked` pasados los cuales no se puede afirmar «sin avisos». |
| arriba | `coverage` | Cajas `[oeste, sur, este, norte]` vigiladas. Falta si solo se vigilan algunas comunidades: entonces nunca se puede afirmar «sin avisos». |
| arriba | `features` | Un elemento por aviso. |
| aviso | `level` | `amarillo`, `naranja` o `rojo`. |
| aviso | `phenomenon` / `phenomenon_name` | Código de AEMET (`CO`, `TO`, `VI`…) y su nombre en español. |
| aviso | `area` / `zone` | Nombre y código de la zona de AEMET. |
| aviso | `coastal` | `true` en las zonas costeras (código terminado en `C`). |
| aviso | `onset` / `expires` | ISO 8601 con desfase. |
| geometría | `MultiPolygon` | Coordenadas `[lon, lat]`. |

Las zonas costeras de AEMET son solo de mar: una población de la costa suele quedar justo fuera. `meteo_alerts_at_point` da por afectado un punto a menos de 5 km de una zona costera con aviso, y lo dice en la respuesta.

## Requisitos

- Linux, macOS o Windows, con Python 3.9 o posterior.
- Conexión a internet para descargar los avisos (solo `www.aemet.es`). Sin conexión responde con los últimos datos e indica su hora.
- Única dependencia: `certifi`.

## Licencia

GPL-3.0-or-later. Ver [LICENSE](LICENSE) y [THIRD_PARTY.md](THIRD_PARTY.md).

Datos meteorológicos: © AEMET. Agencia Estatal de Meteorología. Uso autorizado citando a AEMET como autora.
