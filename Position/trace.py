"""Version 2 : positionner le bus le long du tracé routier GTFS (shapes.parquet).

Principe : au lieu d'une ligne droite entre deux arrêts A et B, on projette A et B
sur le tracé de la ligne, on découpe le tracé entre les deux, puis on avance de
``alpha`` x longueur du morceau (alpha = fraction de temps écoulée, vitesse supposée
constante le long de la route).

Les calculs de distance se font en mètres (projection plane locale, suffisante à
l'échelle d'une ligne de bus) ; les entrées/sorties restent en (lat, lon).
"""
from __future__ import annotations

import math
from pathlib import Path

import pandas as pd
from shapely import wkb
from shapely.geometry import LineString, Point
from shapely.ops import substring

TOLERANCE_M = 75.0  # un arrêt plus loin que ça du tracé n'est pas considéré "sur" le tracé


class TraceLigne:
    """Tracé d'une ligne (un ou plusieurs segments, un par sens/variante)."""

    def __init__(self, segments_lonlat: list[list[tuple[float, ...]]], lat_ref: float = 48.7) -> None:
        """
        Args:
            segments_lonlat: liste de segments, chacun une liste de points (lon, lat, ...).
            lat_ref: latitude de référence pour la projection plane locale.
        """
        self._kx = 111_320.0 * math.cos(math.radians(lat_ref))
        self._ky = 110_540.0
        self._segments = [
            LineString([self._vers_metres(lat, lon) for lon, lat, *_ in seg]) for seg in segments_lonlat
        ]

    @classmethod
    def depuis_gtfs(cls, chemin_parquet: Path | str, route_id: str) -> "TraceLigne":
        """Charge le tracé d'une ligne (ex. "4606") depuis ``gtfs/shapes.parquet``."""
        shapes = pd.read_parquet(chemin_parquet)
        """
        On utilise route_id car route_short_name n'est pas unique
        dans le référentiel (ex : 702).
        """
        lignes = shapes[shapes["route_id"] == route_id]

        if len(lignes) != 1:
            raise ValueError(f"Impossible d'identifier le tracé de {route_id}.")
        
        geom = wkb.loads(bytes(lignes.iloc[0]["shape"]))

        if geom.geom_type == "MultiLineString":
            segs = [list(g.coords) for g in geom.geoms]
        elif geom.geom_type == "LineString":
            segs = [list(geom.coords)]
        else:
            raise ValueError(f"Type de géométrie non pris en charge : {geom.geom_type}")
        return cls(segs)

    def _vers_metres(self, lat: float, lon: float) -> tuple[float, float]:
        return lon * self._kx, lat * self._ky

    def _vers_latlon(self, x: float, y: float) -> tuple[float, float]:
        return y / self._ky, x / self._kx

    def point_entre(self, a: tuple[float, float], b: tuple[float, float], alpha: float,
                    tolerance_m: float = TOLERANCE_M) -> tuple[float, float] | None:
        """Point situé à la fraction ``alpha`` du trajet de A vers B, le long du tracé.

        Args:
            a, b: (lat, lon) des arrêts précédent et suivant.
            alpha: fraction du trajet parcourue, entre 0 et 1.
            tolerance_m: distance max entre un arrêt et le tracé.

        Returns:
            (lat, lon) sur le tracé, ou ``None`` si on ne peut pas s'appuyer sur le tracé
            (arrêt trop loin, A et B au même endroit) : l'appelant doit alors garder
            l'interpolation linéaire.
        """
        resultat = self.point_et_distance(a, b, alpha, tolerance_m)
        return resultat[0] if resultat is not None else None

    def point_et_distance(
        self, a: tuple[float, float], b: tuple[float, float], alpha: float,
        tolerance_m: float = TOLERANCE_M,
    ) -> tuple[tuple[float, float], float] | None:
        """Renvoie la position et la longueur en mètres du même trajet A-B."""
        pa, pb = Point(self._vers_metres(*a)), Point(self._vers_metres(*b))
        meilleurs = []
        for seg in self._segments:
            da, db = seg.distance(pa), seg.distance(pb)
            if da > tolerance_m or db > tolerance_m:
                continue
            sa, sb = seg.project(pa), seg.project(pb)
            if abs(sb - sa) < 1.0:
                continue
            # on préfère un segment orienté dans le sens du trajet (A avant B), puis le plus proche
            meilleurs.append((sa > sb, da + db, seg, sa, sb))
        if not meilleurs:
            return None
        _, _, seg, sa, sb = min(meilleurs, key=lambda c: (c[0], c[1]))
        morceau = substring(seg, sa, sb)
        p = morceau.interpolate(min(max(alpha, 0.0), 1.0), normalized=True)
        return self._vers_latlon(p.x, p.y), abs(sb - sa)
