import pandas as pd
import pytest

from Position import suivi_gtfs as suivi
from Position.trace import TraceLigne

COURSES = {"t": (["A", "B", "C", "D"], [0, 120, 240, 360])}
INDEX = suivi.indexer(COURSES)


def test_depart_sans_historique():
    obs = [("B", "D", 150, "x"), ("C", "D", 270, "y")]
    groupes = suivi.associer(obs, INDEX, 90)
    pos, = suivi.estimer(COURSES, groupes, 90, {})
    assert pos == ("t", 0, .5, 0, 2, 2, 30)


def test_terminus_different():
    assert not suivi.associer([("B", "A", 120, "x")], INDEX, 90)


def test_deux_departs_aussi_proches():
    index = {("A", "B"): [(0, "t1", 0), (120, "t2", 0)]}
    assert not suivi.associer([("A", "B", 60, "x")], index, 10)


def test_un_quai_ne_compte_pas_deux_fois():
    groupes = suivi.associer([("B", "D", 120, "x"), ("B", "D", 145, "y")], INDEX, 90)
    assert not list(suivi.estimer(COURSES, groupes, 90, {}))


def test_une_prevision_aberrante():
    groupes = {"t": {0: (10, "x"), 1: (10, "x"), 3: (290, "x")}}
    pos, = suivi.estimer(COURSES, groupes, 70, {})
    assert pos[2] == .5 and pos[-1] == 10


def test_progression_et_expiration():
    memoire = {}
    groupes = {"t": {1: (0, "x"), 2: (0, "x")}}
    list(suivi.estimer(COURSES, groupes, 60, memoire))
    pos, = suivi.estimer(COURSES, {}, 90, memoire)
    assert pos[2:4] == (.75, 30)
    assert not list(suivi.estimer(COURSES, {}, 151, memoire))


def test_revision_sans_recul():
    memoire = {}
    for instant, retard in [(60, 0), (90, 80)]:
        groupes = {"t": {1: (retard, "x"), 2: (retard, "x")}}
        pos, = suivi.estimer(COURSES, groupes, instant, memoire)
        assert pos[2] == .5


def test_trajet_impossible():
    trace = TraceLigne([[(2, 48), (2.1, 48)]])
    assert suivi.interpoler(trace, (48, 2), (48, 2.1), .5, 10) is None


def test_collecte_vide():
    assert suivi.positions_ligne(pd.DataFrame(), None, "X", None, None) == []


def test_service_de_la_veille(tmp_path):
    (tmp_path / "calendar.txt").write_text(
        "service_id,monday,tuesday,start_date,end_date\ns,1,0,20261228,20261229\n")
    (tmp_path / "calendar_dates.txt").write_text("service_id,date,exception_type\n")
    (tmp_path / "trips.txt").write_text("route_id,service_id,trip_id\nX,s,t\n")
    heures = ["25:00:00", "25:02:00", "25:04:00"]
    pd.DataFrame(dict(trip_id="t", stop_id=["IDFM:A", "IDFM:B", "IDFM:C"],
                      stop_sequence=[1, 2, 3], departure_time=heures, arrival_time=heures)
                 ).to_parquet(tmp_path / "stop_times.parquet")
    (tmp_path / "stops.txt").write_text(
        "stop_id,stop_name,stop_lat,stop_lon\nIDFM:A,A,48,2\nIDFM:B,B,48,2.005\nIDFM:C,C,48,2.01\n")
    heure = pd.Timestamp("2026-12-29 01:01", tz="Europe/Paris")
    df = pd.DataFrame(dict(stop_id=["B", "C"], destination_ref="STIF:StopPoint:Q:C:",
                           destination_name="C", line_name="N", direction="Aller", journey_id="x",
                           expected_arrival=pd.NaT, expected_departure=heure + pd.to_timedelta([1, 3], unit="min")))
    trace = TraceLigne([[(2, 48), (2.01, 48)]])
    bus, = suivi.positions_ligne(df, heure, "X", trace, tmp_path)
    assert bus["date_service"] == "2026-12-28"
    assert bus["longitude"] == pytest.approx(2.0025)


def test_deux_branches_a_place_marguerite_perey():
    # Le 29 décembre, la course de 17 h 24 était annoncée à 17 h 19 min 32.
    quai = "IDFM:479443"
    massy = "IDFM:492087"
    jour = pd.Timestamp("2026-12-29", tz="Europe/Paris")
    premier = (jour, "IDFM:RDSACLAY:12644248")
    second = (jour, "IDFM:RDSACLAY:12644327")
    depart = (jour + pd.Timedelta("17:19:00")).timestamp()
    index = {(quai, massy): [(depart, premier, 5), (depart + 300, second, 7)]}
    jid = "526RDSACLAY:VehicleJourney::12644327:LOC"
    annonces = [(quai, massy, depart + 32, jid)]
    assert suivi.associer(annonces, index, depart) == {second: {7: (-268, jid)}}


def test_course_absente_du_quai():
    cle = ("jour", "IDFM:RDSACLAY:12")
    index = {("A", "B"): [(100, cle, 0)]}
    annonces = [("A", "B", 100, "526RDSACLAY:VehicleJourney::13:LOC")]
    assert not suivi.associer(annonces, index, 90)


def test_meme_numero_sur_un_autre_reseau():
    cle = ("jour", "IDFM:AUTRE:12")
    index = {("A", "B"): [(100, cle, 0)]}
    annonces = [("A", "B", 100, "526RDSACLAY:VehicleJourney::12:LOC")]
    assert not suivi.associer(annonces, index, 90)


def test_deux_passages_du_meme_bus_au_meme_quai():
    cle = ("jour", "IDFM:RDSACLAY:12")
    index = {("A", "B"): [(100, cle, 0), (300, cle, 4)]}
    annonces = [("A", "B", 120, "526RDSACLAY:VehicleJourney::12:LOC")]
    assert not suivi.associer(annonces, index, 90)


def test_autre_format_de_course():
    cle = ("jour", "IDFM:KGPSO:50666971")
    index = {("A", "B"): [(100, cle, 2)]}
    jid = "MeC_Bus_PC:VehicleJourney::20261229.85.A.C01122:LOC"
    assert suivi.associer([("A", "B", 120, jid)], index, 90) == {cle: {2: (20, jid)}}
