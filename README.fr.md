🇪🇸 [Español](README.md) · 🇬🇧 [English](README.en.md) · 🇫🇷 [Français](README.fr.md) · 🇮🇹 [Italiano](README.it.md) · 🇩🇪 [Deutsch](README.de.md)

# mcp-meteo

Serveur MCP avec les alertes météo officielles de l'Espagne ([AEMET](https://www.aemet.es)) et du reste de l'Europe ([MeteoAlarm](https://meteoalarm.org)) pour l'IA locale de KASAII.

## Ce qu'il fait

- Télécharge toutes les 15 minutes les alertes jaunes, orange et rouges des zones choisies : provinces d'Espagne, toute l'Espagne ou pays d'Europe.
- Le modèle peut demander quelles alertes concernent une zone (« y a-t-il des alertes à Alicante ? ») ou des coordonnées (« y a-t-il une alerte là où je suis ? »).
- Si les données sont anciennes ou s'il n'y a pas de connexion, il le dit. **Il ne répond jamais « aucune alerte » sans données récentes.**
- Laisse les alertes et leurs polygones dans un fichier GeoJSON local, pour que Cartes ou un autre serveur les dessine ou les croise avec des itinéraires.
- Sans clé d'API ni inscription : il utilise les canaux publics de l'AEMET et de MeteoAlarm.

## Captures

![Panneau des alertes (données d'exemple)](assets/screenshot-1.png)
![Choix des zones dans la configuration initiale](assets/screenshot-2.png)

Les captures utilisent des données d'exemple.

## Installation depuis la boutique de KASAII

Ouvrez la boutique de KASAII, cherchez **Météo** et appuyez sur « Installer ». À la fin, la configuration initiale s'ouvre pour choisir les zones à surveiller.

## Installation manuelle

Il faut Python 3.9 ou ultérieur. L'installateur copie le serveur dans `~/IA/MCP/meteo/` (ou `$IA_DIR/MCP/meteo/`), crée son environnement Python, ne démarre rien et ne crée aucun service.

**Linux et macOS**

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

Ouvrez ensuite KASAII ou appuyez sur ▶ dans 🧠 → Serveurs MCP. Sans KASAII, lancez `start-mcp-meteo.sh` (ou `start-mcp-meteo.bat`). Pour l'utiliser comme service systemd sans KASAII, installez avec `--service`.

Pour désinstaller : `./install.sh --home ~/IA/MCP/meteo --uninstall`.

## Configuration initiale

La première fois, rien n'est choisi et aucune alerte n'est téléchargée : le panneau de Météo demande de choisir quoi surveiller.

- **Espagne (AEMET) :** toute l'Espagne ou une ou plusieurs provinces, regroupées par communauté autonome.
- **Autres pays d'Europe (MeteoAlarm) :** pays entiers. Il y en a 37 : l'Espagne passe par l'AEMET.

Une mise à jour depuis une version antérieure conserve ce qui était choisi : toute l'Espagne, ou les provinces des communautés choisies.

Dans **Réglages**, on choisit la fréquence de téléchargement, le délai après lequel les données sont périmées, le nombre d'heures prévues et la taille de page des réponses.

Le jeton d'accès se trouve dans `mcp-meteo.env`, dans le dossier du serveur. Il est créé automatiquement et conservé lors d'une réinstallation.

## Outils

| Outil | Entrée | Renvoie |
| --- | --- | --- |
| `meteo_alerts` | `area?`, `min_level?` (`yellow`, `orange`, `red`), `hours?`, `page?` | Alertes en cours ou à venir correspondant aux filtres |
| `meteo_alerts_at_point` | `lat`, `lon`, `hours?` | Alertes dont la zone officielle contient ce point |
| `meteo_update` | — | Télécharge les alertes maintenant |

Chaque réponse commence par l'heure actuelle et celle des données, et se termine en citant la source. Chaque alerte indique son état déjà calculé (« En cours jusqu'à aujourd'hui à 23:59 », « À venir : commence demain à 06:00 (dans 12 h) »), pour qu'un petit modèle n'ait pas à calculer avec des dates.

L'AEMET publie ses textes en espagnol et en anglais : en français, en italien et en allemand, le détail de l'alerte s'affiche en anglais.

### Alertes sans zone dessinée

L'AEMET et certains pays (Norvège, alertes côtières françaises…) envoient le polygone de chaque alerte. La plupart des pays européens n'envoient qu'un code de zone. Ces alertes :

- ne sont pas dessinées comme une zone : elles sont placées comme marqueur au centre de la région de Natural Earth portant exactement ce nom, et s'il n'y en a pas, elles n'apparaissent que dans la liste ;
- ne comptent pas comme « ce point est dedans » dans les requêtes par coordonnées, mais la réponse les liste à part pour que l'utilisateur les vérifie ;
- empêchent que leur pays soit déclaré couvert : tant qu'il y en a une, on n'y dit jamais « aucune alerte ».

### Couches pour Cartes

Si MCP-Maps est installé, il dessine les alertes sans aucun réglage. mcp-meteo annonce deux couches dans la clé `layers` de son `mcp.json` :

| Couche | Type | Contenu |
| --- | --- | --- |
| `meteo-alerts` | `alerts` | `data/avisos.geojson`, aussi sur `/avisos.geojson` : les alertes avec polygone |
| `meteo-markers` | `geojson` | `data/marcadores.geojson`, aussi sur `/marcadores.geojson` : les alertes sans polygone, sous forme de point |

Les adresses ne répondent que depuis cet ordinateur.

### Champs stables de la couche

D'autres programmes lisent `/avisos.geojson` directement (MCP-Maps, RadioChat). Ces champs ne changent pas sans préavis, et un test les vérifie :

| Où | Champ | Valeur |
| --- | --- | --- |
| en haut | `checked` | Heure ISO 8601, avec décalage, du dernier téléchargement réussi. Absent jusqu'au premier téléchargement. |
| en haut | `max_age_min` | Minutes après `checked` au-delà desquelles on ne peut plus affirmer « aucune alerte ». |
| en haut | `coverage` | Rectangles `[ouest, sud, est, nord]` où l'on peut affirmer « aucune alerte ». Absent si aucune zone n'est choisie ou si aucune source n'a répondu. |
| en haut | `features` | Un élément par alerte avec polygone. |
| alerte | `level` | `amarillo`, `naranja` ou `rojo`. |
| alerte | `phenomenon` / `phenomenon_name` | Code de deux lettres (`CO`, `TO`, `VI`… ; ceux de l'AEMET, aussi pour MeteoAlarm) et son nom en espagnol. |
| alerte | `area` / `zone` | Nom et code de la zone. |
| alerte | `coastal` | `true` pour les zones côtières. |
| alerte | `onset` / `expires` | ISO 8601 avec décalage. |
| alerte | `source` / `country` | `AEMET` ou `MeteoAlarm`, et le code ISO du pays. |
| géométrie | `MultiPolygon` | Coordonnées `[lon, lat]`. |

La couverture de chaque zone n'est incluse que si sa source a répondu lors du dernier téléchargement. Les rectangles restent volontairement à l'intérieur du territoire : près d'une frontière, la réponse est « je ne peux pas le confirmer ».

Les zones côtières de l'AEMET ne couvrent que la mer : une ville côtière tombe souvent juste à l'extérieur. `meteo_alerts_at_point` considère comme concerné un point à moins de 5 km d'une zone côtière en alerte, et le précise dans la réponse.

## Prérequis

- Linux, macOS ou Windows, avec Python 3.9 ou ultérieur.
- Connexion internet pour télécharger les alertes (uniquement `www.aemet.es` et `feeds.meteoalarm.org`). Hors ligne, il répond avec les dernières données et indique leur heure.
- Une seule dépendance : `certifi`.

## Licence

GPL-3.0-or-later. Voir [LICENSE](LICENSE) et [THIRD_PARTY.md](THIRD_PARTY.md).

Données météo : © AEMET. Agencia Estatal de Meteorología (utilisation autorisée en citant l'AEMET comme auteur) et MeteoAlarm (EUMETNET), sous des conditions équivalentes à CC BY 4.0. Frontières et régions : Natural Earth, domaine public.
