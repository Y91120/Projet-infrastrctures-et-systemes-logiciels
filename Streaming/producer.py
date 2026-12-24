"""Publie une collecte PRIM par message Kafka."""

import os
from pathlib import Path
from time import sleep

import pandas as pd
import requests
from confluent_kafka import KafkaException, Producer
from dotenv import load_dotenv

from Horaires.requete_horaire import chercher_lignes, collecter, identifier_ligne

TOPIC = "bus-horaires"
RACINE = Path(__file__).resolve().parents[1]


def publier(producer, df):
    """Envoie les horaires de toute la ligne si la collecte contient des arrêts."""
    if df.empty:
        print("Aucune prévision disponible")
        return

    message = df.to_json(orient="records", date_format="iso")
    producer.produce(TOPIC, message)
    producer.flush()


def produire(ligne):
    """Interroge PRIM toutes les 30 secondes et publie les horaires.

    Args:
        ligne: Numéro de ligne (4606) ou identifiant GTFS ("IDFM:C01426").

    Raises:
        ValueError: Si le jeton manque ou si la ligne est inconnue ou ambiguë.
    """
    load_dotenv(RACINE / ".env")
    api_key = os.getenv("PRIM_API_KEY")
    if not api_key or api_key == "remplacer_par_votre_jeton":
        raise ValueError("Renseigner PRIM_API_KEY dans .env")

    route_id = str(ligne)
    if not route_id.startswith("IDFM:"):
        lignes = chercher_lignes(route_id)
        if lignes.empty:
            raise ValueError(f"Ligne {ligne} introuvable")
        if len(lignes) > 1:
            raise ValueError(
                f"Préciser un identifiant GTFS parmi {list(lignes.route_id)}"
            )
        route_id = lignes.iloc[0]["route_id"]
    line_ref, line_name = identifier_ligne(route_id.removeprefix("IDFM:"))
    stops = pd.read_csv(RACINE / "gtfs/stops.txt")
    producer = Producer({"bootstrap.servers": "127.0.0.1:19092"})

    while True:
        try:
            df = collecter(api_key, stops, line_ref, line_name)
            publier(producer, df)
        except (requests.RequestException, KafkaException, BufferError) as erreur:
            print("Erreur de collecte ou d'envoi", erreur)
        sleep(30)
