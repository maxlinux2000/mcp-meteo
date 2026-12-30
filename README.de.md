🇪🇸 [Español](README.md) · 🇬🇧 [English](README.en.md) · 🇫🇷 [Français](README.fr.md) · 🇮🇹 [Italiano](README.it.md) · 🇩🇪 [Deutsch](README.de.md)

# mcp-meteo

MCP-Server mit den amtlichen Wetterwarnungen für Spanien ([AEMET](https://www.aemet.es)) und das übrige Europa ([MeteoAlarm](https://meteoalarm.org)) für die lokale KI von KASAII.

## Was es macht

- Lädt alle 15 Minuten gelbe, orange und rote Warnungen für die gewählten Gebiete: Provinzen Spaniens, ganz Spanien oder Länder Europas.
- Das Modell kann fragen, welche Warnungen für ein Gebiet („gibt es Warnungen in Alicante?“) oder für Koordinaten („gibt es eine Warnung, wo ich bin?“) gelten.
- Sind die Daten alt oder fehlt die Verbindung, sagt es das. **Ohne aktuelle Daten antwortet es nie „keine Warnungen“.**
- Legt die Warnungen mit ihren Polygonen in einer lokalen GeoJSON-Datei ab, damit Karten oder ein anderer Server sie zeichnen oder mit Routen abgleichen kann.
- Ohne API-Schlüssel und ohne Anmeldung: Es nutzt die öffentlichen Kanäle von AEMET und MeteoAlarm.

## Bildschirmfotos

![Warnungsübersicht (Beispieldaten)](assets/screenshot-1.png)
![Gebietsauswahl in der Ersteinrichtung](assets/screenshot-2.png)

Die Bildschirmfotos zeigen Beispieldaten.

## Installation aus dem KASAII-Store

Öffne den KASAII-Store, suche **Meteo** und drücke „Installieren“. Danach öffnet sich die Ersteinrichtung, um die zu überwachenden Gebiete zu wählen.

## Manuelle Installation

Du brauchst Python 3.9 oder neuer. Das Installationsprogramm kopiert den Server nach `~/IA/MCP/meteo/` (oder `$IA_DIR/MCP/meteo/`), erstellt seine Python-Umgebung, startet nichts und richtet keine Dienste ein.

**Linux und macOS**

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

Öffne dann KASAII oder drücke ▶ in 🧠 → MCP-Server. Ohne KASAII starte `start-mcp-meteo.sh` (oder `start-mcp-meteo.bat`). Um es ohne KASAII als systemd-Dienst zu nutzen, installiere mit `--service`.

Zum Deinstallieren: `./install.sh --home ~/IA/MCP/meteo --uninstall`.

## Ersteinrichtung

Beim ersten Mal ist nichts ausgewählt und es werden keine Warnungen geladen: Das Panel von Meteo fragt, was überwacht werden soll.

- **Spanien (AEMET):** ganz Spanien oder eine oder mehrere Provinzen, nach autonomer Gemeinschaft gruppiert.
- **Andere Länder Europas (MeteoAlarm):** ganze Länder. Es sind 37: Spanien läuft über AEMET.

Wer von einer früheren Version aktualisiert, behält seine Auswahl: ganz Spanien oder die Provinzen der gewählten Gemeinschaften.

Unter **Einstellungen** legst du fest, wie oft geladen wird, ab wann Daten als veraltet gelten, wie viele Stunden vorausgeschaut wird und wie lang eine Antwortseite ist.

Das Zugriffstoken steht in `mcp-meteo.env` im Serverordner. Es wird automatisch erstellt und bleibt bei einer Neuinstallation erhalten.

## Werkzeuge

| Werkzeug | Eingabe | Liefert |
| --- | --- | --- |
| `meteo_alerts` | `area?`, `min_level?` (`yellow`, `orange`, `red`), `hours?`, `page?` | Aktive oder bevorstehende Warnungen, die den Filtern entsprechen |
| `meteo_alerts_at_point` | `lat`, `lon`, `hours?` | Warnungen, deren amtliches Gebiet diesen Punkt enthält |
| `meteo_update` | — | Lädt die Warnungen jetzt |

Jede Antwort beginnt mit der aktuellen Uhrzeit und der Zeit der Daten und endet mit der Quellenangabe. Jede Warnung bringt ihren Status schon berechnet mit („Gültig bis heute um 23:59“, „Bevorstehend: beginnt morgen um 06:00 (in 12 h)“), damit ein kleines Modell nicht mit Datumsangaben rechnen muss.

AEMET veröffentlicht seine Texte auf Spanisch und Englisch: Auf Französisch, Italienisch und Deutsch erscheinen die Details der Warnung auf Englisch.

### Warnungen ohne gezeichnetes Gebiet

AEMET und einige Länder (Norwegen, französische Küstenwarnungen…) senden das Polygon jeder Warnung. Die meisten Länder Europas senden nur einen Gebietscode. Diese Warnungen:

- werden nicht als Gebiet gezeichnet: Sie werden als Markierung in die Mitte der Natural-Earth-Region mit genau diesem Namen gesetzt, und gibt es keine, erscheinen sie nur in der Liste;
- zählen bei Koordinatenabfragen nicht als „dieser Punkt liegt darin“, aber die Antwort führt sie getrennt auf, damit der Nutzer sie prüft;
- verhindern, dass ihr Land als abgedeckt gilt: Solange es eine gibt, wird dort nie „keine Warnungen“ gesagt.

### Ebenen für Karten

Ist MCP-Maps installiert, zeichnet es die Warnungen ohne Einrichtung. mcp-meteo kündigt im Schlüssel `layers` seiner `mcp.json` zwei Ebenen an:

| Ebene | Art | Inhalt |
| --- | --- | --- |
| `meteo-alerts` | `alerts` | `data/avisos.geojson`, auch unter `/avisos.geojson`: Warnungen mit Polygon |
| `meteo-markers` | `geojson` | `data/marcadores.geojson`, auch unter `/marcadores.geojson`: Warnungen ohne Polygon, als Punkt |

Die Adressen antworten nur von diesem Computer aus.

### Stabile Felder der Ebene

Andere Programme lesen `/avisos.geojson` direkt (MCP-Maps, RadioChat). Diese Felder ändern sich nicht ohne Ankündigung, und ein Test prüft sie:

| Wo | Feld | Wert |
| --- | --- | --- |
| oben | `checked` | ISO-8601-Zeit mit Zeitversatz des letzten erfolgreichen Downloads. Fehlt bis zum ersten Download. |
| oben | `max_age_min` | Minuten nach `checked`, nach denen „keine Warnungen“ nicht mehr behauptet werden kann. |
| oben | `coverage` | Rechtecke `[West, Süd, Ost, Nord]`, in denen „keine Warnungen“ behauptet werden kann. Fehlt, wenn keine Gebiete gewählt sind oder keine Quelle geantwortet hat. |
| oben | `features` | Ein Eintrag pro Warnung mit Polygon. |
| Warnung | `level` | `amarillo`, `naranja` oder `rojo`. |
| Warnung | `phenomenon` / `phenomenon_name` | Zweibuchstabiger Code (`CO`, `TO`, `VI`…; die von AEMET, auch für MeteoAlarm) und sein spanischer Name. |
| Warnung | `area` / `zone` | Name und Code des Gebiets. |
| Warnung | `coastal` | `true` für Küstengebiete. |
| Warnung | `onset` / `expires` | ISO 8601 mit Zeitversatz. |
| Warnung | `source` / `country` | `AEMET` oder `MeteoAlarm` und der ISO-Code des Landes. |
| Geometrie | `MultiPolygon` | Koordinaten `[lon, lat]`. |

Die Abdeckung eines Gebiets wird nur aufgenommen, wenn seine Quelle beim letzten Download geantwortet hat. Die Rechtecke bleiben absichtlich innerhalb des Gebiets, daher lautet die Antwort nahe einer Grenze „ich kann es nicht bestätigen“.

Die Küstengebiete von AEMET umfassen nur das Meer: Ein Küstenort liegt oft knapp außerhalb. `meteo_alerts_at_point` behandelt einen Punkt in weniger als 5 km Entfernung von einem gewarnten Küstengebiet als betroffen und sagt das in der Antwort.

## Voraussetzungen

- Linux, macOS oder Windows mit Python 3.9 oder neuer.
- Internetverbindung zum Laden der Warnungen (nur `www.aemet.es` und `feeds.meteoalarm.org`). Offline antwortet es mit den letzten Daten und nennt deren Zeit.
- Einzige Abhängigkeit: `certifi`.

## Lizenz

GPL-3.0-or-later. Siehe [LICENSE](LICENSE) und [THIRD_PARTY.md](THIRD_PARTY.md).

Wetterdaten: © AEMET. Agencia Estatal de Meteorología (Nutzung mit Nennung von AEMET als Urheberin erlaubt) und MeteoAlarm (EUMETNET), unter Bedingungen gleichwertig zu CC BY 4.0. Grenzen und Regionen: Natural Earth, gemeinfrei.
