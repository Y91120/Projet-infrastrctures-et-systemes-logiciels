"""Archive chaque collecte Kafka et actualise la carte."""

import json
from datetime import datetime
from pathlib import Path

import pandas as pd
from confluent_kafka import Consumer

from Streaming.producer import BROKER, produire

from Carte.carte import generer_carte

DOSSIER = Path(__file__).resolve().parents[1] / "data/horaires"


def traiter_message(message, *, carte_html=True, route_id=None):
    """Reconstitue les horaires en conservant les identifiants textuels."""
    df = pd.DataFrame(json.loads(message.value()))
    for colonne in (
        "collecte_at",
        "recorded_at",
        "expected_arrival",
        "expected_departure",
    ):
        df[colonne] = pd.to_datetime(df[colonne], utc=True, format="mixed").dt.tz_convert(
            "Europe/Paris"
        )

    if route_id is not None:
        ref = "STIF:Line::" + route_id.removeprefix("IDFM:") + ":"
        if df.empty or not df["line_ref"].eq(ref).all():
            raise ValueError("La collecte reçue ne correspond pas à la ligne demandée.")
    enregistrer(df)
    if carte_html:
        generer_carte(df)
    return df


def enregistrer(df):
    """Enregistre la collecte dans un fichier Parquet."""
    DOSSIER.mkdir(parents=True, exist_ok=True)
    date = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    df.to_parquet(DOSSIER / f"{date}.parquet", index=False)
    print(f"{len(df)} horaires enregistrés")


def consommer(adresse, route_id):
    """Lecture ciblée sans déplacer les offsets des autres consommateurs."""
    client = Consumer({
        "bootstrap.servers": BROKER,
        "group.id": "bus-affichage",
        "enable.auto.commit": False,
        "auto.offset.reset": "error",
    })
    try:
        client.assign([adresse])
        message = client.poll(10)
        if message is None or message.error():
            raise RuntimeError("Collecte Kafka indisponible.")
        if (message.topic(), message.partition(), message.offset()) != (
            adresse.topic, adresse.partition, adresse.offset
        ):
            raise RuntimeError("La collecte demandée a expiré.")
        return traiter_message(message, carte_html=False, route_id=route_id)
    finally:
        client.close()


def actualiser(route_id):
    adresse = produire(route_id)
    if adresse is None:
        return pd.DataFrame()
    return consommer(adresse, route_id)
