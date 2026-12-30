# Componentes y datos de terceros

| Componente | Uso | Licencia | Origen |
| --- | --- | --- | --- |
| certifi | Certificados raíz para descargar por https | MPL-2.0 (compatible con GPL-3.0) | https://github.com/certifi/python-certifi |
| Avisos de AEMET | Datos que descarga el servidor; no se incluyen en el repositorio | Uso y reproducción autorizados citando a AEMET como autora | https://www.aemet.es/es/rss_info/avisos/esp |
| Avisos de MeteoAlarm (EUMETNET) | Datos que descarga el servidor; no se incluyen en el repositorio | Equivalente a CC BY 4.0, con las condiciones de uso de MeteoAlarm; se cita a MeteoAlarm y al servicio meteorológico de cada país | https://meteoalarm.org |
| Natural Earth 1:10m (países y regiones) | `src/geodata.json`, generado con `tools/build_geodata.py`: cajas de cobertura y centros de región | Dominio público | https://www.naturalearthdata.com |

El resto del código usa solo la biblioteca estándar de Python.
