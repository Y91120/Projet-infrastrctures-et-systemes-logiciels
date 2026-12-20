import pandas as pd
import requests
import os
import argparse
from pathlib import Path
from dotenv import load_dotenv


def identifier_ligne(identifiant: str) -> tuple[str, str]:
    """
    Retourne line_ref et line_name à partir de l'identifiant de la ligne.
    Exemple : "C01567" -> ("STIF:Line::C01567:", "4606").
    """

    # On récupère le chemin du fichier (indépendamment du dossier d'exécution)
    chemin = Path(__file__).resolve().parent.parent / "gtfs" / "shapes.parquet"

    shapes = pd.read_parquet(
        chemin, columns=["route_id", "route_short_name"]
    )

    # On sélectionne la ligne par son id unique
    ligne = shapes[shapes["route_id"] == f"IDFM:{identifiant}"]

    # On vérifie que l'id correspond à une seule ligne
    if len(ligne) != 1:
        raise ValueError(f"Impossible d'identifier la ligne {identifiant}.")

    line_name = ligne["route_short_name"].iloc[0]

    if pd.isna(line_name):
        raise ValueError(f"Valeur manquante dans route_short_name pour la ligne {identifiant}.")

    # On construit la référence au format défini dans la documentation PRIM
    line_ref = f"STIF:Line::{identifiant}:"

    return line_ref, str(line_name)

def chercher_lignes(line_name: str) -> pd.DataFrame:
    """
    Recherche les lignes de bus à partir de route_short_name.
    Exemple : "4606".
    L'utilisateur de notre future interface graphique connaît généralement
    le numéro du bus, mais pas son identifiant technique.
    """

    chemin = Path(__file__).resolve().parent.parent / "gtfs" / "shapes.parquet"

    shapes = pd.read_parquet(
        chemin,
        columns=["route_id", "route_short_name", "route_type",
                 "operatorname", "networkname"]
    )

    # On sélectionne uniquement les bus ayant le route_short_name recherché.
    lignes = shapes[
        (shapes["route_short_name"].astype(str) == line_name)
        & (shapes["route_type"] == "Bus")
    ]

    return lignes.reset_index(drop=True)

def requete_prim_ligne(api_key: str, line_ref: str) -> dict:
    """
    Fait une requête à l'API d'IDFM :
    récupère les horaires en temps réel d'une ligne en particulier
    Retourne la réponse de l'API en JSON.
    """
    url = "https://prim.iledefrance-mobilites.fr/marketplace/requete-ligne"
    response = requests.get(
        url,
        headers={"apikey": api_key},
        params={"LineRef": line_ref},
        timeout=30
    )
    response.raise_for_status()
    return response.json()


def requete_prim_globale(api_key):
    """
    Fait une requête à l'API d'IDFM :
    récupère les horaires en temps réel de toutes les lignes de transport d'Ile de France
    Retourne la réponse de l'API en JSON.
    """
    url = (
        "https://prim.iledefrance-mobilites.fr/"
        "marketplace/estimated-timetable"
    )
    response = requests.get(
        url,
        headers={"apikey": api_key},
        params={"LineRef": "ALL"},
        timeout=60
    )
    response.raise_for_status()
    return response.json()


def add_stop_names(df, stops):
    """
    Ajoute les vrais noms des arrêts au df à l'aide du GTFS
    """
    stops_ref = stops.copy()
    stops_ref["stop_id_num"] = stops_ref["stop_id"].str.extract(r"^IDFM:(\d+)$", expand=False)
    stops_ref = (
        stops_ref[
            ["stop_id_num", "stop_name", "stop_lon", "stop_lat"]
        ]
        .dropna(subset=["stop_id_num"])
    )
    df = df.copy()
    df["stop_id"] = df["stop_ref"].str.extract(r"STIF:StopPoint:Q:(\d+):", expand=False)

    df_final = df.merge(stops_ref, left_on="stop_id", right_on="stop_id_num",
                        how="left", validate="many_to_one")
    df_final = df_final.drop(columns="stop_id_num")
    return df_final


