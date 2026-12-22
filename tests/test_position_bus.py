"""Tests de Position/position_bus.py (données intégrées, aucun CSV ni API nécessaire)."""
from pathlib import Path

import pandas as pd
import pytest

from Position.trace import TraceLigne

from Position.position_bus import (
    estimer_position, estimer_position_course, preparer_arrets, selectionner_course,
)

JID = "526RDSACLAY:VehicleJourney::12254020:LOC"
ARRETS = [  # nom, heure, lat, lon  (course du sujet, 13/12/2026)
    ("Joliot Curie", "11:24:30", 48.711043, 2.161087),
    ("Plaine des Sports", "11:25:19", 48.710339, 2.155688),
    ("Orme des Merisiers", "11:26:30", 48.711871, 2.149778),
    ("Saint-Aubin", "11:28:08", 48.714431, 2.146746),
    ("Mare du Vivier", "11:28:40", 48.718699, 2.151122),
    ("Raoul Dautry", "11:29:29", 48.723827, 2.156395),
    ("Christ de Saclay", "11:31:29", 48.729194, 2.161094),
]


def t(hms: str) -> str:
    return f"2026-12-13 {hms}+01:00"


def faire_df(lignes=ARRETS, depart_decale: dict[str, str] | None = None) -> pd.DataFrame:
    depart_decale = depart_decale or {}
    return pd.DataFrame([{
        "collecte_at": t("11:25:17"), "journey_id": JID, "line_name": "4606",
        "direction": "outbound", "stop_id": str(i), "stop_name": nom,
        "expected_arrival": t(h), "expected_departure": t(depart_decale.get(nom, h)),
        "stop_lat": lat, "stop_lon": lon,
    } for i, (nom, h, lat, lon) in enumerate(lignes)])


def test_exemple_du_sujet():
    r = estimer_position_course(faire_df(), JID, "2026-12-13T11:26:00+01:00")
    assert r["status"] == "estimated"
    assert r["previous_stop"] == "Plaine des Sports"
    assert r["next_stop"] == "Orme des Merisiers"
    assert r["progress"] == pytest.approx(0.5775, abs=1e-4)
    assert r["latitude"] == pytest.approx(48.711224, abs=1e-5)
    assert r["longitude"] == pytest.approx(2.152276, abs=1e-5)
    assert r["estimated_at"] == "2026-12-13T11:26:00+01:00"
    assert r["line_name"] == "4606" and r["direction"] == "outbound"


def test_heure_sans_fuseau_lue_en_heure_de_paris():
    r = estimer_position_course(faire_df(), JID, "2026-12-13 11:26:00")
    assert r["status"] == "estimated"


def test_pile_sur_un_arret():
    r = estimer_position_course(faire_df(), JID, "2026-12-13T11:25:19+01:00")
    assert r["status"] == "at_stop"
    assert (r["latitude"], r["longitude"]) == (48.710339, 2.155688)


def test_temps_darret_en_station():
    df = faire_df(depart_decale={"Plaine des Sports": "11:25:45"})
    arrets = preparer_arrets(df)
    r = estimer_position(arrets, "2026-12-13T11:25:30+01:00")
    assert r["status"] == "at_stop" and r["previous_stop"] == "Plaine des Sports"
    # entre 11:25:45 (départ A) et 11:26:30 (arrivée B) : alpha = 15/45
    r2 = estimer_position(arrets, "2026-12-13T11:26:00+01:00")
    assert r2["progress"] == pytest.approx(15 / 45, abs=1e-4)


def test_avant_premier_arret_pas_dextrapolation():
    r = estimer_position_course(faire_df(), JID, "2026-12-13T11:20:00+01:00")
    assert r["status"] == "not_started" and r["latitude"] is None


def test_apres_dernier_arret_pas_dextrapolation():
    r = estimer_position_course(faire_df(), JID, "2026-12-13T12:00:00+01:00")
    assert r["status"] == "finished" and r["longitude"] is None


