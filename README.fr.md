🇪🇸 [Español](README.md) · 🇬🇧 [English](README.en.md) · 🇫🇷 [Français](README.fr.md) · 🇮🇹 [Italiano](README.it.md)

# mcp-meteo

Serveur MCP avec les alertes météo officielles de l'[AEMET](https://www.aemet.es) (Espagne) pour l'IA locale de KASAII.

## Ce qu'il fait

- Télécharge toutes les 15 minutes les alertes jaunes, orange et rouges de l'AEMET et les garde sur l'ordinateur.
- Le modèle peut demander quelles alertes concernent une zone (« y a-t-il des alertes à Alicante ? ») ou des coordonnées (« y a-t-il une alerte là où je suis ? »).
- Si les données sont anciennes ou s'il n'y a pas de connexion, il le dit. **Il ne répond jamais « aucune alerte » sans données récentes.**
- Laisse les alertes et leurs polygones dans un fichier GeoJSON local, pour que Cartes ou un autre serveur les dessine ou les croise avec des itinéraires.
- Sans clé d'API ni inscription : il utilise les canaux RSS publics de l'AEMET.

## Captures

![Panneau des alertes (données d'exemple)](assets/screenshot-1.png)
![Choix des zones, thème sombre](assets/screenshot-2.png)

Les captures utilisent des données d'exemple.

## Installation depuis la boutique de KASAII

Ouvrez la boutique de KASAII, cherchez **Météo** et appuyez sur « Installer ». KASAII le démarre tout seul et il n'y a rien à configurer.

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

Aucune n'est nécessaire. Par défaut, il télécharge les alertes de toute l'Espagne. Dans le panneau (onglet Météo de KASAII), vous pouvez :

- **Zones :** limiter les alertes à une ou plusieurs communautés autonomes.
- **Réglages :** la fréquence de téléchargement, le délai après lequel les données sont périmées, le nombre d'heures prévues et la taille de page des réponses.

Le jeton d'accès se trouve dans `mcp-meteo.env`, dans le dossier du serveur. Il est créé automatiquement et conservé lors d'une réinstallation.

## Outils

| Outil | Entrée | Renvoie |
| --- | --- | --- |
| `meteo_alerts` | `area?`, `min_level?` (`yellow`, `orange`, `red`), `hours?`, `page?` | Alertes en cours ou à venir correspondant aux filtres |
| `meteo_alerts_at_point` | `lat`, `lon`, `hours?` | Alertes dont la zone officielle contient ce point |
| `meteo_update` | — | Télécharge les alertes maintenant |

Chaque réponse commence par l'heure des données et se termine en citant l'AEMET. Exemple :

```text
Données de l'AEMET du 23/12 22:59.
Alertes : 1

ORANGE · Pluies · Litoral sur de Alicante
Du 23/12 21:59 au 24/12 04:59 · en cours
One-hour accumulated precipitation: 40 mm · probabilité 40%-70%

Source : AEMET
```

L'AEMET publie ses textes en espagnol et en anglais : en français et en italien, le détail de l'alerte s'affiche en anglais.

### Couche pour Cartes

Chaque téléchargement réécrit `data/avisos.geojson` (écriture atomique). C'est une `FeatureCollection` avec un `MultiPolygon` par alerte, en coordonnées `[lon, lat]` (WGS 84). Chaque alerte comporte `level` (`amarillo`, `naranja`, `rojo`), `level_rank` (1 à 3), `phenomenon`, `area`, `onset`, `expires`, `headline` et les textes en espagnol et en anglais. La collection indique l'heure du téléchargement dans `updated`.

Un autre serveur peut la lire de deux façons :

- depuis le fichier, `~/IA/MCP/meteo/data/avisos.geojson` ;
- par HTTP, à l'adresse `geojson_url` de `mcp.json` (depuis cet ordinateur uniquement).

## Prérequis

- Linux, macOS ou Windows, avec Python 3.9 ou ultérieur.
- Connexion internet pour télécharger les alertes (uniquement `www.aemet.es`). Hors ligne, il répond avec les dernières données et indique leur heure.
- Une seule dépendance : `certifi`.

## Licence

GPL-3.0-or-later. Voir [LICENSE](LICENSE) et [THIRD_PARTY.md](THIRD_PARTY.md).

Données météo : © AEMET. Agencia Estatal de Meteorología. Utilisation autorisée en citant l'AEMET comme auteur.