def siri_to_df(data: dict, line_ref: str, line_name: str, collecte_at=None) -> pd.DataFrame:
    """
    Transforme une réponse JSON de l'API PRIM (format SIRI)
    en DataFrame pandas.

    Chaque ligne du DataFrame correspond à un arrêt desservi
    par une course (EstimatedCall).

    Paramètres
    ----------
    data : dict
        Réponse JSON renvoyée par l'API PRIM.

    line_ref : str
        Code technique de la ligne. Format : STIF:Line::XXXXXX:

    line_name : str
        Nom commercial de la ligne.

    collecte_at : datetime
        Heure à laquelle la requête API a été effectuée.

    Retour
    ------
    pandas.DataFrame
        Un tableau contenant les informations sur les passages prévus à chaque arrêt.
        Il contient une ligne par arrêt prédit, avec toutes les informations nécessaires aux analyses ultérieures.

    """
    # On va chercher les courses pour lesquelles l'API donne des horaires de passage estimés
    journeys = (
        data["Siri"]["ServiceDelivery"]
        ["EstimatedTimetableDelivery"][0]
        ["EstimatedJourneyVersionFrame"][0]
        ["EstimatedVehicleJourney"]
    )

    # Heure de collecte
    collecte_at = pd.Timestamp(collecte_at)

    # On va créer une ligne de DataFrame pour chaque arrêt présent dans chaque course.
    rows = []

    # Parcours des courses
    for journey in journeys:

        # Heure à laquelle les informations de cette course ont été enregistrées
        recorded_at = journey.get("RecordedAtTime")

        # Direction technique de la course.
        direction = journey.get("DirectionRef", {}).get("value")

        # Nom lisible de la direction, lorsqu'il est fourni (par ex Aller ou Retour)
        direction_name = None
        if journey.get("DirectionName"):  # On teste avant pour ne pas crash
            direction_name = journey["DirectionName"][0].get("value")

        # Référence de l'arrêt de destination de la course.
        destination_ref = journey.get("DestinationRef", {}).get("value")

        # Nom de la destination, lorsqu'il est disponible.
        destination_name = None
        if journey.get("DestinationName"):
            destination_name = journey["DestinationName"][0].get("value")

        # Attention : cela ne permet pas de suivre les passages d'un même bus dans le temps
        journey_id = (
            journey.get("DatedVehicleJourneyRef", {}).get("value")
        )

        # Référence de l'opérateur qui exploite la course.
        operator_ref = journey.get("OperatorRef", {}).get("value")

        # EstimatedCalls contient les arrêts desservis
        # et les horaires estimés pour chacun d'entre eux.
        # .get("EstimatedCalls", {}) permet d'éviter une erreur si cette information est absente.
        # .get("EstimatedCall", []) renvoie une liste vide si aucun arrêt n'est fourni.
        calls = journey.get("EstimatedCalls", {}).get("EstimatedCall", [])

        # On parcourt maintenant chaque arrêt de la course.
        for call in calls:
            # Référence technique de l'arrêt pour faire la correspondance avec les ids du GTFS.
            stop_ref = (
                call.get("StopPointRef", {}).get("value")
            )
            # Heure d'arrivée estimée à cet arrêt.
            # Cette information peut être absente, notamment selon la position de l'arrêt dans le parcours.
            expected_arrival = call.get("ExpectedArrivalTime")

            # Heure de départ estimée de cet arrêt.
            # Elle peut également être absente, notamment à certains terminus.
            expected_departure = call.get("ExpectedDepartureTime")

            # Indication de proximité du véhicule, par exemple "à l'approche".
            # Cette information peut aider à confirmer qu'un passage est effectivement imminent.
            proximity_raw = call.get("ArrivalProximityText")
            if isinstance(proximity_raw, dict):
                proximity = proximity_raw.get("value")
            else:
                proximity = proximity_raw

            # Construction des lignes du df
            rows.append({

                # Heure à laquelle notre script a interrogé PRIM.
                "collecte_at": collecte_at,

                # Heure d'enregistrement de la donnée par PRIM.
                "recorded_at": recorded_at,

                # Identification de la ligne.
                "line_name": line_name,
                "line_ref": line_ref,

                # Direction de circulation.
                "direction": direction,
                "direction_name": direction_name,

                # Destination de la course.
                "destination_ref": destination_ref,
                "destination_name": destination_name,

                # Identifiants techniques.
                "journey_id": journey_id,
                "operator_ref": operator_ref,

                # Identification de l'arrêt.
                "stop_ref": stop_ref,

                # Horaires de passage estimés.
                "expected_arrival": expected_arrival,
                "expected_departure": expected_departure,

                # Information de proximité du véhicule.
                "proximity": proximity
            })

    # Conversion de la liste en df
    df = pd.DataFrame(rows)

    # Si aucune course ou aucun arrêt n'a été renvoyé,
    # on retourne directement un DataFrame vide.
    if df.empty:
        return df

    # Les dates renvoyées par PRIM sont généralement exprimées en UTC (temps universel).
    # On les convertit en objets datetime avec fuseau horaire,
    # puis on les transforme en heure locale de Paris.

    colonnes_dates = ["recorded_at", "expected_arrival", "expected_departure"]
    for colonne in colonnes_dates:
        df[colonne] = (
            pd.to_datetime(
                df[colonne],
                utc=True,
                errors="coerce"
            )
            .dt.tz_convert("Europe/Paris")
        )

    return df


