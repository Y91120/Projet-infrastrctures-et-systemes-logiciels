"""Archive chaque collecte Kafka et actualise la carte."""

import json
from datetime import datetime
from pathlib import Path

import pandas as pd
from confluent_kafka import Consumer

from Carte.carte import generer_carte

DOSSIER = Path(__file__).resolve().parents[1] / "data/horaires"


def traiter_message(message):
    """Reconstitue les horaires en conservant les identifiants textuels."""
    df = pd.DataFrame(json.loads(message.value()))
    for colonne in (
        "collecte_at",
        "recorded_at",
        "expected_arrival",
        "expected_departure",
    ):
        df[colonne] = pd.to_datetime(df[colonne], utc=True).dt.tz_convert(
            "Europe/Paris"
        )

    enregistrer(df)
    generer_carte(df)


def enregistrer(df):
    """Enregistre la collecte dans un fichier Parquet."""
    date = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    df.to_parquet(DOSSIER / f"{date}.parquet", index=False)
    print(f"{len(df)} horaires enregistrés")


def consommer(producteur=None):
    """Écoute les collectes jusqu'à l'arrêt du consommateur."""
    DOSSIER.mkdir(parents=True, exist_ok=True)
    consumer = Consumer(
        {
            "bootstrap.servers": "127.0.0.1:19092",
            "group.id": "bus-storage",
            "auto.offset.reset": "earliest",
        }
    )
    consumer.subscribe(["bus-horaires"])
    try:
        while producteur is None or producteur.is_alive():
            message = consumer.poll(1)
            if message is None:
                continue
            if message.error():
                print(message.error())
                continue
            traiter_message(message)
    except KeyboardInterrupt:
        print("Arrêt du consommateur")
    finally:
        consumer.close()
