# Bus Tracking — Île-de-France

L’application affiche les positions estimées des bus, les prochains passages et un indicateur d’attente sur la ligne. Les positions sont estimées à partir des horaires théoriques et des prévisions de passage, sans mesure GPS.

## Les données utilisées

Sur la carte, chaque marqueur de bus représente une **course**, c’est-à-dire un trajet prévu sur une ligne, à un horaire donné, dans un sens donné. Deux départs du 4606 à dix minutes d’intervalle correspondent à deux courses différentes, même si les bus desservent les mêmes arrêts.

On utilise deux sources d’Île-de-France Mobilités qui donnent des informations complémentaires.

| Source | Ce qu’on y trouve | Comment on l’utilise |
| --- | --- | --- |
| **GTFS** (*General Transit Feed Specification*) | Les horaires théoriques, les jours de circulation, les arrêts dans l’ordre du parcours et les tracés. | On détermine les courses prévues pour la journée et le chemin de chacune. Ces fichiers sont stockés dans `gtfs/`. |
| **PRIM**, la plateforme de données d’Île-de-France Mobilités | Les heures de passage annoncées aux arrêts de la ligne au moment de la requête. Ces prévisions peuvent évoluer d’une collecte à la suivante. | On interroge l’API `requete-ligne` pour afficher les prochains passages et estimer l’avance ou le retard des courses. |

L’API utilisée ne fournit pas les coordonnées des véhicules. Par exemple, si PRIM annonce un passage à Moulon dans trois minutes, on sait quand le bus est attendu à cet arrêt. Il reste à déterminer où il se trouve entre-temps.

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

## Comment estime-t-on la position d’un bus ?

### Première approche et difficultés rencontrées

Dans la première version, on regroupait les passages PRIM par identifiant de course (`journey_id`), puis on les classait par heure. On cherchait un arrêt déjà passé et un arrêt à venir pour encadrer l’heure de la collecte. Si la moitié du temps entre les deux passages s’était écoulée, on plaçait le bus à mi-chemin sur le tracé.

Cette méthode fonctionnait quand les deux passages étaient disponibles et proches sur le parcours. En testant plusieurs lignes, on a rencontré deux difficultés.

- **Au démarrage**, PRIM pouvait ne renvoyer que des passages futurs. Sans horaire pour l’arrêt précédent, le calcul ne donnait aucune position, même si la course avait probablement commencé. Le même problème pouvait faire disparaître un marqueur à l’actualisation suivante.
- **Deux arrêts qui se suivent dans la réponse peuvent être très éloignés sur la ligne.** Sur le 91, on a essayé de garder en mémoire les passages des collectes précédentes. Le 29 décembre 2026, le calcul donnait ainsi 6 min 12 s entre Gare du Nord et Montparnasse – Rue du Départ, alors que le GTFS prévoyait une heure et 25 arrêts intermédiaires. La vitesse calculée restait sous le seuil de 100 km/h. Le contrôle de vitesse seul ne détectait donc pas cette erreur.

On a conservé le principe de l’interpolation. Ce qui change, c’est **la façon de choisir les deux arrêts entre lesquels placer le bus**. On part du parcours complet prévu dans le GTFS et on utilise PRIM pour ajuster ses horaires.

### Méthode retenue

1. **Retrouver le parcours.** On sélectionne les courses qui circulent à la date de la collecte, en tenant compte des exceptions du calendrier. Après minuit, on inclut aussi les courses de la veille encore en service. Pour chaque course, on connaît ainsi le terminus et l’ordre des arrêts.
2. **Associer les prévisions à une course.** On cherche les passages prévus au même quai, sur la même ligne et vers le même terminus. Sur le réseau Paris-Saclay, on peut aussi comparer les numéros de course. Par exemple, `526RDSACLAY:VehicleJourney::12644327:LOC` dans PRIM correspond à `IDFM:RDSACLAY:12644327` dans le GTFS. Pour les autres formats, on retient l’horaire le plus proche. Si deux horaires sont presque aussi proches de la prévision, on ne l’utilise pas. Dans les deux cas, on exclut les passages à plus de cinq minutes de l’horaire prévu.
3. **Estimer le décalage.** Pour chaque passage associé, on soustrait l’heure théorique de l’heure annoncée. On calcule la médiane de ces écarts et on retire les valeurs qui s’en éloignent de plus de 90 secondes. S’il reste au moins deux passages cohérents, on utilise la médiane de leurs écarts pour ajuster l’horaire de la course. Une prévision isolée a ainsi moins d’influence sur le résultat.
4. **Placer le bus sur la carte.** On cherche les deux arrêts consécutifs du parcours dont les horaires ajustés encadrent l’heure de collecte. On suppose que la vitesse est constante sur ce court segment. La fraction du temps écoulé donne alors la fraction de la distance parcourue.