def collecter( api_key: str, stops: pd.DataFrame, line_ref: str, line_name: str) -> pd.DataFrame:
    # requête PRIM pour la ligne sélectionnée
    collecte_at = pd.Timestamp.now(tz="Europe/Paris")
    data = requete_prim_ligne(api_key, line_ref)
    # transformation des données et ajout des informations sur les arrêts.
    df_new = siri_to_df(data, line_ref, line_name, collecte_at=collecte_at)
    """
    Si aucune course n'est annoncée, notamment quand
    la ligne choisie ne circule pas à l'heure de la collecte,
    on retourne directement le df vide.
    """
    if df_new.empty:
        return df_new
    df_new = add_stop_names(df_new, stops)

    """
    On n'a plus besoin de filtrer sur line_names car la requête PRIM
    cible déjà la ligne souhaitée à partir de line_ref. 
    """

    # Enlever les '.0'
    df_new["stop_id"] = df_new["stop_id"].astype("string").str.replace(r"\.0$", "", regex=True)
    return df_new

def main() -> None:
    # Loader le fichier .env (chacun l'a en local, personne ne le push .env est dans le gitignore)
    load_dotenv(".env")
    API_KEY = os.getenv("PRIM_API_KEY")

    # Vérification de la présence du jeton
    if not API_KEY:
        raise ValueError(
            "Le jeton PRIM est introuvable. "
            "Vérifier la présence du fichier .env."
        )

    gtfs_dir = "gtfs/"
    stops = pd.read_csv(gtfs_dir + "stops.txt")

    # On récupère le numéro de ligne renseigné par l'utilisateur.
    parser = argparse.ArgumentParser(description="Récupération des horaires PRIM pour la ligne de bus choisie.")
    parser.add_argument("line_name", help="Numéro de ligne, ex : 4606")
    args = parser.parse_args()

    lignes = chercher_lignes(args.line_name)

    if lignes.empty:
        raise ValueError(f"Ligne {args.line_name} introuvable.")

    # Si plusieurs lignes ont le même numéro, on demande à l'utilisateur de choisir.
    if len(lignes) > 1:
        print(lignes[["route_id", "operatorname", "networkname"]])
        choix = int(input("Sélectionner l'indice de la ligne : "))

        if choix < 0 or choix >= len(lignes):
            raise ValueError("Indice invalide.")
    else:
        choix = 0

    # On récupère l'identifiant en enlevant le préfixe IDFM: de route_id.
    identifiant = lignes["route_id"].iloc[choix].removeprefix("IDFM:")

    line_ref, line_name = identifier_ligne(identifiant)

    df_horaires = collecter(API_KEY, stops, line_ref, line_name)
    print(df_horaires)

    if df_horaires.empty:
        print("Aucune prévision disponible pour la ligne", line_name)
    else:
        collecte_at = pd.Timestamp.now(tz="Europe/Paris")
        df_horaires.to_csv("Horaires/prim-" + collecte_at.strftime("%Y%m%dT%H%M%S") + ".csv", index=False)

# On peut importer les fonctions sans déclencher automatiquement une collecte.
if __name__ == "__main__":
    main()