def test_arret_sans_horaire_ou_sans_coordonnees_est_ignore():
    df = faire_df()
    df.loc[3, "expected_arrival"] = None
    df.loc[3, "expected_departure"] = None
    df.loc[4, "stop_lat"] = None
    arrets = preparer_arrets(df)
    assert "Saint-Aubin" not in set(arrets["stop_name"])
    assert "Mare du Vivier" not in set(arrets["stop_name"])
    assert len(arrets) == 5


def test_terminus_avec_arrivee_seule():
    df = faire_df()
    df.loc[6, "expected_departure"] = None
    arrets = preparer_arrets(df)
    assert arrets["depart"].iloc[-1] == arrets["arrivee"].iloc[-1]


def test_moins_de_deux_arrets():
    r = estimer_position_course(faire_df(ARRETS[:1]), JID, "2026-12-13T11:24:30+01:00")
    assert r["status"] == "insufficient_data" and r["latitude"] is None


def test_course_inconnue():
    with pytest.raises(ValueError):
        selectionner_course(faire_df(), "INCONNUE")


def test_doublons_de_collectes_on_garde_la_plus_recente():
    ancien = faire_df()
    ancien["collecte_at"] = t("11:20:00")
    ancien["expected_arrival"] = t("11:00:00")
    ancien["expected_departure"] = t("11:00:00")
    recent = faire_df()
    arrets = preparer_arrets(pd.concat([ancien, recent], ignore_index=True))
    assert len(arrets) == 7
    assert arrets["arrivee"].iloc[0] == pd.Timestamp("2026-12-13 11:24:30+01:00")


# ---------- Version 2 : position le long du tracé ----------
# Tracé en L : (lon, lat) de (2.00, 48.70) -> (2.01, 48.70) -> (2.01, 48.71)
L = [[(2.00, 48.70), (2.01, 48.70), (2.01, 48.71)]]


def test_trace_le_bus_suit_le_coude_et_non_la_diagonale():
    trace = TraceLigne(L)
    a, b = (48.70, 2.00), (48.71, 2.01)
    lat, lon = trace.point_entre(a, b, 0.5)
    # la diagonale passerait par (48.705, 2.005) ; sur le tracé on est sur la partie "est" du L
    assert lat == pytest.approx(48.70, abs=0.002) or lon == pytest.approx(2.01, abs=0.0005)
    assert (lat, lon) != pytest.approx((48.705, 2.005), abs=1e-4)
    # extrémités : alpha=0 -> A, alpha=1 -> B
    assert trace.point_entre(a, b, 0.0) == pytest.approx(a, abs=1e-5)
    assert trace.point_entre(a, b, 1.0) == pytest.approx(b, abs=1e-5)


def test_trace_arret_trop_loin_renvoie_none():
    trace = TraceLigne(L)
    assert trace.point_entre((48.70, 2.00), (49.50, 3.00), 0.5) is None


def test_estimer_position_avec_trace_et_repli_lineaire():
    arrets = preparer_arrets(faire_df())
    sans = estimer_position(arrets, "2026-12-13T11:26:00+01:00")
    assert sans["method"] == "linear_interpolation"
    # tracé qui ne passe pas près des arrêts -> repli linéaire, même résultat
    loin = estimer_position(arrets, "2026-12-13T11:26:00+01:00", trace=TraceLigne(L))
    assert loin["method"] == "linear_interpolation"
    assert (loin["latitude"], loin["longitude"]) == (sans["latitude"], sans["longitude"])


SHAPES = Path(__file__).parent.parent / "gtfs" / "shapes.parquet"


@pytest.mark.skipif(not SHAPES.exists(), reason="gtfs/shapes.parquet absent")
def test_vrai_trace_4606():
    trace = TraceLigne.depuis_gtfs(SHAPES, "IDFM:C01567")
    r = estimer_position(preparer_arrets(faire_df()), "2026-12-13T11:26:00+01:00", trace=trace)
    assert r["status"] == "estimated" and r["method"] == "shape_interpolation"
    assert r["progress"] == pytest.approx(0.5775, abs=1e-4)
    # le point est entre les deux arrêts (boîte englobante élargie de ~100 m)
    assert 48.7100 < r["latitude"] < 48.7125 and 2.1490 < r["longitude"] < 2.1560