### Exemple sur le 4606 vers Massy

Prenons une collecte à **17 h 26 min 30 s**. Les horaires théoriques ci-dessous viennent du parcours du 4606. Les prévisions PRIM sont fictives pour simplifier le calcul.

| Arrêt dans l’ordre du trajet | Horaire GTFS | Prévision PRIM | Écart |
| --- | --- | --- | --- |
| Hôpital Paris-Saclay | 17 h 21 | — | — |
| Place Marguerite Perey | 17 h 24 | 17 h 27 | +3 min |
| Ferme de la Vauve | 17 h 25 | 17 h 28 | +3 min |
| Polytechnique Lozère | 17 h 27 | 17 h 31 | +4 min |

Les trois passages annoncés sont encore à venir. L’ancienne méthode ne pouvait donc pas situer le bus à partir de cette seule collecte.

La médiane des trois écarts vaut **+3 minutes**. En appliquant ce retard à la course, on estime que le bus est passé à Hôpital Paris-Saclay à 17 h 24 et qu’il arrivera à Place Marguerite Perey à 17 h 27. À 17 h 26 min 30 s, il s’est écoulé 2 min 30 s sur les 3 minutes prévues entre les deux arrêts. On place donc le marqueur à **environ 83 % du trajet** entre ces arrêts, dès la première collecte.

### D’une actualisation à l’autre

Quand PRIM révise ses prévisions, on évite de faire reculer le marqueur et on limite sa progression entre deux collectes. Si une course manque temporairement de prévisions exploitables, on peut continuer à la faire avancer avec le dernier décalage connu pendant 90 secondes au maximum. Si la collecte de toute la ligne est vide, l’application affiche un message d’indisponibilité.

Le calcul se trouve dans [Position/suivi_gtfs.py](Position/suivi_gtfs.py). La projection sur le tracé est faite dans [Position/trace.py](Position/trace.py).

## Limites

Il arrive que les identifiants des courses soient différents dans PRIM et dans le GTFS. On peut alors associer à une même course des prévisions qui concernent en réalité deux bus différents, surtout quand les bus se suivent de près. Le nombre de bus affichés sur la carte ne correspond donc pas forcément au nombre réel de bus en circulation.

On attend la confirmation de chaque publication Kafka avant de lire et d'enregistrer les données. En cas de panne, les messages manqués ne sont pas automatiquement récupérés.

Pour estimer la position d'un bus entre deux arrêts, on utilise le tracé GTFS lorsque c'est possible, et une interpolation en ligne droite sinon. Les erreurs dans les prévisions, les arrêts manquants ou les portions communes à plusieurs parcours peuvent affecter la qualité de l'estimation.

Les horaires théoriques ne sont pas valables indéfiniment. Si l'indicateur de trafic reste inconnu, il faut vérifier les dates de service dans `calendar.txt` et `calendar_dates.txt`. Pour mettre à jour le GTFS, il faut remplacer les fichiers associés ensemble puis redémarrer Streamlit.

## Vérification

```sh
python -m pytest -q
```

Les tests automatiques fonctionnent sans jeton ni broker. Ils couvrent notamment les lignes homonymes, les tracés, les horaires de nuit, l’indicateur, le stockage, le filtrage et les messages inattendus.
*Remarque* : En complément des 57 tests automatiques, on a comparé les deux méthodes d'estimation sur 442 collectes PRIM réelles concernant sept lignes (4606, 38, 91, 179, 393, N14 et N63). Sur ces données, on est passé de 2 185 à 4 266 positions estimées. En heure de pointe, on n'a observé aucun recul ni déplacement entre deux positions successives d'une même course à plus de 100 km/h à vol d'oiseau. Ces résultats permettent d'évaluer la disponibilité et la cohérence des estimations, mais pas leur précision géographique, puisqu'on ne dispose pas des positions GPS réelles.

Pour vérifier le flux réel après installation : Ouvrir deux onglets sur deux lignes différentes en service. Vérifier que les fichiers Parquet apparaissent, que les heures de collecte avancent, que les destinations correspondent à chaque ligne et que le nombre de bus listés suit le filtre. Un message d’indisponibilité doit apparaître si Kafka est stoppé et qu’on force une actualisation.

Pour diagnostiquer PRIM seul, `python Horaires/requete_horaire.py N63` écrit un CSV dans `Horaires/` si des données existent. L’interface ne relit pas ces CSV.
