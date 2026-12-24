"""Tests du streaming sans connexion à Kafka ni à PRIM."""

from unittest.mock import Mock

import pandas as pd

from Streaming import consumer, producer


def test_collecte_vide():
    """Une collecte vide ne publie aucun message."""
    kafka = Mock()
    producer.publier(kafka, pd.DataFrame())
    kafka.produce.assert_not_called()


def test_collecte_parquet(tmp_path, monkeypatch):
    """Deux courses d'une même collecte restent dans un seul fichier."""
    horaires = pd.DataFrame(
        {
            "journey_id": ["A", "B"],
            "stop_id": ["012", "345"],
            "collecte_at": "2026-03-01T10:00:00Z",
            "recorded_at": None,
            "expected_arrival": ["2026-03-01T10:05:00Z", None],
            "expected_departure": None,
        }
    )

    kafka = Mock()
    producer.publier(kafka, horaires)
    kafka.produce.assert_called_once()
    topic, contenu = kafka.produce.call_args.args
    assert topic == "bus-horaires"

    monkeypatch.setattr(consumer, "DOSSIER", tmp_path)
    message = Mock()
    message.value.return_value = contenu.encode()
    consumer.enregistrer(message)

    fichiers = list(tmp_path.glob("*.parquet"))
    assert len(fichiers) == 1
    df = pd.read_parquet(fichiers[0])
    assert df["journey_id"].tolist() == ["A", "B"]
    assert df["stop_id"].tolist() == ["012", "345"]
    assert df["expected_arrival"].iloc[0].hour == 11
    assert pd.isna(df["expected_arrival"].iloc[1])
