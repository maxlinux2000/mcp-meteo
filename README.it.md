🇪🇸 [Español](README.md) · 🇬🇧 [English](README.en.md) · 🇫🇷 [Français](README.fr.md) · 🇮🇹 [Italiano](README.it.md) · 🇩🇪 [Deutsch](README.de.md)

# mcp-meteo

Server MCP con le allerte meteo ufficiali della Spagna ([AEMET](https://www.aemet.es)) e del resto d'Europa ([MeteoAlarm](https://meteoalarm.org)) per l'IA locale di KASAII.

## Cosa fa

- Scarica ogni 15 minuti le allerte gialle, arancioni e rosse delle zone che scegli: province della Spagna, tutta la Spagna o paesi europei.
- Il modello può chiedere quali allerte riguardano una zona («ci sono allerte ad Alicante?») o delle coordinate («c'è qualche allerta dove mi trovo?»).
- Se i dati sono vecchi o manca la connessione, lo dice. **Non risponde mai «nessuna allerta» senza dati recenti.**
- Lascia le allerte con i loro poligoni in un file GeoJSON locale, perché Mappe o un altro server possa disegnarle o incrociarle con i percorsi.
- Senza chiave API né registrazione: usa i canali pubblici dell'AEMET e di MeteoAlarm.

## Schermate

![Pannello delle allerte (dati di esempio)](assets/screenshot-1.png)
![Scelta delle zone nella configurazione iniziale](assets/screenshot-2.png)

Le schermate usano dati di esempio.

## Installazione dal negozio di KASAII

Apri il negozio di KASAII, cerca **Meteo** e premi «Installa». Alla fine si apre la configurazione iniziale per scegliere quali zone sorvegliare.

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

La prima volta non c'è nulla di scelto e non si scarica nessuna allerta: il pannello di Meteo chiede di scegliere cosa sorvegliare.

- **Spagna (AEMET):** tutta la Spagna o una o più province, raggruppate per comunità autonoma.
- **Altri paesi europei (MeteoAlarm):** paesi interi. Sono 37: la Spagna passa per l'AEMET.

Chi aggiorna da una versione precedente conserva ciò che aveva: tutta la Spagna, o le province delle comunità che aveva scelto.

In **Impostazioni** si sceglie ogni quanti minuti scaricare, dopo quanto i dati sono superati, quante ore considerare in anticipo e la dimensione di pagina delle risposte.

Il token di accesso si trova in `mcp-meteo.env`, nella cartella del server. Si crea da solo e si conserva quando reinstalli.

## Strumenti

| Strumento | Ingresso | Restituisce |
| --- | --- | --- |
| `meteo_alerts` | `area?`, `min_level?` (`yellow`, `orange`, `red`), `hours?`, `page?` | Allerte attive o imminenti che rispettano i filtri |
| `meteo_alerts_at_point` | `lat`, `lon`, `hours?` | Allerte la cui zona ufficiale contiene quel punto |
| `meteo_update` | — | Scarica le allerte ora |

Ogni risposta inizia con l'ora attuale e quella dei dati, e termina citando la fonte. Ogni allerta riporta il suo stato già calcolato («In vigore fino a oggi alle 23:59», «Prossima: inizia domani alle 06:00 (tra 12 h)»), così un modello piccolo non deve fare calcoli con le date.

L'AEMET pubblica i suoi testi in spagnolo e in inglese: in francese, in italiano e in tedesco il dettaglio dell'allerta appare in inglese.

### Allerte senza zona disegnata

L'AEMET e alcuni paesi (Norvegia, le allerte costiere francesi…) inviano il poligono di ogni allerta. La maggior parte dei paesi europei invia solo un codice di zona. Queste allerte:

- non si disegnano come zona: si collocano come segnaposto al centro della regione di Natural Earth con esattamente quel nome, e se non c'è, compaiono solo nell'elenco;
- non contano come «questo punto è dentro» nelle richieste per coordinate, ma la risposta le elenca a parte perché l'utente le controlli;
- impediscono che il loro paese sia dichiarato coperto: finché ce n'è una, lì non si dice mai «nessuna allerta».

### Livelli per Mappe

Se MCP-Maps è installato, disegna le allerte senza configurare nulla. mcp-meteo annuncia due livelli nella chiave `layers` del suo `mcp.json`:

| Livello | Tipo | Contenuto |
| --- | --- | --- |
| `meteo-alerts` | `alerts` | `data/avisos.geojson`, anche su `/avisos.geojson`: le allerte con poligono |
| `meteo-markers` | `geojson` | `data/marcadores.geojson`, anche su `/marcadores.geojson`: le allerte senza poligono, come punto |

Gli indirizzi rispondono solo da questo computer.

### Campi stabili del livello

Altri programmi leggono `/avisos.geojson` direttamente (MCP-Maps, RadioChat). Questi campi non cambiano senza preavviso, e un test li verifica:

| Dove | Campo | Valore |
| --- | --- | --- |
| in alto | `checked` | Ora ISO 8601, con fuso, dell'ultimo scaricamento riuscito. Manca fino al primo scaricamento. |
| in alto | `max_age_min` | Minuti dopo `checked` oltre i quali non si può affermare «nessuna allerta». |
| in alto | `coverage` | Riquadri `[ovest, sud, est, nord]` dove si può affermare «nessuna allerta». Manca se non ci sono zone scelte o nessuna fonte ha risposto. |
| in alto | `features` | Un elemento per allerta con poligono. |
| allerta | `level` | `amarillo`, `naranja` o `rojo`. |
| allerta | `phenomenon` / `phenomenon_name` | Codice di due lettere (`CO`, `TO`, `VI`…; quelli dell'AEMET, anche per MeteoAlarm) e il suo nome in spagnolo. |
| allerta | `area` / `zone` | Nome e codice della zona. |
| allerta | `coastal` | `true` per le zone costiere. |
| allerta | `onset` / `expires` | ISO 8601 con fuso. |
| allerta | `source` / `country` | `AEMET` o `MeteoAlarm`, e il codice ISO del paese. |
| geometria | `MultiPolygon` | Coordinate `[lon, lat]`. |

La copertura di ogni zona si include solo se la sua fonte ha risposto nell'ultimo scaricamento. I riquadri restano apposta dentro il territorio, quindi vicino a un confine la risposta è «non posso confermarlo».

Le zone costiere dell'AEMET sono solo di mare: un paese costiero di solito resta appena fuori. `meteo_alerts_at_point` considera interessato un punto a meno di 5 km da una zona costiera in allerta, e lo dice nella risposta.

## Requisiti

- Linux, macOS o Windows, con Python 3.9 o successivo.
- Connessione a internet per scaricare le allerte (solo `www.aemet.es` e `feeds.meteoalarm.org`). Senza connessione risponde con gli ultimi dati e ne indica l'ora.
- Unica dipendenza: `certifi`.

## Licenza

GPL-3.0-or-later. Vedi [LICENSE](LICENSE) e [THIRD_PARTY.md](THIRD_PARTY.md).

Dati meteo: © AEMET. Agencia Estatal de Meteorología (uso autorizzato citando l'AEMET come autrice) e MeteoAlarm (EUMETNET), con condizioni equivalenti a CC BY 4.0. Confini e regioni: Natural Earth, pubblico dominio.
