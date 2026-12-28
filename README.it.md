🇪🇸 [Español](README.md) · 🇬🇧 [English](README.en.md) · 🇫🇷 [Français](README.fr.md) · 🇮🇹 [Italiano](README.it.md)

# mcp-meteo

Server MCP con le allerte meteo ufficiali dell'[AEMET](https://www.aemet.es) (Spagna) per l'IA locale di KASAII.

## Cosa fa

- Scarica ogni 15 minuti le allerte gialle, arancioni e rosse dell'AEMET e le conserva sul computer.
- Il modello può chiedere quali allerte riguardano una zona («ci sono allerte ad Alicante?») o delle coordinate («c'è qualche allerta dove mi trovo?»).
- Se i dati sono vecchi o manca la connessione, lo dice. **Non risponde mai «nessuna allerta» senza dati recenti.**
- Lascia le allerte con i loro poligoni in un file GeoJSON locale, perché Mappe o un altro server possa disegnarle o incrociarle con i percorsi.
- Senza chiave API né registrazione: usa i canali RSS pubblici dell'AEMET.

## Schermate

![Pannello delle allerte (dati di esempio)](assets/screenshot-1.png)
![Scelta delle zone, tema scuro](assets/screenshot-2.png)

Le schermate usano dati di esempio.

## Installazione dal negozio di KASAII

Apri il negozio di KASAII, cerca **Meteo** e premi «Installa». KASAII lo avvia da solo e non serve configurare nulla.

## Installazione manuale

Serve Python 3.9 o successivo. Il programma di installazione copia il server in `~/IA/MCP/meteo/` (o in `$IA_DIR/MCP/meteo/`), crea il suo ambiente Python, non avvia nulla e non crea servizi.

**Linux e macOS**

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

Poi apri KASAII o premi ▶ in 🧠 → Server MCP. Senza KASAII, esegui `start-mcp-meteo.sh` (o `start-mcp-meteo.bat`). Per usarlo come servizio systemd senza KASAII, installa con `--service`.

Per disinstallare: `./install.sh --home ~/IA/MCP/meteo --uninstall`.

## Configurazione iniziale

Non serve. Per impostazione predefinita scarica le allerte di tutta la Spagna. Nel pannello (scheda Meteo in KASAII) puoi:

- **Zone:** limitare le allerte a una o più comunità autonome.
- **Impostazioni:** ogni quanti minuti scaricare, dopo quanto i dati sono superati, quante ore considerare in anticipo e la dimensione di pagina delle risposte.

Il token di accesso si trova in `mcp-meteo.env`, nella cartella del server. Si crea da solo e si conserva quando reinstalli.

## Strumenti

| Strumento | Ingresso | Restituisce |
| --- | --- | --- |
| `meteo_alerts` | `area?`, `min_level?` (`yellow`, `orange`, `red`), `hours?`, `page?` | Allerte attive o imminenti che rispettano i filtri |
| `meteo_alerts_at_point` | `lat`, `lon`, `hours?` | Allerte la cui zona ufficiale contiene quel punto |
| `meteo_update` | — | Scarica le allerte ora |

Ogni risposta inizia con l'ora dei dati e termina citando l'AEMET. Esempio:

```text
Dati AEMET del 23/12 22:59.
Allerte: 1

ARANCIONE · Piogge · Litoral sur de Alicante
Dal 23/12 21:59 al 24/12 04:59 · in vigore
One-hour accumulated precipitation: 40 mm · probabilità 40%-70%

Fonte: AEMET
```

L'AEMET pubblica i suoi testi in spagnolo e in inglese: in francese e in italiano il dettaglio dell'allerta appare in inglese.

### Livello per Mappe

Se MCP-Maps è installato, disegna le allerte sulla sua mappa senza configurare nulla: mcp-meteo annuncia il livello `meteo-alerts` (tipo `alerts`) nella chiave `layers` del suo `mcp.json`, e MCP-Maps lo legge ogni minuto. Lo usa anche lo strumento `warnings_at` di MCP-Maps.

Il livello è `data/avisos.geojson`, servito anche su `/avisos.geojson` (solo da questo computer). È una `FeatureCollection` con un `MultiPolygon` per allerta, in coordinate `[lon, lat]` (WGS 84), con `level`, `title`, `phenomenon_name`, `areas`, `onset`, `expires` e `measure`. Al livello superiore contiene:

- `checked`: ora dell'ultimo scaricamento riuscito. Se è vecchia, nessuno deve affermare «nessuna allerta».
- `max_age_min`: minuti dopo i quali i dati sono superati.
- `coverage`: riquadri della zona sorvegliata. Restano apposta dentro il territorio, quindi vicino a un confine la risposta è «non posso confermarlo». Con singole comunità scelte non si dichiara copertura.

### Campi stabili del livello

Altri programmi leggono `/avisos.geojson` direttamente (MCP-Maps, RadioChat). Questi campi non cambiano senza preavviso, e un test li verifica:

| Dove | Campo | Valore |
| --- | --- | --- |
| in alto | `checked` | Ora ISO 8601, con fuso, dell'ultimo scaricamento riuscito. Manca fino al primo scaricamento. |
| in alto | `max_age_min` | Minuti dopo `checked` oltre i quali non si può affermare «nessuna allerta». |
| in alto | `coverage` | Riquadri sorvegliati `[ovest, sud, est, nord]`. Manca se si sorvegliano solo alcune comunità: allora non si può mai affermare «nessuna allerta». |
| in alto | `features` | Un elemento per allerta. |
| allerta | `level` | `amarillo`, `naranja` o `rojo`. |
| allerta | `phenomenon` / `phenomenon_name` | Codice AEMET (`CO`, `TO`, `VI`…) e il suo nome in spagnolo. |
| allerta | `area` / `zone` | Nome e codice della zona AEMET. |
| allerta | `coastal` | `true` per le zone costiere (codice che termina con `C`). |
| allerta | `onset` / `expires` | ISO 8601 con fuso. |
| geometria | `MultiPolygon` | Coordinate `[lon, lat]`. |

Le zone costiere dell'AEMET sono solo di mare: un paese costiero di solito resta appena fuori. `meteo_alerts_at_point` considera interessato un punto a meno di 5 km da una zona costiera in allerta, e lo dice nella risposta.

## Requisiti

- Linux, macOS o Windows, con Python 3.9 o successivo.
- Connessione a internet per scaricare le allerte (solo `www.aemet.es`). Senza connessione risponde con gli ultimi dati e ne indica l'ora.
- Unica dipendenza: `certifi`.

## Licenza

GPL-3.0-or-later. Vedi [LICENSE](LICENSE) e [THIRD_PARTY.md](THIRD_PARTY.md).

Dati meteo: © AEMET. Agencia Estatal de Meteorología. Uso autorizzato citando l'AEMET come autrice.
