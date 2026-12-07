# Smart Bins — Collecte intelligente des déchets (Casablanca)

Plateforme de supervision et d'optimisation des tournées de collecte des déchets ménagers pour la ville de **Casablanca**, basée sur le réseau routier réel **OpenStreetMap**, les données démographiques officielles du **RGPH 2024 (HCP)**, les **4 lots de gestion déléguée**, les dépôts réels des opérateurs, la **décharge contrôlée de Médiouna** et le solveur **Google OR-Tools**.

Pour la démonstration, les 600 poubelles sont simulées par des capteurs virtuels envoyant des mesures de distance ultrasonique toutes les heures simulées (`1 seconde = 1 heure`). L'API reste directement compatible avec de vrais capteurs **ESP32 + HC-SR04** via `POST /api/reading`.

---

## Fonctionnalités principales

- **Réseau routier réel de Casablanca (OpenStreetMap)** : `38 715` intersections et `102 648` segments carrossables couvrant les 16 arrondissements jusqu'au corridor sud de Médiouna (`roads_casablanca.graphml`).
- **Calibration démographique RGPH 2024 (HCP)** : répartition des **600 bacs (660 L)** proportionnelle à la population légale de chacun des **16 arrondissements** (`3 215 935` habitants au total), avec vitesse de remplissage pondérée par la densité réelle (`hab/km²`).
- **Classification urbaine via POI OpenStreetMap** : identification des zones `market` (`65` souks/marchés OSM), `commercial` (`1 858` commerces, supermarchés, cafés et restaurants OSM) et `residential`.
- **Contraintes poids lourds (26 t) & trafic horaire** : pénalisation (`×5`) des ruelles étroites (`living_street`, `narrow=yes`, `width < 3,5 m`), vitesses par type de voie (`maxspeed` / `highway`) et multiplicateur de congestion selon l'heure de la journée.
- **Routage multi-dépôts + vidage à Médiouna (`OR-Tools`)** :
  - Trajet complet **`Dépôt → Poubelles → Décharge contrôlée de Médiouna → Dépôt`** (activable/désactivable dans l'interface).
  - Optimisation par **temps de parcours** sous contraintes de capacité (`40 000 L` par camion) et de **durée maximale de shift (`8 h`)**, incluant `90 s` par bac et `15 min` de pesée/déchargement à Médiouna.
  - Choix de flotte jusqu'à **160 bennes-tasseuses** (volume réel des bennes-tasseuses des marchés de gestion déléguée de Casablanca) ou calcul automatique du nombre idéal (`Auto`).
- **Découpage par lots de gestion déléguée** : filtrage et comparaison sur toute la ville ou sur chacun des **4 lots** de Casablanca (supervisés par Casa Baïa).
- **Persistance SQLite & prédiction hebdomadaire** : sauvegarde en base `smart_bins.db` (mode WAL) et apprentissage incrémental des profils horaires par bac sur un cycle de `168 h` (semaine) pour prédire les débordements à `24 h`, même juste après un vidage.

---

## Données réelles intégrées pour Casablanca

### 1. Démographie & répartition des bacs (RGPH 2024 — HCP)

| Arrondissement | Préfecture | Population (RGPH 2024) | Superficie (km²) | Densité (hab/km²) | Bacs simulés |
|---|---|---:|---:|---:|---:|
| Sidi Moumen | Sidi Bernoussi | 551 443 | 25,73 | 21 432 | 103 |
| Hay Hassani | Hay Hassani | 537 509 | 40,65 | 13 223 | 100 |
| Aïn Chock | Aïn Chock | 374 707 | 39,38 | 9 515 | 70 |
| Moulay Rachid | Moulay Rachid | 245 139 | 7,08 | 34 624 | 46 |
| Sidi Othmane | Moulay Rachid | 211 894 | 6,25 | 33 903 | 40 |
| Aïn Sebaâ | Aïn Sebaâ - Hay Mohammadi | 155 828 | 15,54 | 10 028 | 29 |
| Sidi Bernoussi | Sidi Bernoussi | 154 919 | 12,61 | 12 285 | 29 |
| El Maârif | Casa-Anfa | 139 669 | 12,38 | 11 282 | 26 |
| Sidi Belyout | Casa-Anfa | 138 294 | 10,22 | 13 532 | 26 |
| Al Fida | Al Fida - Mers Sultan | 125 933 | 3,79 | 33 228 | 23 |
| Ben M'sick | Ben M'sik | 105 612 | 3,11 | 33 959 | 20 |
| Assoukhour Assawda (Roches Noires) | Aïn Sebaâ - Hay Mohammadi | 104 775 | 7,35 | 14 255 | 20 |
| Hay Mohammadi | Aïn Sebaâ - Hay Mohammadi | 104 232 | 4,15 | 25 116 | 19 |
| Sbata | Ben M'sik | 101 640 | 7,16 | 14 196 | 19 |
| Mers Sultan | Al Fida - Mers Sultan | 98 139 | 3,69 | 26 596 | 18 |
| Anfa | Casa-Anfa | 66 202 | 16,89 | 3 920 | 12 |
| **Total Commune de Casablanca** | | **3 215 935** | **215,96** | | **600** |

Ratio urbain configuré : `0,85 kg/habitant/jour` (`WASTE_KG_PER_CAPITA_DAY`, dans la fourchette urbaine `0,80–1,0 kg/hab/j`).

### 2. Dépôts réels & décharge contrôlée

| Site | Rôle / Opérateur | Adresse | Coordonnées GPS |
|---|---|---|---|
| **Casa Baïa — Centre-Ville** | Régulation (SDL) | 14 Avenue Mers Sultan, Casablanca | `33.58963, -7.61929` |
| **Casa Anfa** | Averda Maroc | 1 Rue des Plateformes, Casa Anfa | `33.55969, -7.65319` |
| **Boulevard Anoual** | Base Centre-Est (Averda) | 213 Boulevard Anoual, Sidi Othmane | `33.56577, -7.56749` |
| **SOS NDD — Sidi Moumen** | Base Est (SOS NDD) | Lotissement Al Azhar, Sidi Moumen | `33.60173, -7.49102` |
| **Zone Industrielle Oukacha** | Pôle Nord-Est | Route de Zenata, Oukacha, Aïn Sebaâ | `33.61575, -7.55192` |
| **Décharge contrôlée / CEV de Médiouna** | Enfouissement / vidage final | RR315, El Majjatia Ouled Taleb, Médiouna | `33.47857, -7.54080` |

### 3. Lots de gestion déléguée

- **Lot 1 (Arma)** : Anfa, El Maârif, Sidi Belyout, Al Fida, Mers Sultan
- **Lot 2 (Arma)** : Hay Hassani, Aïn Chock
- **Lot 3 (Ben M'sik / Moulay Rachid)** : Ben M'sick, Sbata, Moulay Rachid, Sidi Othmane
- **Lot 4 (SOS NDD)** : Aïn Sebaâ, Hay Mohammadi, Assoukhour Assawda (Roches Noires), Sidi Bernoussi, Sidi Moumen

---

## Architecture du projet

| Fichier | Rôle |
|---|---|
| `config.py` | Paramètres globaux : géométrie des bacs (`660 L`), seuils (`70 %`, horizon `24 h`), camion (`Ford Trucks 1833`, `65 L/100 km`, `40 000 L`), `160` camions max, dépôts, décharge de Médiouna, 4 lots et contraintes de shift (`8 h`). |
| `roads.py` | Chargement de `roads_casablanca.graphml`, plus courts chemins pondérés par temps de parcours (`heapq`), pénalité voies étroites, trafic horaire, placement RGPH 2024 dans `casablanca_arrondissements.geojson`. |
| `bin_model.py` | Simulation des poubelles (`FakeBin`), bruit capteur ultrasonique (`HC-SR04`), classification via `casablanca_pois.json` (`market`, `commercial`, `residential`), cycles horaire et hebdomadaire. |
| `routing.py` | Prédiction à 24 h (pente récente + profil SQLite), solveur VRP multi-dépôts Google OR-Tools (capacité + durée de shift + passage Médiouna), calcul carburant/coût en MAD. |
| `db.py` | Persistance SQLite WAL (`smart_bins.db`) : état des bacs, mesures historiques et apprentissage incrémental par heure de la semaine (`0..167`). |
| `server.py` | API REST Flask, pré-calcul asynchrone des distances en arrière-plan et interface web sur le port `5000`. |
| `simulator.py` | Simulateur urbain temps réel envoyant les mesures groupées des 600 bacs (`POST /api/readings`), avec `2 %` de perte réseau et 4 capteurs hors ligne après 48 h (`{7, 142, 305, 488}`). |
| `templates/index.html` | Tableau de bord cartographique Leaflet (Canvas), contours des 16 arrondissements, sélecteurs Lot / Dépôt / Flotte / Médiouna, et statistiques RGPH 2024. |
| `compare.py` | Script autonome comparant sur 14 jours simulés : collecte systématique vs seuil `70 %` vs seuil + prédiction. |
| `casablanca_arrondissements.geojson` | Polygones OpenStreetMap et populations RGPH 2024 des 16 arrondissements. |
| `casablanca_pois.json` | Points d'intérêt OpenStreetMap de Casablanca (`65` marchés, `1 858` commerces/cafés/restaurants). |

---

## Installation & Lancement (Windows / Linux / macOS)

### 1. Prérequis et installation

Python **3.11 ou 3.12** recommandé (pour les wheels précompilés d'`ortools` et `osmnx`).

```bash
python -m venv .venv
# Windows PowerShell :
.\.venv\Scripts\Activate.ps1
# Linux / macOS :
# source .venv/bin/activate

pip install -r requirements.txt
```

> Le graphe routier `roads_casablanca.graphml` est déjà inclus dans le dépôt ; aucune connexion internet n'est requise pour le routage (seules les tuiles de fond de carte Leaflet utilisent OpenStreetMap dans le navigateur).

### 2. Démarrer la plateforme

**Terminal 1** — démarrer le serveur web :
```bash
python server.py
```

**Terminal 2** — démarrer le simulateur urbain :
```bash
python simulator.py
```

Ouvrir **http://127.0.0.1:5000** dans un navigateur.

### 3. Utilisation de l'interface

- **Lot de gestion déléguée** : analyser toute la ville ou isoler un des 4 lots (Arma / SOS NDD / Ben M'sik-Moulay Rachid).
- **Dépôt des camions** : basculer entre le mode **multi-dépôts** (*Tous les dépôts selon lot*) et un dépôt réel unique.
- **Passage décharge de Médiouna** : inclure ou exclure le trajet de vidage final `Collecte → Médiouna → Dépôt`.
- **Nombre de camions** : laisser **Auto (ideal)** déterminer le minimum optimal ou tester manuellement de `1` à `160` camions.
- **1. Calculer le meilleur trajet** : met l'horloge en pause, calcule les tournées optimales et compare kilomètres, litres de gasoil, coût en MAD et durée maximale de tournée par rapport à une collecte quotidienne de tous les bacs.
- **2. Envoyer les camions (vider)** : vide les bacs collectés sur la carte et met à jour la base SQLite.

---

## API REST & Intégration matérielle (ESP32)

Un capteur réel **ESP32 + ultrason** peut envoyer directement ses mesures sur le même serveur (en remplaçant `host="127.0.0.1"` par `host="0.0.0.0"` dans `server.py`) :

```http
POST http://<PC-IP>:5000/api/reading
Content-Type: application/json

{"bin_id": 61, "lat": 33.58, "lon": -7.62, "distance_cm": 25.0, "hour": 30}
```

Endpoints disponibles :
- `POST /api/reading` et `POST /api/readings` : réception d'une mesure unitaire ou d'un lot de mesures.
- `GET /api/bins` : état temps réel des poubelles, dépôts et décharge de Médiouna.
- `GET /api/arrondissements` : GeoJSON des 16 arrondissements et statistiques RGPH 2024 en direct.
- `GET /api/truck` : caractéristiques du véhicule, choix de flotte (`1..160`), dépôts, lots et statistiques SQLite.
- `POST /api/route` : calcul des tournées optimales selon `lot`, `depot`, `num_trucks`, `include_landfill`, `fuel_price`.
- `POST /api/collect`, `GET /api/emptied`, `GET /api/control`, `POST /api/pause`, `POST /api/reset` : pilotage des tournées et de l'horloge simulée.

---

## Benchmark comparatif (14 jours)

Exécuter l'évaluation hors-ligne sur 14 jours simulés :

```bash
python compare.py
```

Compare trois stratégies sur le réseau routier réel :
1. **Ancienne méthode** : passage quotidien sur toutes les poubelles.
2. **Seuil uniquement (`>= 70 %`)** : réduit les kilomètres mais augmente les débordements sur les bacs à remplissage rapide.
3. **Collecte intelligente (`>= 70 %` + prédiction 24 h)** : évite les passages à vide tout en prévenant la majorité des débordements.

---

## Limites actuelles

- **Vitesses et trafic** : les vitesses par axe s'appuient sur les tags OSM (`highway`, `maxspeed`) et un modèle horaire statique, sans flux trafic temps réel externe.
- **Consommation carburant** : estimée proportionnellement aux kilomètres (`65 L/100 km` pour un Ford Trucks 1833 benne tasseuse 16 m³) ; la consommation à l'arrêt lors du compactage et les coûts salariaux ne sont pas inclus.
- **Données capteurs** : les niveaux sont générés par simulation calibrée sur le RGPH 2024 et les POI OSM en l'absence de télémétrie IoT réelle raccordée.
