# Bus Tracking — Île-de-France

L’application affiche les positions estimées des bus, les prochains passages et un indicateur d’attente sur la ligne. Les positions sont calculées à partir des prévisions PRIM. Elles ne proviennent pas de balises GPS.

## Installation

Utiliser Python 3.10 à 3.12, Docker avec Compose et un jeton PRIM autorisé pour `requete-ligne`. Depuis la racine du dépôt sous PowerShell, exécuter les commandes suivantes.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Sous Linux ou macOS, activer l’environnement avec `source .venv/bin/activate` et copier `.env.example` dans `.env` si nécessaire. Renseigner `PRIM_API_KEY` dans ce fichier local. Ne jamais le publier.

## Suivi dans Streamlit

```sh
docker compose up -d --wait
python -m streamlit run interface/app.py
```

Ouvrir http://localhost:8501 et saisir un numéro, par exemple 4606 ou N63. Pour le 702, sélectionner aussi le réseau. Choisir ensuite une direction ou un arrêt. Cliquer sur un bus pour connaître sa destination et sa progression. Le compteur, la carte et la liste utilisent les mêmes positions. Le filtre de direction laisse l’indicateur de trafic global.

L’écran s’actualise toutes les 30 secondes tant que la page est active. Les sessions qui suivent la même ligne partagent la collecte pendant 25 secondes. Le bouton Actualiser force une nouvelle requête. Chaque session construit sa carte en mémoire.

## Suivi sans Streamlit

```sh
docker compose up -d --wait
python main.py 4606
```

Ouvrir `carte.html` dans un navigateur. Le programme réécrit ce fichier à chaque tour puis attend 30 secondes. Lancer une seule instance de ce mode par dossier. Sans argument, le terminal demande la ligne. Pour lever une ambiguïté, utiliser par exemple `python main.py IDFM:C01426`.

Les deux modes sont autonomes. Pour arrêter le suivi, utiliser Ctrl+C puis `docker compose stop`. Si le port 19092 est déjà utilisé, vérifier si Kafka tourne dans une autre copie du projet. Pour utiliser un broker externe, définir la variable d’environnement `KAFKA_BOOTSTRAP_SERVERS` avant le lancement.

## Du message à la carte

1. Le producteur appelle PRIM pour la ligne choisie et publie chaque collecte non vide en JSON sur `bus-horaires`, avec la référence de ligne comme clé.
2. Kafka confirme la partition et la position du message (offset). Le consommateur lit précisément ce message et vérifie la ligne avant de l’enregistrer en Parquet dans `data/horaires/`. Deux lignes suivies en parallèle peuvent donc partager le topic.
3. Le calcul utilise l’heure de collecte à Paris. Les bus sans position estimable restent absents de la carte. Les horaires à venir peuvent rester visibles. Une collecte vide ne déclenche aucune simulation.
4. Streamlit compare l’attente annoncée à l’attente théorique. Le module Trafic utilise les courses GTFS pour prolonger les annonces partielles. Un écart supérieur à deux minutes à un arrêt peut déclencher une alerte. Cette mesure ne donne pas le retard individuel de chaque véhicule.

### Limites

La lecture Kafka attend la confirmation de chaque publication. Ce mode ne rattrape pas automatiquement les messages manqués après une panne. Les archives locales sont produites au moment de la lecture.

L’estimation actuelle interpole entre deux arrêts, le long du tracé GTFS quand il est exploitable et en ligne droite sinon. Des branches communes, des horaires incohérents ou des arrêts manquants peuvent fausser cette estimation. Les horaires théoriques du dossier `gtfs/` ont une validité limitée. Vérifier `calendar.txt` et `calendar_dates.txt` si le trafic reste inconnu. Lors d’une mise à jour des données, remplacer les fichiers associés ensemble puis redémarrer Streamlit.

## Vérification

```sh
python -m pytest -q
```

Les tests automatiques fonctionnent sans jeton ni broker. Ils couvrent notamment les lignes homonymes, les tracés, les horaires de nuit, l’indicateur, le stockage, le filtrage et les messages inattendus.

Pour vérifier le flux réel après installation, ouvrir deux onglets sur deux lignes différentes en service. Vérifier que les fichiers Parquet apparaissent, que les heures de collecte avancent, que les destinations correspondent à chaque ligne et que le nombre de bus listés suit le filtre. Un message d’indisponibilité doit apparaître si Kafka est stoppé et qu’on force une actualisation.

Pour diagnostiquer PRIM seul, `python Horaires/requete_horaire.py N63` écrit un CSV dans `Horaires/` si des données existent. L’interface ne relit pas ces CSV.
