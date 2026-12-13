"""Carte interactive du 4606 : tracé + arrêts + prochains passages (dernier CSV de Horaires/).
Lancer depuis la racine du repo :  python carte.py   -> ouvre carte.html
"""
from pathlib import Path
import pandas as pd
import folium
from shapely import wkb

ROOT = Path(__file__).parent.parent
LIGNE = "4606"

# 1. Tracé de la ligne (WKB -> lat/lon)
shapes = pd.read_parquet(ROOT / "gtfs" / "shapes.parquet")
row = shapes[shapes["route_short_name"] == LIGNE].iloc[0]
geom = wkb.loads(bytes(row["shape"]))
lignes = [list(g.coords) for g in geom.geoms] if geom.geom_type == "MultiLineString" else [list(geom.coords)]
couleur = "#" + (row["route_color"] or "1f77b4")

# 2. Derniers horaires collectés
csv = max((ROOT / "Horaires").glob("prim-*.csv"), key=lambda p: p.stat().st_mtime)
df = pd.read_csv(csv, dtype={"stop_id": "string"})
# terminus : pas d'arrivée ou pas de départ -> on prend l'un ou l'autre
df["passage"] = pd.to_datetime(df["expected_arrival"].fillna(df["expected_departure"]), utc=True).dt.tz_convert("Europe/Paris")
df = df.dropna(subset=["passage"])

# 3. Carte
m = folium.Map(
    location=[48.711, 2.155],
    zoom_start=14,
    tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
    attr="Tiles © Esri",
)


for coords in lignes:
    folium.PolyLine([(lat, lon) for lon, lat, *_ in coords], color=couleur, weight=5, opacity=.8).add_to(m)

for (nom, lat, lon), g in df.dropna(subset=["stop_lat"]).groupby(["stop_name", "stop_lat", "stop_lon"]):
    g = g.sort_values("passage").head(3)
    html = f"<b>{nom}</b><br>" + "<br>".join(
        f"{r.passage:%H:%M} → {r.destination_name}" for r in g.itertuples())
    folium.CircleMarker((lat, lon), radius=6, color="#333", fill=True, fill_color="white",
                        fill_opacity=1, popup=folium.Popup(html, max_width=250), tooltip=nom).add_to(m)

m.save(ROOT / "carte.html")
print(f"OK : carte.html ({csv.name})")
