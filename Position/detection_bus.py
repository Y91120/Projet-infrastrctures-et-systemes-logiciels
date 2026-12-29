"""Nouvelle méthode pour suivre les bus : on les repère à partir du prochain passage à chaque arrêt.

On parcourt les arrêts dans l'ordre de la ligne et on note dans combien de temps arrive
le prochain bus. Ce délai augmente normalement d'un arrêt au suivant. S'il retombe, c'est
qu'un autre bus se trouve entre les deux.

    arrêt          A         B         C         D
    prochain bus   12 min    14 min    1 min     3 min
                                     ^ il y a un bus entre B et C

Les versions précédentes suivaient chaque course PRIM séparément. 
Comme PRIM retire les arrêts déjà passés et mélange parfois les identifiants de course, beaucoup de bus
disparaissaient ou apparaissaient entre différents reloads.
Sur le 4606 cela ne change pas grand chose, mais sur les bus parisiens par ex on arrive à repérer 
beaucoup plus de bus sur la map, et c'est plus fiable.

Les données de PRIM ne sont de toute façon pas totalement cohérentes dans le temps, 
on n'aura jamais une carte totalement cohérente, mais cette méthode semble mieux.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pandas as pd

from Position.position_bus import METHODE, METHODE_TRACE
from Position.trace import TraceLigne
from Trafic.trafic import services_actifs

GTFS = Path(__file__).resolve().parents[1] / "gtfs"
CHUTE_MIN = pd.Timedelta(seconds=60)    # en dessous de ça, on considère que c'est le même bus
TOLERANCE = pd.Timedelta(seconds=20)    # un passage à peine dépassé compte encore
PART_COMMUNE = 0.9                      # part des arrêts communs pour réunir 2 destinations (lorsque des bus sont limités)
SEGMENT_MIN = 30.0                      # le GTFS met parfois 2 arrêts à la même heure, on impose un minimum de 30 secondes


@lru_cache(maxsize=32)
def charger_courses(route_id: str, gtfs: Path = GTFS) -> pd.DataFrame:
    """Charge les courses théoriques d'une ligne avec les coordonnées de leurs arrêts.

    Le résultat est gardé en mémoire car la lecture du GTFS est longue.
    """
    courses = pd.read_csv(gtfs / "trips.txt", dtype=str,
                          usecols=["route_id", "service_id", "trip_id"])
    courses = courses[courses["route_id"] == route_id]
    passages = pd.read_parquet(
        gtfs / "stop_times.parquet",
        columns=["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"],
        filters=[("trip_id", "in", list(courses["trip_id"]))],
    )
    arrets = pd.read_csv(gtfs / "stops.txt", dtype={"stop_id": str},
                         usecols=["stop_id", "stop_name", "stop_lat", "stop_lon"])

    # Les heures sont converties en secondes, ce qui accepte "25:10:00" pour les bus de nuit.
    passages["arrivee"] = pd.to_timedelta(passages["arrival_time"]).dt.total_seconds()
    passages["depart"] = pd.to_timedelta(passages["departure_time"]).dt.total_seconds()
    passages = passages.merge(courses, on="trip_id").merge(arrets, on="stop_id")
    return passages.sort_values(["trip_id", "stop_sequence"])


def paires_annoncees(horaires: pd.DataFrame) -> list[tuple[str, str]]:
    """Paires d'arrêts qui se suivent dans les annonces d'une même course PRIM.

    Elles indiquent dans quel ordre la ligne est parcourue.
    """
    df = horaires.assign(
        passage=horaires["expected_arrival"].fillna(horaires["expected_departure"]),
        cle="IDFM:" + horaires["stop_id"].astype("string"),
    ).sort_values("passage")
    return [paire for _, course in df.groupby("journey_id")
            for paire in zip(course["cle"], course["cle"].iloc[1:])]


def choisir_parcours(courses: pd.DataFrame, annonces: set[str],
                     paires: list[tuple[str, str]], heure: pd.Timestamp) -> pd.DataFrame:
    """Choisit la course théorique qui sert de modèle pour l'ordre des arrêts.

    On prend celles qui ont le plus d'arrêts en commun avec les annonces PRIM, puis parmi
    elles celles qui les desservent dans le même ordre (pour ne pas confondre les deux sens).
    
    (En cas d'égalité, on prend celle qui part à l'heure la plus proche pour avoir des temps de
    trajet adaptés au moment de la journée)
    """
    communs = courses[courses["stop_id"].isin(annonces)].groupby("trip_id").size()
    if communs.empty:
        return courses.iloc[0:0]
    meilleures = communs[communs == communs.max()].index
    ordre = {}
    for trip, course in courses[courses["trip_id"].isin(meilleures)].groupby("trip_id"):
        rang = dict(zip(course["stop_id"], course["stop_sequence"]))
        ordre[trip] = sum(a in rang and b in rang and rang[a] < rang[b] for a, b in paires)
    meilleures = [trip for trip, score in ordre.items() if score == max(ordre.values())]
    departs = courses[courses["trip_id"].isin(meilleures)].groupby("trip_id")["depart"].min()
    maintenant = heure.hour * 3600 + heure.minute * 60 + heure.second
    ecart = (departs - maintenant) % 86400
    choix = ecart.where(ecart <= 43200, 86400 - ecart).idxmin()
    return courses[courses["trip_id"] == choix].reset_index(drop=True)


def passages_a_venir(horaires: pd.DataFrame, heure: pd.Timestamp) -> pd.DataFrame:
    """Garde les passages pas encore terminés, du plus proche au plus lointain."""
    limite = heure - TOLERANCE
    passage = horaires["expected_arrival"].fillna(horaires["expected_departure"])
    # Un bus à quai est arrivé mais pas reparti, donc on regarde son départ.
    passage = passage.where(passage >= limite, horaires["expected_departure"])
    # Le GTFS ajoute le préfixe IDFM.
    df = horaires.assign(passage=passage, cle="IDFM:" + horaires["stop_id"].astype("string"))
    return df[df["passage"] >= limite].sort_values("passage")


def prochains_par_arret(horaires: pd.DataFrame, heure: pd.Timestamp) -> dict[str, pd.Timestamp]:
    """Heure du prochain bus annoncé à chaque arrêt."""
    return passages_a_venir(horaires, heure).groupby("cle")["passage"].min().to_dict()


def regrouper_destinations(horaires: pd.DataFrame, courses: pd.DataFrame,
                           heure: pd.Timestamp) -> dict[str, str]:
    """Réunit les destinations d'un même sens qui suivent le même trajet.

    C'est le cas des bus qui sont limités à un arrêt intermédiaire et font demi-tour, sans 
    rejoindre un terminus. Cela arrive régulièrement sur les bus parisiens et de petite couronne.
    Parfois c'est prévu sur les horaires, mais parfois ce sont des adaptations en temps réel ordonnées 
    par le service de régulation. 
    
    Traités à part, ils créent de faux bus. Une destination en rejoint 
    une plus loin si au moins PART_COMMUNE de ses arrêts sont sur le parcours de celle-ci. 
    Pour les bus qui ont des vraies branches, cela reste séparé.

    Le résultat donne, pour chaque destination, le nom du groupe auquel elle appartient.
    """
    groupes = {nom: nom for nom in horaires["destination_name"].dropna().unique()}
    sens = horaires["direction"].fillna(horaires["destination_name"])
    for _, du_sens in horaires.groupby(sens):
        # Les destinations qui ont le plus d'arrêts passent en premier.
        noms = du_sens.groupby("destination_name")["stop_id"].nunique() \
            .sort_values(ascending=False).index
        parcours = {}    # arrêts du parcours de chaque groupe déjà créé.
        for nom in noms:
            annonces = du_sens[du_sens["destination_name"] == nom]
            arrets = set(prochains_par_arret(annonces, heure))
            for chef, arrets_chef in parcours.items():
                if arrets and len(arrets & arrets_chef) / len(arrets) >= PART_COMMUNE:
                    groupes[nom] = chef
                    break
            else:
                modele = choisir_parcours(courses, arrets, paires_annoncees(annonces), heure)
                parcours[nom] = set(modele["stop_id"])
    return groupes


def placer_bus(parcours: pd.DataFrame, i: int, j: int, restant: float,
               trace: TraceLigne | None) -> dict:
    """Place un bus qui arrivera dans 'restant' secondes à l'arrêt numéro i.

    On remonte la ligne depuis cet arrêt en retirant les temps de trajet théoriques.
    Le bus ne peut pas être avant l'arrêt numéro j, qu'il a déjà dépassé.
    """
    k = i
    while True:
        a, b = parcours.iloc[k - 1], parcours.iloc[k]
        duree = max(b["arrivee"] - a["depart"], SEGMENT_MIN)
        if restant <= duree or k - 1 == j:
            break
        restant -= duree
        k -= 1

    alpha = min(max(1 - restant / duree, 0.0), 1.0)
    # Ligne droite par défaut, puis le long du tracé routier quand c'est possible.
    lat = a["stop_lat"] + alpha * (b["stop_lat"] - a["stop_lat"])
    lon = a["stop_lon"] + alpha * (b["stop_lon"] - a["stop_lon"])
    methode = METHODE
    if trace is not None:
        sur_trace = trace.point_entre((a["stop_lat"], a["stop_lon"]),
                                      (b["stop_lat"], b["stop_lon"]), alpha)
        if sur_trace is not None:
            (lat, lon), methode = sur_trace, METHODE_TRACE
    return {
        "latitude": float(lat), "longitude": float(lon),
        "previous_stop": a["stop_name"], "next_stop": b["stop_name"],
        "progress": float(alpha), "status": "estimated", "method": methode,
    }


def detecter_bus(horaires: pd.DataFrame, heure: pd.Timestamp, courses: pd.DataFrame,
                 trace: TraceLigne | None = None) -> list[dict]:
    """Renvoie la liste des bus repérés sur la ligne.

    Les deux sens et les branches sont traités à part. Les destinations qui partagent le même
    trajet sont traitées ensemble.
    """
    # Les courses du jour sont préférées, sinon on les garde toutes.
    du_jour = courses[courses["service_id"].isin(services_actifs(heure.normalize()))]
    if not du_jour.empty:
        courses = du_jour

    bus = []
    groupes = regrouper_destinations(horaires, courses, heure)
    for _, groupe in horaires.groupby(horaires["destination_name"].map(groupes)):
        a_venir = passages_a_venir(groupe, heure)
        prochains = a_venir.groupby("cle")["passage"].min().to_dict()
        # Destination du prochain bus à chaque arrêt, pour bien étiqueter les bus réunis.
        destinations = a_venir.drop_duplicates("cle").set_index("cle")["destination_name"]
        parcours = choisir_parcours(courses, set(prochains), paires_annoncees(groupe), heure)
        directions = groupe["direction"].dropna()

        precedent = None    # (numéro, heure) du dernier arrêt qui avait une annonce
        for i, arret in enumerate(parcours.itertuples()):
            passage = prochains.get(arret.stop_id)
            if passage is None:
                continue
            if precedent is not None and passage < precedent[1] - CHUTE_MIN:
                restant = (passage - heure).total_seconds()
                pos = placer_bus(parcours, i, precedent[0], max(restant, 0.0), trace)
                if restant <= 0:
                    pos.update(status="at_stop", previous_stop=arret.stop_name,
                               next_stop=arret.stop_name, progress=0.0,
                               latitude=float(arret.stop_lat), longitude=float(arret.stop_lon))
                pos.update(destination=destinations[arret.stop_id], line_name=str(groupe["line_name"].iloc[0]),
                           direction=directions.iloc[0] if not directions.empty else None)
                bus.append(pos)
            precedent = (i, passage)
    return bus
