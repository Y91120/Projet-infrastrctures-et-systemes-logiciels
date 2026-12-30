"""Tests du suivi sans connexion à PRIM."""

from pathlib import Path
from unittest.mock import Mock

import pandas as pd
import pytest

from Carte import carte
from Streaming import collecte


def test_collecte_vide(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Vérifie qu'une collecte vide ne crée aucune archive."""
    monkeypatch.setattr(collecte, "DOSSIER", tmp_path)
    monkeypatch.setenv("PRIM_API_KEY", "test")
    monkeypatch.setattr(collecte, "arrets", Mock(return_value=pd.DataFrame()))
    monkeypatch.setattr(collecte, "collecter", Mock(return_value=pd.DataFrame()))
    assert collecte.actualiser("IDFM:C01567").empty
    assert not list(tmp_path.iterdir())


def test_collecte_parquet_et_carte(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Vérifie le passage direct des horaires à l'archive et à la carte."""
    horaires: pd.DataFrame = pd.DataFrame(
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

    for colonne in (
        "collecte_at",
        "recorded_at",
        "expected_arrival",
        "expected_departure",
    ):
        horaires[colonne] = pd.to_datetime(horaires[colonne], utc=True).dt.tz_convert(
            "Europe/Paris"
        )

    monkeypatch.setenv("PRIM_API_KEY", "test")
    monkeypatch.setattr(collecte, "arrets", Mock(return_value=pd.DataFrame()))
    monkeypatch.setattr(collecte, "collecter", Mock(return_value=horaires))
    monkeypatch.setattr(collecte, "DOSSIER", tmp_path)
    monkeypatch.setattr(carte, "CARTE", tmp_path / "carte.html")
    resultat: pd.DataFrame = collecte.actualiser("IDFM:C01567")
    assert resultat is horaires
    carte.generer_carte(resultat)

    fichiers: list[Path] = list(tmp_path.glob("*.parquet"))
    assert len(fichiers) == 1
    df: pd.DataFrame = pd.read_parquet(fichiers[0])
    assert df["journey_id"].tolist() == ["A", "A"]
    assert df["stop_id"].tolist() == ["012", "345"]
    assert df["expected_arrival"].iloc[0].hour == 11
    assert pd.isna(df["expected_arrival"].iloc[1])

    html: str = carte.CARTE.read_text(encoding="utf-8")
    assert 'http-equiv="refresh" content="30"' in html
    assert "11:15" in html
    assert "Bus 4606" in html
