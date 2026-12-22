# Projet-infrastrctures-et-syst-mes-logiciels : Bus Tracking

Application de visualisation et d'estimation des positions des bus d'Île-de-France à partir de données PRIM et GTFS.

## Installation

Python 3.10 minimum.

```bash
python -m pip install -r requirements.txt
```

**NB :** Un compte PRIM est nécessaire pour obtenir un **jeton API**. Ce jeton doit être renseigné dans un fichier .env à la racine du projet et ne doit jamais être publié sur GitHub.

## Sélection de la ligne de bus

Le projet, initialement développé pour le bus 4606, permet désormais de sélectionner d'autres lignes de bus présentes dans shapes.parquet.

- Pour récupérer les horaires d'une ligne :

```bash
python Horaires/requete_horaire.py N63
```

Lors de l'exploration des données, nous avons constaté que route_id est unique, contrairement à route_short_name. Par exemple, deux lignes
portent le numéro 702 mais appartiennent à des réseaux différents.

L'utilisateur renseigne donc le numéro du bus(route_short_name).
Si plusieurs lignes correspondent à ce numéro, il peut sélectionner la ligne souhaitée à partir de son opérateur et de son réseau.

Le route_id permet ensuite de récupérer le tracé correspondant, ainsi que de construire line_ref pour interroger l'API PRIM.

- Pour générer la carte interactive :

```bash
python Carte/carte.py
```

La carte utilise le dernier CSV disponible dans Horaires/.
Le tracé, la couleur, le centrage et le zoom sont adaptés automatiquementà la ligne présente dans ce fichier.

Si aucune prévision n'est disponible, aucun nouveau CSV n'est généré.

## Tests

- Pour exécuter les tests :

```bash
python -m pytest -q
```

Les tests vérifient notamment la sélection des lignes, la gestion des numéros identiques, la récupération des tracés et le traitement d'une réponse PRIM vide sans appel réel à l'API.