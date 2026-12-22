"""Carte interactive d'une ligne de bus : tracé + arrêts + prochains passages + position ESTIMÉE d'un bus.

Lancer depuis la racine du repo :  python Carte/carte.py   -> écrit carte.html
La carte est générée à partir du dernier CSV disponible dans Horaires/.
"""
import sys
from pathlib import Path

import folium
import pandas as pd
from shapely import wkb

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))  # pour pouvoir importer le package Position/

from Position.position_bus import (  # noqa: E402
    estimer_position_course, preparer_arrets, selectionner_course,
)
from Position.trace import TraceLigne  # noqa: E402


JOURNEY_ID = None        # None = choix automatique ; sinon ex. "526RDSACLAY:VehicleJourney::12254020:LOC"
HEURE_SIMULATION = None  # None = heure actuelle ; sinon ex. "2026-12-13 11:26:00" (heure de Paris)


def charger_trace(route_id: str):
    """
    Récupère les tracés et la couleur de la ligne à partir de route_id.
    Exemple : "IDFM:C01567" pour le bus 4606.
    """
    shapes = pd.read_parquet(ROOT / "gtfs" / "shapes.parquet")
    # On utilise route_id car plusieurs lignes peuvent avoir le même route_short_name.
    lignes = shapes[shapes["route_id"] == route_id]
    if len(lignes) != 1:
        raise ValueError(f"Impossible d'identifier le tracé de {route_id}.")

    row = lignes.iloc[0]
    geom = wkb.loads(bytes(row["shape"]))

    # Le nombre de tracés dépend des parcours de la ligne.
    if geom.geom_type == "MultiLineString":
        segments = [list(g.coords) for g in geom.geoms] 
    elif geom.geom_type == "LineString":
        segments = [list(geom.coords)]
    else :
        raise ValueError(f"Type de géométrie non pris en charge : {geom.geom_type}")

    couleur = row["route_color"]
    # On utilise une couleur par défaut si route_color n'est pas renseigné.
    if pd.isna(couleur) or not couleur:
        couleur = "1f77b4"

    return segments, "#" + couleur


def charger_horaires_recents() -> tuple[pd.DataFrame, str]:
    """Lit le dernier CSV de Horaires/ et ajoute la colonne ``passage`` (heure de passage, Paris)."""
    csv = max((ROOT / "Horaires").glob("prim-*.csv"), key=lambda p: p.stat().st_mtime)
    df = pd.read_csv(csv, dtype={"stop_id": "string"})
    df["passage"] = pd.to_datetime(
        df["expected_arrival"].fillna(df["expected_departure"]), format="mixed", utc=True
    ).dt.tz_convert("Europe/Paris")
    return df, csv.name


def choisir_course_et_heure(df: pd.DataFrame):
    """Choisit la course et l'heure pour placer le bus.

    1. JOURNEY_ID / HEURE_SIMULATION si renseignés ;
    2. sinon, une course en cours à l'heure actuelle ;
    3. sinon (CSV ancien), la première course, à mi-parcours (simulation).

    Returns:
        (journey_id, heure, mode) ou None si aucune course exploitable.
    """
    maintenant = pd.Timestamp.now(tz="Europe/Paris")
    heure_forcee = pd.Timestamp(HEURE_SIMULATION).tz_localize("Europe/Paris") if HEURE_SIMULATION else None
    ids = [JOURNEY_ID] if JOURNEY_ID else list(df["journey_id"].dropna().unique())

    plages = {}
    for jid in ids:
        arrets = preparer_arrets(selectionner_course(df, jid))
        if len(arrets) >= 2:
            plages[jid] = (arrets["arrivee"].iloc[0], arrets["depart"].iloc[-1])
    if not plages:
        return None

    if heure_forcee is not None:
        return next(iter(plages)), heure_forcee, "simulation (heure imposée)"
    for jid, (debut, fin) in plages.items():
        if debut <= maintenant <= fin:
            return jid, maintenant, "heure actuelle"
    jid, (debut, fin) = next(iter(plages.items()))
    return jid, debut + (fin - debut) / 2, "simulation (milieu de course, aucune course en cours)"


