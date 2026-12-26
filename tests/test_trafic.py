import pandas as pd

from Trafic import trafic

HEURE = pd.Timestamp("2026-12-26 14:00", tz="Europe/Paris")  # un samedi


def gtfs_de_test(dossier):
    (dossier / "calendar.txt").write_text(
        "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
        "S,0,0,0,0,0,1,0,20261201,20261231\n")
    (dossier / "calendar_dates.txt").write_text("service_id,date,exception_type\n")
    return pd.DataFrame([{"service_id": "S", "direction_id": "0", "stop_id": f"IDFM:{a}",
                          "trip_id": f"t{m}", "stop_sequence": a,
                          "departure_time": f"14:{m:02d}:00"}
                         for a in (1, 2, 3) for m in (5, 25, 45)])


def annonces(minutes):
    return pd.DataFrame([{"journey_id": f"c{m}", "stop_id": str(a), "direction": "Aller",
                          "destination_name": "Terminus", "stop_name": f"Arrêt {a}",
                          "expected_departure": HEURE + pd.Timedelta(minutes=m),
                          "expected_arrival": HEURE + pd.Timedelta(minutes=m)}
                         for a in (1, 2, 3) for m in minutes])


def test_horaires_conformes(tmp_path):
    prevus = gtfs_de_test(tmp_path)
    etat, detail = trafic.etat_trafic(annonces([5, 25, 45]), prevus, HEURE, tmp_path)
    assert etat == trafic.FLUIDE
    assert detail[0]["en_plus"] == 0


def test_un_bus_manquant(tmp_path):
    prevus = gtfs_de_test(tmp_path)
    etat, detail = trafic.etat_trafic(annonces([5, 45]), prevus, HEURE, tmp_path)
    assert etat == trafic.PERTURBE
    assert detail[0]["en_plus"] > trafic.SEUIL
    assert detail[0]["arret"] == "Arrêt 1"


def test_annonce_courte_de_prim(tmp_path):
    """Un seul bus annoncé, à l'heure : les bus prévus plus tard ne doivent pas compter."""
    gtfs_de_test(tmp_path)
    prevus = pd.DataFrame([{"service_id": "S", "direction_id": "0", "stop_id": f"IDFM:{a}",
                            "trip_id": f"t{m}", "stop_sequence": a,
                            "departure_time": f"14:{m:02d}:00"}
                           for a in (1, 2, 3) for m in (10, 14, 18, 22, 26, 30)])
    etat, detail = trafic.etat_trafic(annonces([10]), prevus, HEURE, tmp_path)
    assert etat == trafic.FLUIDE
    assert detail[0]["en_plus"] == 0


def test_sans_direction(tmp_path):
    prevus = gtfs_de_test(tmp_path)
    horaires = annonces([5, 25, 45]).assign(direction=None)
    assert trafic.etat_trafic(horaires, prevus, HEURE, tmp_path)[0] == trafic.FLUIDE


def test_prolongement_des_bus_annonces():
    modeles = pd.DataFrame({"trip_id": "t", "stop_sequence": [0, 1, 2],
                            "stop_id": ["IDFM:1", "IDFM:2", "IDFM:3"],
                            "departure_time": ["14:00:00", "14:03:00", "14:07:00"]})
    bus = pd.DataFrame({"journey_id": ["c"], "stop_id": ["IDFM:1"],
                        "passage": [HEURE + pd.Timedelta(minutes=2)]})
    complet = trafic.prolonger(bus, modeles)
    assert [f"{p:%H:%M}" for p in complet["passage"]] == ["14:02", "14:05", "14:09"]


def test_attente_avec_bus_irreguliers():
    passages = pd.DataFrame({"stop_id": "A", "passage": [HEURE + pd.Timedelta(minutes=m)
                                                         for m in (2, 4, 41)]})
    assert round(trafic.attente_moyenne(passages, HEURE)["A"], 1) == round((4 + 4 + 1369) / 82, 1)


def test_aucun_passage_annonce(tmp_path):
    prevus = gtfs_de_test(tmp_path)
    assert trafic.etat_trafic(annonces([200]), prevus, HEURE, tmp_path)[0] == trafic.INCONNU


def test_extraction_depuis_le_parquet(tmp_path):
    (tmp_path / "trips.txt").write_text(
        "route_id,service_id,trip_id,direction_id\nR,S,a,0\nAUTRE,S,b,0\n")
    pd.DataFrame({"trip_id": ["a", "a", "b", "b"], "stop_sequence": [0, 1, 0, 1],
                  "stop_id": ["IDFM:1", "IDFM:2", "IDFM:3", "IDFM:4"],
                  "departure_time": ["14:00:00", "14:05:00", "15:00:00", "15:05:00"]}
                 ).to_parquet(tmp_path / "stop_times.parquet")
    prevus = trafic.extraire_horaires_prevus("R", tmp_path)
    assert prevus["stop_id"].tolist() == ["IDFM:1"]
