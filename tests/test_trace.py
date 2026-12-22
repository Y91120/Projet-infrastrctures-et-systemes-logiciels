"""
Ces tests découlent de l'exploration de shapes.parquet, où on a constaté
que plusieurs lignes peuvent avoir le même route_short_name mais des route_id
et des tracés différents, comme dans le cas des deux lignes 702.
"""

import pytest
from pathlib import Path
from Position.trace import TraceLigne

SHAPES = Path(__file__).resolve().parent.parent / "gtfs" / "shapes.parquet"

def test_trace_702():
    # Deux lignes ayant le même route_short_name mais des route_id différents.
    trace1 = TraceLigne.depuis_gtfs(SHAPES, "IDFM:C01426")
    trace2 = TraceLigne.depuis_gtfs(SHAPES, "IDFM:C01549")

    assert len(trace1._segments) == 5
    assert len(trace2._segments) == 4


def test_trace_ligne_inexistante():
    # On vérifie qu'une erreur est levée si route_id n'existe pas.
    with pytest.raises(ValueError):
        TraceLigne.depuis_gtfs(SHAPES, "IDFM:INEXISTANT")