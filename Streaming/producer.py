"""Une collecte PRIM correspond à un message Kafka."""

import os
from functools import lru_cache
from pathlib import Path

import pandas as pd
from confluent_kafka import Producer, TopicPartition
from dotenv import load_dotenv

from Horaires.requete_horaire import chercher_lignes, collecter, identifier_ligne

TOPIC = "bus-horaires"
RACINE = Path(__file__).resolve().parents[1]
BROKER = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "127.0.0.1:19092")


@lru_cache(maxsize=1)
def arrets():
    return pd.read_csv(RACINE / "gtfs/stops.txt", low_memory=False)


def choisir_ligne(ligne):
    if str(ligne).startswith("IDFM:"):
        return str(ligne)
    lignes = chercher_lignes(str(ligne).strip().upper())
    if lignes.empty:
        raise ValueError(f"Ligne {ligne} introuvable")
    if len(lignes) > 1:
        raise ValueError(f"Préciser un identifiant GTFS parmi {list(lignes.route_id)}")
    return lignes.iloc[0]["route_id"]


@lru_cache(maxsize=1)
def producteur():
    return Producer({"bootstrap.servers": BROKER, "message.timeout.ms": 10000})


def publier(producer, df):
    """Garde la partition et l'offset pour retrouver cette collecte même si
    une autre ligne publie sur le même topic entre-temps.
    """
    if df.empty:
        return None

    livraison = []

    def confirmer(erreur, message):
        livraison.append((erreur, message))

    contenu = df.to_json(orient="records", date_format="iso")
    producer.produce(TOPIC, contenu, key=df["line_ref"].iloc[0], on_delivery=confirmer)
    producer.flush(12)
    if not livraison or livraison[0][0] is not None:
        raise RuntimeError("Envoi Kafka non confirmé. Vérifiez le broker.")
    message = livraison[0][1]
    return TopicPartition(TOPIC, message.partition(), message.offset())


def produire(route_id):
    load_dotenv(RACINE / ".env")
    cle = os.getenv("PRIM_API_KEY")
    if not cle or cle == "remplacer_par_votre_jeton":
        raise ValueError("Renseigner PRIM_API_KEY dans .env")
    ref, numero = identifier_ligne(route_id.removeprefix("IDFM:"))
    df = collecter(cle, arrets(), ref, numero)
    return publier(producteur(), df) if not df.empty else None
