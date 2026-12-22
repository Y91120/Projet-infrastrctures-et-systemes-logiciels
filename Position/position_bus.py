"""Estimation de la position d'un bus à partir des horaires estimés PRIM.

Version 1 : interpolation linéaire entre deux arrêts consécutifs
(vitesse supposée constante, trajet en ligne droite).
Version 2 : même chose mais le long du tracé routier GTFS (voir ``Position/trace.py``),
activée en passant ``trace=TraceLigne.depuis_gtfs(...)``.

Important : le résultat est une POSITION ESTIMÉE, pas une position GPS réelle.
Le champ ``status`` et le champ ``method`` permettent de le distinguer à l'affichage.
On n'extrapole jamais : hors de la plage horaire de la course, aucune position
n'est renvoyée.

Pipeline :
    charger_horaires -> selectionner_course -> preparer_arrets -> estimer_position
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from Position.trace import TraceLigne

FUSEAU = "Europe/Paris"
COLONNES_REQUISES = [
    "journey_id", "line_name", "direction", "stop_id", "stop_name",
    "expected_arrival", "expected_departure", "stop_lat", "stop_lon",
]
METHODE = "linear_interpolation"
METHODE_TRACE = "shape_interpolation"


def charger_horaires(chemin: Path | str) -> pd.DataFrame:
    """Lit un CSV produit par ``Horaires/requete_horaire.py`` (sans le modifier).

    Args:
        chemin: chemin du fichier CSV.

    Returns:
        Le DataFrame brut.

    Raises:
        ValueError: si une colonne nécessaire est absente.
    """
    df = pd.read_csv(chemin, dtype={"stop_id": "string"})
    manquantes = [c for c in COLONNES_REQUISES if c not in df.columns]
    if manquantes:
        raise ValueError(f"Colonnes manquantes dans le CSV : {manquantes}")
    return df


def selectionner_course(df: pd.DataFrame, journey_id: str) -> pd.DataFrame:
    """Garde uniquement les lignes d'une course.

    Raises:
        ValueError: si la course n'existe pas dans le DataFrame.
    """
    course = df[df["journey_id"] == journey_id].copy()
    if course.empty:
        raise ValueError(f"Course introuvable : {journey_id}")
    return course


def preparer_arrets(course: pd.DataFrame) -> pd.DataFrame:
    """Nettoie une course et renvoie ses arrêts triés dans l'ordre chronologique.

    - convertit les horaires en datetime (fuseau Europe/Paris) ;
    - si l'arrivée ou le départ manque, utilise l'autre (cas des terminus) ;
    - supprime les arrêts sans horaire ou sans coordonnées (pas d'invention) ;
    - si plusieurs collectes contiennent le même arrêt, garde la plus récente ;
    - force départ >= arrivée.

    Returns:
        DataFrame trié avec les colonnes
        ``stop_id, stop_name, arrivee, depart, lat, lon``.
    """
    d = course.copy()
    arr = pd.to_datetime(d["expected_arrival"], utc=True, errors="coerce").dt.tz_convert(FUSEAU)
    dep = pd.to_datetime(d["expected_departure"], utc=True, errors="coerce").dt.tz_convert(FUSEAU)
    d["arrivee"] = arr.fillna(dep)
    d["depart"] = dep.fillna(arr)
    d["lat"] = pd.to_numeric(d["stop_lat"], errors="coerce")
    d["lon"] = pd.to_numeric(d["stop_lon"], errors="coerce")
    d = d.dropna(subset=["arrivee", "depart", "lat", "lon"])

    if "collecte_at" in d.columns:
        d = d.sort_values("collecte_at")
    d = d.drop_duplicates(subset=["stop_id"], keep="last")

    d["depart"] = d[["arrivee", "depart"]].max(axis=1)
    d = d.sort_values("arrivee").reset_index(drop=True)
    return d[["stop_id", "stop_name", "arrivee", "depart", "lat", "lon"]]


def _horodatage(heure: pd.Timestamp | str) -> pd.Timestamp:
    """Convertit en Timestamp avec fuseau (une heure sans fuseau est lue en heure de Paris)."""
    t = pd.Timestamp(heure)
    return t.tz_localize(FUSEAU) if t.tzinfo is None else t.tz_convert(FUSEAU)


def _resultat(meta: dict[str, Any], heure: pd.Timestamp, status: str, *,
              lat: float | None = None, lon: float | None = None,
              prev: str | None = None, nxt: str | None = None,
              progress: float | None = None,
              methode: str = METHODE) -> dict[str, Any]:
    """Construit le dictionnaire de sortie (même structure dans tous les cas)."""
    return {
        **meta,
        "latitude": None if lat is None else round(float(lat), 6),
        "longitude": None if lon is None else round(float(lon), 6),
        "previous_stop": prev,
        "next_stop": nxt,
        "progress": None if progress is None else round(float(progress), 4),
        "estimated_at": heure.isoformat(),
        "status": status,
        "method": methode,
    }


def estimer_position(arrets: pd.DataFrame, heure: pd.Timestamp | str,
                     meta: dict[str, Any] | None = None,
                     trace: TraceLigne | None = None) -> dict[str, Any]:
    """Estime la position du bus à ``heure`` par interpolation linéaire.

    Pour deux arrêts consécutifs A puis B::

        alpha = (t - depart_A) / (arrivee_B - depart_A)
        lat   = lat_A + alpha * (lat_B - lat_A)
        lon   = lon_A + alpha * (lon_B - lon_A)

    Statuts possibles :
        - ``estimated``          : bus entre deux arrêts (position interpolée) ;
        - ``at_stop``            : heure comprise entre arrivée et départ d'un arrêt
                                   (position de l'arrêt, ``previous_stop == next_stop``) ;
        - ``not_started``        : avant le premier arrêt connu (pas d'extrapolation) ;
        - ``finished``           : après le dernier arrêt connu (pas d'extrapolation) ;
        - ``insufficient_data``  : moins de 2 arrêts exploitables.

    Args:
        arrets: sortie de :func:`preparer_arrets`.
        heure: instant de simulation (sans fuseau = heure de Paris).
        meta: champs recopiés dans le résultat (journey_id, line_name, direction).
        trace: tracé GTFS (version 2). Si fourni, la position ``estimated`` est placée
            le long du tracé (``method = "shape_interpolation"``) ; si le tracé ne peut
            pas être utilisé, on garde l'interpolation linéaire (``method = "linear_interpolation"``).

    Returns:
        Un dictionnaire ; ``latitude``/``longitude`` valent ``None`` si aucune
        position ne peut être estimée.
    """
    meta = meta or {}
    t = _horodatage(heure)

    if len(arrets) < 2:
        return _resultat(meta, t, "insufficient_data")
    if t < arrets["arrivee"].iloc[0]:
        return _resultat(meta, t, "not_started")
    if t > arrets["depart"].iloc[-1]:
        return _resultat(meta, t, "finished")

    for i in range(len(arrets)):
        a = arrets.iloc[i]
        if a["arrivee"] <= t <= a["depart"]:
            return _resultat(meta, t, "at_stop", lat=a["lat"], lon=a["lon"],
                             prev=a["stop_name"], nxt=a["stop_name"], progress=0.0)
        if i + 1 < len(arrets):
            b = arrets.iloc[i + 1]
            if a["depart"] < t < b["arrivee"]:
                alpha = (t - a["depart"]) / (b["arrivee"] - a["depart"])
                lat = a["lat"] + alpha * (b["lat"] - a["lat"])
                lon = a["lon"] + alpha * (b["lon"] - a["lon"])
                methode = METHODE
                if trace is not None:
                    sur_trace = trace.point_entre((a["lat"], a["lon"]), (b["lat"], b["lon"]), alpha)
                    if sur_trace is not None:
                        (lat, lon), methode = sur_trace, METHODE_TRACE
                return _resultat(
                    meta, t, "estimated", lat=lat, lon=lon,
                    prev=a["stop_name"], nxt=b["stop_name"], progress=alpha, methode=methode,
                )
    return _resultat(meta, t, "insufficient_data")  # garde-fou, ne devrait pas arriver


def estimer_position_course(df: pd.DataFrame, journey_id: str,
                            heure: pd.Timestamp | str,
                            trace: TraceLigne | None = None) -> dict[str, Any]:
    """Raccourci : sélectionne la course, prépare les arrêts, estime la position."""
    course = selectionner_course(df, journey_id)
    premiere = course.iloc[0]
    meta = {
        "journey_id": journey_id,
        "line_name": str(premiere["line_name"]),
        "direction": premiere["direction"],
    }
    return estimer_position(preparer_arrets(course), heure, meta, trace)


if __name__ == "__main__":
    # Démo : dernier CSV de Horaires/, première course, heure = milieu des 2 premiers arrêts.
    racine = Path(__file__).resolve().parent.parent
    csv = max((racine / "Horaires").glob("prim-*.csv"), key=lambda p: p.stat().st_mtime)
    donnees = charger_horaires(csv)
    jid = donnees["journey_id"].iloc[0]
    arr = preparer_arrets(selectionner_course(donnees, jid))
    milieu = arr["depart"].iloc[0] + (arr["arrivee"].iloc[1] - arr["depart"].iloc[0]) / 2
    print(csv.name, jid)
    print(estimer_position_course(donnees, jid, milieu))
