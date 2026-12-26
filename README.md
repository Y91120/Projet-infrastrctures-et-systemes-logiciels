# Bus Tracking — Île-de-France

L’application estime et affiche la position d’un bus à partir des horaires prévisionnels de PRIM et des tracés GTFS d’Île-de-France. Apache Kafka transmet les collectes à la carte interactive et au stockage Parquet.

## Architecture

```text
API PRIM
    ↓
Producteur Kafka
    ↓
Topic Kafka (bus-horaires)
    ↓
Consommateur Kafka
    ├── Stockage Parquet
    └── Estimation de la position
              ↓
         Carte Folium
```

Le producteur interroge PRIM toutes les 30 secondes et publie chaque collecte non vide dans un message JSON. Le consommateur utilise les mêmes données pour enregistrer les prévisions et générer la carte.

## Installation

### Prérequis

- Python 3.10 ou supérieur
- Docker et Docker Compose
- Un compte PRIM avec un jeton API donnant accès à `requete-ligne`

### Installation des dépendances

Exécuter les commandes depuis la racine du dépôt.

```bash
python -m pip install -r requirements.txt
```

### Configuration

Copier [`.env.example`](.env.example) dans un fichier `.env` à la racine du dépôt et y renseigner le jeton PRIM.

```dotenv
PRIM_API_KEY="votre_jeton"
```

## Utilisation

### 1. Démarrer Kafka

```bash
docker compose up -d --wait
```

### 2. Sélectionner une ligne

Modifier la variable `LIGNE` dans [`main.py`](main.py). La ligne 4606 est sélectionnée par défaut.

```python
LIGNE = 4606
```

Un même numéro commercial (`route_short_name`) peut désigner plusieurs lignes. C’est le cas de la ligne 702. Pour choisir le réseau souhaité, utiliser l’identifiant GTFS unique (`route_id`) de la ligne.

```python
LIGNE = "IDFM:C01426"
```

### 3. Lancer l’application

```bash
python main.py
```

Le producteur et le consommateur Kafka démarrent simultanément.

### 4. Visualiser le bus

Après la première collecte non vide, ouvrir le fichier `carte.html` à la racine du dépôt dans un navigateur. La page se recharge automatiquement toutes les 30 secondes.

La carte affiche le tracé de la ligne, les arrêts et la position estimée d’un bus. Cliquer sur un arrêt pour consulter les trois prochains passages disponibles.

L’application estime la position du bus par interpolation temporelle entre deux arrêts consécutifs. Elle suit le tracé GTFS lorsque celui-ci est exploitable. **La position affichée est une estimation, sans mesure GPS.** Si aucune course n’est en cours, la carte peut afficher une simulation à mi-parcours, signalée dans la légende.

### 5. Arrêter l’application

Interrompre le programme avec `Ctrl+C`, puis arrêter Kafka.

```bash
docker compose stop
```

## Stockage des données

Le consommateur enregistre chaque collecte non vide dans un fichier Parquet horodaté sous `data/horaires/`. Ces fichiers permettent de conserver un historique des prévisions.

## Collecte ponctuelle sans Kafka

Pour récupérer les horaires d’une ligne une seule fois, exécuter la commande suivante avec le numéro de ligne souhaité.

```bash
python Horaires/requete_horaire.py N63
```

Si des prévisions sont disponibles, le script crée un fichier CSV dans `Horaires/`.

## Tests

```bash
python -m pytest -q
```

Les tests couvrent la sélection des lignes, les numéros identiques, les tracés GTFS, l’estimation des positions, le traitement des collectes, le stockage Parquet et la génération de la carte. Ils fonctionnent sans connexion à PRIM ni broker Kafka actif.
