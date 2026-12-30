"""Collecte des horaires PRIM et sauvegarde en Parquet."""

import os
from datetime import datetime
from functools import cache
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from Horaires.requete_horaire import chercher_lignes, collecter, identifier_ligne

RACINE: Path = Path(__file__).resolve().parents[1]
DOSSIER: Path = RACINE / "data/horaires"


@cache
def arrets() -> pd.DataFrame:
    """Charge une seule fois les arrêts GTFS.

    Returns:
        Table des arrêts.

    Raises:
        OSError: Si le fichier est inaccessible.
    """
    return pd.read_csv(RACINE / "gtfs/stops.txt", low_memory=False)


def choisir_ligne(ligne: str) -> str:
    """Identifie la ligne à suivre.

    Args:
        ligne: Numéro de bus ou identifiant IDFM.

    Returns:
        Identifiant GTFS de la ligne.

    Raises:
        ValueError: Si le numéro est inconnu ou ambigu.
    """
    if ligne.startswith("IDFM:"):
        return ligne

    lignes = chercher_lignes(ligne.strip().upper())
    if lignes.empty:
        raise ValueError(f"Ligne {ligne} introuvable")
    if len(lignes) > 1:
        raise ValueError(f"Préciser un identifiant GTFS parmi {list(lignes.route_id)}")
    return str(lignes.iloc[0]["route_id"])


def enregistrer(horaires: pd.DataFrame) -> None:
    """Sauvegarde les horaires en Parquet.

    Args:
        horaires: Passages annoncés par PRIM.

    Raises:
        OSError: Si l'écriture échoue.
    """
    DOSSIER.mkdir(parents=True, exist_ok=True)
    date = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    horaires.to_parquet(DOSSIER / f"{date}.parquet", index=False)
    print(f"{len(horaires)} horaires enregistrés")


def actualiser(route_id: str) -> pd.DataFrame:
    """Récupère les horaires et archive les collectes non vides.

    Args:
        route_id: Identifiant GTFS de la ligne.

    Returns:
        Horaires de la ligne, éventuellement vides.

    Raises:
        ValueError: Si la clé manque ou si la ligne est inconnue.
        requests.RequestException: Si PRIM est inaccessible.
        OSError: Si la lecture ou la sauvegarde échoue.
    """
    load_dotenv(RACINE / ".env")
    cle = os.getenv("PRIM_API_KEY")
    if not cle or cle == "remplacer_par_votre_jeton":
        raise ValueError("Renseigner PRIM_API_KEY dans .env")

    reference, numero = identifier_ligne(route_id.removeprefix("IDFM:"))
    horaires = collecter(cle, arrets(), reference, numero)
    if not horaires.empty:
        enregistrer(horaires)
    return horaires
