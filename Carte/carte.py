"""Carte commune à Streamlit et au suivi dans le navigateur."""

from functools import lru_cache
from html import escape
from pathlib import Path

import folium
import pandas as pd
from shapely import wkb

from Position.position_bus import estimer_position_course
from Position.trace import TraceLigne
from Position.suivi_gtfs import positions_ligne

ROOT = Path(__file__).resolve().parents[1]
CARTE = ROOT / "carte.html"
COULEURS_BUS = ["blue", "red", "orange", "purple"]


@lru_cache(maxsize=32)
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
    else:
        raise ValueError(f"Type de géométrie non pris en charge : {geom.geom_type}")

    couleur = row["route_color"]
    # On utilise une couleur par défaut si route_color n'est pas renseigné.
    if pd.isna(couleur) or not couleur:
        couleur = "1f77b4"

    return segments, "#" + couleur


def prochains_passages(horaires, heure):
    passage = horaires["expected_arrival"].fillna(horaires["expected_departure"])
    # Quand le bus est déjà à quai, il reste visible jusqu'au départ.
    passage = passage.where(passage >= heure, horaires["expected_departure"])
    df = horaires.assign(passage=passage).dropna(subset=["stop_name"])
    df = df[df["passage"] >= heure].sort_values("passage")
    df["minutes"] = (df["passage"] - heure).dt.total_seconds() // 60
    return df


def bus_en_route(horaires, heure, route_id):
    segments, _ = charger_trace(route_id)
    trace = TraceLigne(segments)
    # Les anciens exports sans référence de terminus gardent leur calcul initial.
    if "destination_ref" in horaires:
        return positions_ligne(horaires, heure, route_id, trace, ROOT / "gtfs")

    bus = []
    for jid, course in horaires.groupby("journey_id"):
        pos = estimer_position_course(course, jid, heure, trace)
        if pos["latitude"] is not None and pos["longitude"] is not None:
            pos["destination"] = course["destination_name"].iloc[0]
            bus.append(pos)
    return bus


def texte(valeur):
    if pd.isna(valeur):
        return "Non renseigné"
    return escape(str(valeur)).replace("`", "&#96;").replace("$", "&#36;")


def construire_carte(df, heure, route_id, bus, sens):
    segments, couleur = charger_trace(route_id)
    m = folium.Map(tiles="OpenStreetMap")
    for coords in segments:
        points = [(lat, lon) for lon, lat, *_ in coords]
        folium.PolyLine(points, color=couleur, weight=5, opacity=.8).add_to(m)
    m.fit_bounds(m.get_bounds())

    passages = prochains_passages(df, heure)
    for (nom, lat, lon), groupe in passages.groupby(["stop_name", "stop_lat", "stop_lon"]):
        html = f"<b>{texte(nom)}</b><br>" + "<br>".join(
            f"{r.passage:%H:%M} → {texte(r.destination_name)}" for r in groupe.head(3).itertuples()
        )
        folium.CircleMarker(
            (lat, lon), radius=6, color="#333", fill=True, fill_color="white", fill_opacity=1,
            popup=folium.Popup(html, max_width=250), tooltip=texte(nom),
        ).add_to(m)

    for pos in bus:
        direction = pos["direction"]
        i = sens.index(direction) if pd.notna(direction) and direction in sens else 0
        titre = f"Bus {texte(pos['line_name'])} vers {texte(pos['destination'])}"
        trajet = f"{texte(pos['previous_stop'])} → {texte(pos['next_stop'])}"
        if pos["status"] == "at_stop":
            trajet = "À l'arrêt " + texte(pos["previous_stop"])
        mode = "tracé GTFS" if pos["method"] == "shape_interpolation" else "ligne droite"
        detail = "à quai" if pos["status"] == "at_stop" else f"{pos['progress']:.0%} · {mode}"
        if "trip_id" in pos:
            detail += " · horaire GTFS ajusté avec PRIM"
            if pos["age_s"]:
                detail += f" · dernier ajustement il y a {pos['age_s']:.0f} s"
        folium.Marker(
            (pos["latitude"], pos["longitude"]), tooltip=titre,
            popup=folium.Popup(f"<b>{titre}</b><br>{trajet}<br>{detail}", max_width=300),
            icon=folium.Icon(color=COULEURS_BUS[i % len(COULEURS_BUS)], icon="bus", prefix="fa"),
        ).add_to(m)
    bilan = f"{len(bus)} position(s) estimée(s)" if bus else "Aucune position estimable"
    legende = (
        '<div style="position:fixed;bottom:25px;left:15px;z-index:1000;background:white;'
        'padding:10px;border-radius:6px;color:#222">'
        f"Bus {texte(df['line_name'].iloc[0])} · {heure:%d/%m %H:%M:%S}<br>{bilan} · sans GPS</div>"
    )
    m.get_root().html.add_child(folium.Element(legende))
    return m


def generer_carte(df):
    """Seul le lancement en ligne de commande écrit un fichier HTML."""
    refresh = '<meta http-equiv="refresh" content="30">'
    if df is None or df.empty:
        message = "Collecte indisponible" if df is None else "Aucune prévision disponible"
        html = f'<meta charset="utf-8">{refresh}<p>{message}</p>'
    else:
        if df["line_ref"].nunique() != 1 or df["line_ref"].isna().any():
            raise ValueError("La carte attend une seule ligne.")
        route_id = "IDFM:" + df["line_ref"].iloc[0].removeprefix("STIF:Line::").rstrip(":")
        heure = df["collecte_at"].iloc[0]
        # Certaines lignes (le 6201 par ex) n'indiquent pas le sens, la destination le remplace.
        df = df.assign(direction=df["direction"].fillna(df["destination_name"]))
        bus = bus_en_route(df, heure, route_id)
        sens = sorted(df["direction"].dropna().unique())
        m = construire_carte(df, heure, route_id, bus, sens)
        m.get_root().header.add_child(folium.Element(refresh))
        html = m.get_root().render()
    CARTE.write_text(html, encoding="utf-8")
    print(f"Carte mise à jour dans {CARTE}")
