🇪🇸 [Español](README.md) · 🇬🇧 [English](README.en.md) · 🇫🇷 [Français](README.fr.md) · 🇮🇹 [Italiano](README.it.md) · 🇩🇪 [Deutsch](README.de.md)

# mcp-meteo

Servidor MCP con los avisos meteorológicos oficiales de España ([AEMET](https://www.aemet.es)) y del resto de Europa ([MeteoAlarm](https://meteoalarm.org)) para la IA local de KASAII.

## Qué hace

- Descarga cada 15 minutos los avisos amarillos, naranjas y rojos de las zonas que elijas: provincias de España, toda España o países de Europa.
- El modelo puede preguntar qué avisos hay en una zona («¿hay avisos en Alicante?») o en unas coordenadas («¿hay algún aviso donde estoy?»).
- Si los datos son antiguos o no hay conexión, lo dice. **Nunca responde «no hay avisos» sin datos recientes.**
- Deja los avisos con sus polígonos en un GeoJSON local, para que Mapas u otro servidor los dibuje o los cruce con rutas.
- No necesita clave de API ni registro: usa los canales públicos de AEMET y de MeteoAlarm.

## Capturas

![Panel de avisos (datos de ejemplo)](assets/screenshot-1.png)
![Elección de zonas en la configuración inicial](assets/screenshot-2.png)

Las capturas usan datos de ejemplo.

## Instalación desde la tienda de KASAII

Abre la tienda de KASAII, busca **Meteo** y pulsa «Instalar». Al terminar se abre la configuración inicial para elegir qué zonas vigilar.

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

La primera vez no hay nada elegido y no se descarga ningún aviso: el panel de Meteo pide elegir qué vigilar.

- **España (AEMET):** toda España o una o varias provincias, agrupadas por comunidad.
- **Otros países de Europa (MeteoAlarm):** países enteros. Son 37: España va por AEMET.

Quien actualiza desde una versión anterior conserva lo que tenía: toda España, o las provincias de las comunidades que hubiera elegido.

En **Ajustes** se elige cada cuántos minutos se descarga, a partir de cuándo los datos se consideran anticuados, cuántas horas mira hacia delante y el tamaño de página de las respuestas.

El token de acceso está en `mcp-meteo.env`, dentro de la carpeta del servidor. Se crea solo y se conserva al reinstalar.

## Herramientas

| Herramienta | Entrada | Devuelve |
| --- | --- | --- |
| `meteo_alerts` | `area?`, `min_level?` (`yellow`, `orange`, `red`), `hours?`, `page?` | Avisos activos o próximos que cumplen los filtros |
| `meteo_alerts_at_point` | `lat`, `lon`, `hours?` | Avisos cuya zona oficial contiene ese punto |
| `meteo_update` | — | Descarga los avisos ahora |

Todas las respuestas empiezan con la hora actual y la de los datos, y terminan citando la fuente. Cada aviso trae su estado ya calculado («En vigor hasta hoy a las 23:59», «Próximo: empieza mañana a las 06:00 (dentro de 12 h)»), para que un modelo pequeño no tenga que hacer cuentas con fechas.

### Avisos sin zona dibujada

AEMET y algunos países (Noruega, los costeros de Francia…) mandan el polígono de cada aviso. La mayoría de países europeos solo mandan un código de zona. Esos avisos:

- no se dibujan como zona: se colocan como marcador en el centro de la región de Natural Earth que tiene exactamente ese nombre, y si no la hay, solo salen en la lista;
- no cuentan como «este punto está dentro» en las consultas por coordenadas, pero la respuesta los lista aparte para que el usuario los revise;
- hacen que su país no se declare cubierto: mientras haya alguno, allí nunca se dice «sin avisos».

### Capas para Mapas

Si MCP-Maps está instalado, dibuja los avisos sin configurar nada. mcp-meteo anuncia dos capas en la clave `layers` de su `mcp.json`:

| Capa | Tipo | Contenido |
| --- | --- | --- |
| `meteo-alerts` | `alerts` | `data/avisos.geojson`, también en `/avisos.geojson`: los avisos con polígono |
| `meteo-markers` | `geojson` | `data/marcadores.geojson`, también en `/marcadores.geojson`: los avisos sin polígono, como un punto |

Las direcciones solo responden desde este equipo.

### Campos estables de la capa

Otros programas leen `/avisos.geojson` directamente (MCP-Maps, RadioChat). Estos campos no cambian sin aviso, y una prueba comprueba que están:

| Dónde | Campo | Valor |
| --- | --- | --- |
| arriba | `checked` | Hora ISO 8601, con desfase, de la última descarga correcta. Falta hasta la primera descarga. |
| arriba | `max_age_min` | Minutos tras `checked` pasados los cuales no se puede afirmar «sin avisos». |
| arriba | `coverage` | Cajas `[oeste, sur, este, norte]` donde se puede afirmar «sin avisos». Falta si no hay zonas elegidas o ninguna fuente respondió. |
| arriba | `features` | Un elemento por aviso con polígono. |
| aviso | `level` | `amarillo`, `naranja` o `rojo`. |
| aviso | `phenomenon` / `phenomenon_name` | Código de dos letras (`CO`, `TO`, `VI`…; los de AEMET, también para MeteoAlarm) y su nombre en español. |
| aviso | `area` / `zone` | Nombre y código de la zona. |
| aviso | `coastal` | `true` en las zonas costeras. |
| aviso | `onset` / `expires` | ISO 8601 con desfase. |
| aviso | `source` / `country` | `AEMET` o `MeteoAlarm`, y el código ISO del país. |
| geometría | `MultiPolygon` | Coordenadas `[lon, lat]`. |

La cobertura de cada zona solo se incluye si su fuente respondió en la última descarga. Las cajas quedan dentro del territorio a propósito, así que cerca de una frontera la respuesta es «no puedo confirmarlo».

Las zonas costeras de AEMET son solo de mar: una población de la costa suele quedar justo fuera. `meteo_alerts_at_point` da por afectado un punto a menos de 5 km de una zona costera con aviso, y lo dice en la respuesta.

## Requisitos

- Linux, macOS o Windows, con Python 3.9 o posterior.
- Conexión a internet para descargar los avisos (solo `www.aemet.es` y `feeds.meteoalarm.org`). Sin conexión responde con los últimos datos e indica su hora.
- Única dependencia: `certifi`.

## Licencia

GPL-3.0-or-later. Ver [LICENSE](LICENSE) y [THIRD_PARTY.md](THIRD_PARTY.md).

Datos meteorológicos: © AEMET. Agencia Estatal de Meteorología (uso autorizado citando a AEMET como autora) y MeteoAlarm (EUMETNET), con licencia equivalente a CC BY 4.0. Límites y regiones: Natural Earth, de dominio público.
