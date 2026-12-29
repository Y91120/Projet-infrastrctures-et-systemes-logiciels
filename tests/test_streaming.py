"""Tests du streaming sans connexion à Kafka ni à PRIM."""

from unittest.mock import Mock

import pandas as pd

from Carte import carte
from Streaming import consumer, producer


def test_collecte_vide():
    """Une collecte vide ne publie aucun message."""
    kafka = Mock()
    producer.publier(kafka, pd.DataFrame())
    kafka.produce.assert_not_called()


def test_collecte_parquet_et_carte(tmp_path, monkeypatch):
    """Un message produit un fichier Parquet et la carte du bus."""
    horaires = pd.DataFrame(
        {
            "journey_id": ["A", "A"],
            "line_name": "4606",
            "line_ref": "STIF:Line::C01567:",
            "direction": "Aller",
            "destination_name": "Gare",
            "stop_name": ["Mairie", "Gare"],
            "stop_lat": [48.7, 48.71],
            "stop_lon": [2.1, 2.11],
            "stop_id": ["012", "345"],
            "collecte_at": "2026-03-01T10:00:00Z",
            "recorded_at": None,
            "expected_arrival": ["2026-03-01T10:05:00Z", None],
            "expected_departure": [None, "2026-03-01T10:15:00Z"],
        }
    )

    kafka = Mock()
    kafka.produce.side_effect = lambda *a, **kw: kw["on_delivery"](None, Mock(partition=lambda: 0, offset=lambda: 5))
    producer.publier(kafka, horaires)
    kafka.produce.assert_called_once()
    topic, contenu = kafka.produce.call_args.args
    assert topic == "bus-horaires"

    monkeypatch.setattr(consumer, "DOSSIER", tmp_path)
    monkeypatch.setattr(carte, "CARTE", tmp_path / "carte.html")
    message = Mock()
    message.value.return_value = contenu.encode()
    consumer.traiter_message(message)

    fichiers = list(tmp_path.glob("*.parquet"))
    assert len(fichiers) == 1
    df = pd.read_parquet(fichiers[0])
    assert df["journey_id"].tolist() == ["A", "A"]
    assert df["stop_id"].tolist() == ["012", "345"]
    assert df["expected_arrival"].iloc[0].hour == 11
    assert pd.isna(df["expected_arrival"].iloc[1])

    html = carte.CARTE.read_text(encoding="utf-8")
    assert 'http-equiv="refresh" content="30"' in html
    assert "11:15" in html
    assert "Bus 4606" in html
