"""Tests de la détection des bus à partir du prochain passage à chaque arrêt."""

import pandas as pd
import pytest

from Position.detection_bus import detecter_bus, regrouper_destinations

HEURE = pd.Timestamp("2026-12-24 18:00", tz="Europe/Paris")

# Cinq arrêts alignés, à 2 minutes les uns des autres.
COURSES = pd.DataFrame([
    dict(trip_id="t", service_id="test", stop_id=f"IDFM:{i}", stop_name=nom,
         stop_lat=48.7, stop_lon=2.1 + i / 100, stop_sequence=i, arrivee=64800 + i * 120, depart=64800 + i * 120)
    for i, nom in enumerate("ABCDE")
])


def annonces(minutes_par_arret):
    """Fabrique des annonces PRIM en donnant, pour chaque numéro d'arrêt, les minutes avant chaque passage."""
    return pd.DataFrame([
        dict(stop_id=str(i), journey_id="J", destination_name="E", direction="Aller", line_name="1",
             expected_arrival=HEURE + pd.Timedelta(minutes=m),
             expected_departure=HEURE + pd.Timedelta(minutes=m))
        for i, minutes in minutes_par_arret.items() for m in minutes
    ])


def test_un_bus_entre_deux_arrets():
    bus = detecter_bus(annonces({0: [12], 1: [14], 2: [1], 3: [3]}), HEURE, COURSES)
    assert len(bus) == 1
    assert (bus[0]["previous_stop"], bus[0]["next_stop"]) == ("B", "C")
    assert bus[0]["progress"] == pytest.approx(0.5)
    assert bus[0]["longitude"] == pytest.approx(2.115)


def test_deux_bus():
    bus = detecter_bus(annonces({0: [10], 1: [1], 2: [3], 3: [1], 4: [3]}), HEURE, COURSES)
    assert [b["next_stop"] for b in bus] == ["B", "D"]


def test_pas_de_chute_pas_de_bus():
    assert detecter_bus(annonces({0: [2], 1: [4], 2: [6]}), HEURE, COURSES) == []


def test_petite_variation_ignoree():
    assert detecter_bus(annonces({0: [5], 1: [4.5]}), HEURE, COURSES) == []


def test_arrets_sans_annonce():
    # Rien en B ni en C, et le bus arrive en D dans 3 minutes. Il est donc entre B et C.
    bus = detecter_bus(annonces({0: [20], 3: [3]}), HEURE, COURSES)
    assert (bus[0]["previous_stop"], bus[0]["next_stop"]) == ("B", "C")


def test_bus_a_un_arret():
    bus = detecter_bus(annonces({0: [10], 1: [0]}), HEURE, COURSES)
    assert bus[0]["status"] == "at_stop" and bus[0]["next_stop"] == "B"


def test_terminus_partiel_reuni():
    complet = annonces({0: [20], 1: [22], 2: [24], 3: [26]})
    partiel = annonces({0: [10], 1: [1]}).assign(destination_name="C")
    horaires = pd.concat([complet, partiel])
    assert regrouper_destinations(horaires, COURSES, HEURE) == {"E": "E", "C": "E"}
    bus = detecter_bus(horaires, HEURE, COURSES)
    # Le bus trouvé garde sa vraie destination.
    assert [b["destination"] for b in bus] == ["C"]


def test_branches_separees():
    # La branche vers Y partage les arrêts A et B puis s'en écarte.
    branche = COURSES.assign(trip_id="u", stop_id=["IDFM:0", "IDFM:1", "IDFM:7", "IDFM:8", "IDFM:9"])
    courses = pd.concat([COURSES, branche])
    vers_y = annonces({0: [5], 1: [7], 7: [9], 8: [11]}).assign(destination_name="Y")
    horaires = pd.concat([annonces({0: [2], 1: [4], 2: [6], 3: [8]}), vers_y])
    assert regrouper_destinations(horaires, courses, HEURE) == {"E": "E", "Y": "Y"}