def ajouter_bus(m: folium.Map, df: pd.DataFrame, trace: TraceLigne | None = None) -> None:
    """Ajoute le marqueur du bus estimé (en rouge) + une légende sur la carte."""
    choix = choisir_course_et_heure(df)
    if choix is None:
        print("Aucune course exploitable : pas de bus affiché.")
        return
    jid, heure, mode = choix
    pos = estimer_position_course(df, jid, heure, trace)
    print(f"Bus [{mode}] : {pos['status']} à {pos['estimated_at']}")

    if pos["latitude"] is not None:
        html = (
            f"<b>Bus {pos['line_name']} — position ESTIMÉE</b><br>"
            f"({'le long du tracé GTFS' if pos['method'] == 'shape_interpolation' else 'interpolation linéaire'}, pas de GPS)<br>"
            f"Statut : {pos['status']}<br>"
            f"Entre <b>{pos['previous_stop']}</b> et <b>{pos['next_stop']}</b><br>"
            f"Avancement : {pos['progress']:.0%}<br>"
            f"Heure : {heure:%H:%M:%S} ({mode})<br>"
            f"<small>{pos['journey_id']}</small>"
        )
        folium.Marker(
            (pos["latitude"], pos["longitude"]),
            icon=folium.Icon(color="red", icon="bus", prefix="fa"),
            popup=folium.Popup(html, max_width=300),
            tooltip="Bus (position estimée)",
        ).add_to(m)

    legende = (
        '<div style="position:fixed;bottom:20px;left:20px;z-index:9999;background:white;'
        'padding:8px 12px;border:1px solid #888;border-radius:6px;font-size:13px">'
        "<b>Légende</b><br>○ arrêt (prochains passages)<br>"
        "<span style='color:#d33'>●</span> bus : position <b>estimée</b>, pas GPS<br>"
        f"<small>Mode : {mode}</small></div>"
    )
    m.get_root().html.add_child(folium.Element(legende))


def main() -> None:
    df, nom_csv = charger_horaires_recents()

    # On vérifie que le CSV contient les prévisions d'une seule ligne.
    line_refs = df["line_ref"].dropna().unique()
    if len(line_refs) != 1 or df["line_ref"].isna().any():
        raise ValueError("Le CSV doit contenir une seule valeur de line_ref.")

    line_ref = line_refs[0]

    # On passe du format PRIM au format GTFS.
    # exemple : STIF:Line::C01567: -> IDFM:C01567
    
    identifiant = line_ref.removeprefix("STIF:Line::").removesuffix(":")
    route_id = f"IDFM:{identifiant}"
    segments, couleur = charger_trace(route_id)

    # On récupère les coordonnées de tous les tracés de la ligne.
    latitudes = [lat for coords in segments for lon, lat, *_ in coords]
    longitudes = [lon for coords in segments for lon, lat, *_ in coords]

    # On calcule les limites géographiques du parcours.
    lat_min, lat_max = min(latitudes), max(latitudes)
    lon_min, lon_max = min(longitudes), max(longitudes)

    # On centre la carte sur le parcours de la ligne sélectionnée.
    m = folium.Map(
        location=[(lat_min + lat_max) / 2, (lon_min + lon_max) / 2],
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles © Esri",
    )
    # On adapte le zoom pour que tous les tracés soient visibles.
    m.fit_bounds([[lat_min, lon_min], [lat_max, lon_max]])

    for coords in segments:
        folium.PolyLine([(lat, lon) for lon, lat, *_ in coords], color=couleur, weight=5, opacity=.8).add_to(m)

    arrets = df.dropna(subset=["passage", "stop_lat"])
    for (nom, lat, lon), g in arrets.groupby(["stop_name", "stop_lat", "stop_lon"]):
        g = g.sort_values("passage").head(3)
        html = f"<b>{nom}</b><br>" + "<br>".join(f"{r.passage:%H:%M} → {r.destination_name}" for r in g.itertuples())
        folium.CircleMarker(
            (lat, lon), radius=6, color="#333", fill=True, fill_color="white", fill_opacity=1,
            popup=folium.Popup(html, max_width=250), tooltip=nom,
        ).add_to(m)

    ajouter_bus(m, df, TraceLigne.depuis_gtfs(ROOT / "gtfs" / "shapes.parquet", route_id))
    m.save(ROOT / "carte.html")
    print(f"OK : carte.html ({nom_csv})")


if __name__ == "__main__":
    main()
