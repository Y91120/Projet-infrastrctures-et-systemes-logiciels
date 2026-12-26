"""Affiche les prévisions PRIM de la ligne 4606."""

import os
import sys
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

from Horaires.requete_horaire import collecter, identifier_ligne

if __name__ == "__main__":
    load_dotenv()
    reference, ligne = identifier_ligne("C01567")
    stops = pd.read_csv(RACINE / "gtfs/stops.txt")
    df = collecter(os.environ["PRIM_API_KEY"], stops, reference, ligne)
    print(f"Ligne {ligne} : {len(df)} passages")
    print(df.head(10).to_string(index=False))
